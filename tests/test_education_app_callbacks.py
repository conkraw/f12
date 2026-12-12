"""Actual app callbacks with test-only widgets and saved storage.

These are synchronous callback tests, not browser or live network tests.
Word and PDF generation use the real engines and synthetic handoffs.
"""
from copy import deepcopy
from io import BytesIO
import importlib.util
from pathlib import Path
import sys
from threading import Event
import time
import types
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from admin_access import IDLE_SECONDS, MAX_SECONDS, unlock_admin
from models import new_sheet, new_vault, save_sheet_in
from note_batch import BATCH_KEY, BATCH_REVOKE_KEY, create_note_batch
from note_settings import normalize_note_settings
from note_utility import STYLE_KEY, _widget_options
from security import hash_password


class Scope:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def container(self):
        return self

    def empty(self):
        return None


class Widgets(types.ModuleType):
    def __init__(self):
        super().__init__("streamlit")
        self.session_state = {}
        self.calls = []
        self.sidebar = Scope()
        self.secrets = types.SimpleNamespace(to_dict=lambda: {})

    def set_page_config(self, **kwargs):
        return None

    def fragment(self, **kwargs):
        return lambda function: function

    def empty(self):
        return Scope()

    def form(self, *args, **kwargs):
        self.calls.append(("form", args, kwargs))
        return Scope()

    def radio(self, label, options, **kwargs):
        self.calls.append(("radio", (label, list(options)), kwargs))
        return self.session_state.get(kwargs.get("key"), options[0])

    def text_input(self, *args, **kwargs):
        self.calls.append(("text_input", args, kwargs))
        return self.session_state.get(kwargs.get("key"), "")

    def button(self, *args, **kwargs):
        self.calls.append(("button", args, kwargs))
        return False

    def form_submit_button(self, *args, **kwargs):
        self.calls.append(("form_submit_button", args, kwargs))
        return False

    def __getattr__(self, name):
        if name in {"title", "header", "caption", "info", "error", "warning", "text", "markdown", "divider"}:
            def display(*args, **kwargs):
                self.calls.append((name, args, kwargs))
            return display
        raise AttributeError(name)


def requests_stub():
    """Permit imports when requests is absent, never simulate HTTP success."""
    module = types.ModuleType("requests")

    class RequestException(Exception):
        pass

    class Timeout(RequestException):
        pass

    class Session:
        def request(self, *args, **kwargs):
            raise AssertionError("Live HTTP is forbidden in callback tests")

    module.RequestException = RequestException
    module.Timeout = Timeout
    module.Session = Session
    module.exceptions = types.SimpleNamespace(RequestException=RequestException, Timeout=Timeout)
    return module


class SavedStore:
    def __init__(self, vault):
        self.vault = deepcopy(vault)
        self.loads = 0
        self.on_load = None

    def load(self):
        self.loads += 1
        if self.on_load:
            self.on_load(self)
        return deepcopy(self.vault), "synthetic-sha"


def word_text(data):
    with ZipFile(BytesIO(data)) as package:
        if package.testzip() is not None:
            raise AssertionError("Corrupt Word document")
        root = ET.fromstring(package.read("word/document.xml"))
    return "".join(node.text or "" for node in root.iter(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))


def teaching_page():
    from reportlab.pdfgen.canvas import Canvas
    output = BytesIO()
    canvas = Canvas(output, pagesize=(612, 792))
    canvas.drawString(50, 740, "SYNTHETIC EDUCATION PAGE")
    canvas.showPage()
    canvas.save()
    return output.getvalue()


class EducationAppCallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Hash and verify once, then copy the real grant with fresh timestamps.
        cls.config = {
            "password_hash": hash_password("synthetic-app-password"),
            "admin_username": "test-admin",
            "admin_password_hash": hash_password("synthetic-admin-password"),
        }
        now = time.monotonic()
        grant = {"authenticated": True, "last_activity": now, "login_at": now}
        if not unlock_admin(grant, cls.config, "synthetic-admin-password", username="test-admin"):
            raise AssertionError("Could not create a synthetic Admin grant")
        cls.grant = {key: value for key, value in grant.items() if key.startswith("admin_")}
        cls.widgets = Widgets()
        cls.old_streamlit = sys.modules.get("streamlit")
        sys.modules["streamlit"] = cls.widgets
        cls.added_requests = False
        if "requests" not in sys.modules and importlib.util.find_spec("requests") is None:
            sys.modules["requests"] = requests_stub()
            cls.added_requests = True
        path = Path(__file__).parents[1] / "app.py"
        spec = importlib.util.spec_from_file_location("education_callbacks_app", path)
        cls.app = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.app)

    @classmethod
    def tearDownClass(cls):
        if cls.old_streamlit is None:
            sys.modules.pop("streamlit", None)
        else:
            sys.modules["streamlit"] = cls.old_streamlit
        if cls.added_requests:
            sys.modules.pop("requests", None)

    def setUp(self):
        self.reset_state()

    def tearDown(self):
        self.app.clear_session()

    def reset_state(self):
        self.app.clear_session()
        now = time.monotonic()
        self.widgets.calls.clear()
        self.widgets.secrets = types.SimpleNamespace(to_dict=lambda: {"app": deepcopy(self.config)})
        self.state = self.widgets.session_state
        self.state.update(deepcopy(self.grant))
        self.state.update(vault=new_vault(), vault_sha=None, drafts={}, base_sheets={},
                          authenticated=True, last_activity=now, login_at=now,
                          admin_login_at=now, admin_last_activity=now, idle_seconds=900)
        for room, diagnosis in (("R9010", "Noonan syndrome"), ("R9002", "DiGeorge syndrome")):
            sheet = new_sheet(room)
            sheet["fields"]["Diagnoses"] = diagnosis
            self.state["vault"] = save_sheet_in(self.state["vault"], sheet)

    def make_batch(self, kind="progress"):
        settings = self.state["vault"]["settings"]
        options = _widget_options(self.state, normalize_note_settings(settings.get("note_utility")))
        self.assertTrue(create_note_batch(
            self.state, self.app.utility_note_sources(), authorize=self.app.require_admin,
            settings=options, clinical_settings=settings, note_type=kind,
            get_sources=self.app.utility_note_sources,
        ))
        return self.state[BATCH_KEY]

    def batch_callback(self, store):
        batch = self.state[BATCH_KEY]
        return self.app.utility_note_batch_download(batch["zip_bytes"], batch, store)

    def asset_callback(self, backend, descriptor=None):
        descriptor = descriptor or {"id": "synthetic", "name": "Example one-pager"}
        with patch("education_store.EducationStore", return_value=backend):
            return self.app.education_asset_download(descriptor, object())

    def test_batch_callback_releases_two_real_word_notes_for_each_document_type(self):
        before = deepcopy(self.state["vault"])
        for kind in ("progress", "attestation"):
            with self.subTest(note_type=kind):
                batch = self.make_batch(kind)
                store = SavedStore(self.state["vault"])
                result = self.batch_callback(store)()
                self.assertEqual(store.loads, 2)
                prefix = "picu_progress_note_" if kind == "progress" else "attending_attestation_"
                with ZipFile(BytesIO(result)) as archive:
                    self.assertEqual(archive.namelist(), [prefix + "R9002.docx", prefix + "R9010.docx"])
                    first = word_text(archive.read(prefix + "R9002.docx"))
                    second = word_text(archive.read(prefix + "R9010.docx"))
                self.assertIn("@ACKZDIGEORGESYNDROME@", first)
                self.assertNotIn("@ACKZNOONANSYNDROME@", first)
                self.assertIn("@ACKZNOONANSYNDROME@", second)
                self.assertEqual(result, batch["zip_bytes"])
        self.assertEqual(self.state["vault"], before)

    def test_batch_callback_rechecks_local_options_settings_and_source(self):
        def source_change():
            self.state["vault"]["rooms"]["R9002"]["fields"]["Diagnoses"] = "Changed synthetic diagnosis"

        changes = {
            "local phrase style": lambda: self.state.__setitem__(STYLE_KEY, "dot"),
            "clinical settings": lambda: self.state["vault"]["settings"].__setitem__("diagnoses_destination", "Neuro"),
            "handoff source": source_change,
        }
        for name, change in changes.items():
            with self.subTest(change=name):
                self.reset_state()
                self.make_batch()
                store = SavedStore(self.state["vault"])
                change()
                with self.assertRaisesRegex(ValueError, "changed"):
                    self.batch_callback(store)
                self.assertEqual(store.loads, 0)

    def test_batch_remote_settings_census_and_same_patient_edit_revoke_old_zip(self):
        for changed in ("settings", "new room", "same patient"):
            with self.subTest(change=changed):
                self.reset_state()
                self.make_batch()
                store = SavedStore(self.state["vault"])
                callback = self.batch_callback(store)
                event = self.state[BATCH_REVOKE_KEY]
                if changed == "settings":
                    store.vault["settings"]["note_utility"] = {"phrase_style": "dot", "phrase_overrides": {}}
                elif changed == "new room":
                    new = new_sheet("R9099")
                    new["fields"]["Diagnoses"] = "New synthetic patient"
                    store.vault = save_sheet_in(store.vault, new)
                else:
                    store.vault["rooms"]["R9002"]["fields"]["Diagnoses"] = "Changed synthetic source"
                with self.assertRaisesRegex(ValueError, "patient list changed"):
                    callback()
                self.assertTrue(event.is_set())
                self.assertEqual(store.loads, 1)

    def test_batch_rechecks_settings_after_the_first_saved_read(self):
        self.make_batch()
        store = SavedStore(self.state["vault"])
        callback = self.batch_callback(store)

        def change_second_read(source):
            if source.loads == 2:
                source.vault["settings"]["note_utility"] = {"phrase_style": "dot", "phrase_overrides": {}}

        store.on_load = change_second_read
        with self.assertRaisesRegex(ValueError, "patient list changed"):
            callback()
        self.assertEqual(store.loads, 2)
        self.assertTrue(self.state[BATCH_REVOKE_KEY].is_set())

    def test_batch_rejects_a_draft_based_on_an_older_saved_sheet(self):
        room = "R9002"
        original = deepcopy(self.state["vault"]["rooms"][room])
        self.state["base_sheets"][room] = deepcopy(original)
        self.state["drafts"][room] = deepcopy(original)
        self.state["drafts"][room]["fields"]["Respiratory"] = "Current synthetic draft edit"
        self.make_batch()
        current_store = SavedStore(self.state["vault"])
        self.assertTrue(self.batch_callback(current_store)())
        self.state["vault"]["rooms"][room]["fields"]["Diagnoses"] = "Newer saved synthetic handoff"
        self.make_batch()
        store = SavedStore(self.state["vault"])
        with self.assertRaisesRegex(ValueError, "saved room changed"):
            self.batch_callback(store)
        self.assertEqual(store.loads, 0)

    def test_batch_captured_download_rejects_lock_logout_and_deadline(self):
        for reason in ("lock", "logout", "expiry"):
            with self.subTest(reason=reason):
                self.reset_state()
                self.make_batch()
                store = SavedStore(self.state["vault"])
                callback = self.batch_callback(store)
                event = self.state[BATCH_REVOKE_KEY]
                if reason == "lock":
                    self.app.lock_admin_page()
                elif reason == "logout":
                    self.app.clear_session()
                if reason == "expiry":
                    with patch("time.monotonic", return_value=time.monotonic() + MAX_SECONDS + 1):
                        with self.assertRaisesRegex(ValueError, "expired"):
                            callback()
                else:
                    with self.assertRaisesRegex(ValueError, "expired"):
                        callback()
                    self.assertTrue(event.is_set())
                self.assertEqual(store.loads, 0)

    def test_shared_admin_grant_gates_education_and_utilities(self):
        with patch("education_ui.render_education") as education, \
                patch("note_utility.render_note_utility") as notes, \
                patch("face_page_utility.render_face_page_utility") as face:
            self.app.education_page(None)
            self.app.utilities_page(None)
            self.assertEqual(education.call_count, 1)
            self.assertEqual(notes.call_count, 1)
            self.assertEqual(face.call_count, 1)
            self.assertIs(education.call_args.kwargs["authorize"], self.app.require_admin)
            self.assertIs(notes.call_args.kwargs["authorize"], self.app.require_admin)
            self.assertIs(face.call_args.kwargs["authorize"], self.app.require_admin)
            self.app.lock_admin_page()
            self.app.education_page(None)
            self.app.utilities_page(None)
            self.assertEqual(education.call_count, 1)
            self.assertEqual(notes.call_count, 1)
            self.assertEqual(face.call_count, 1)
            forms = [call for call in self.widgets.calls if call[0] == "form"]
            self.assertEqual(len(forms), 2)
            labels = [call[1][0] for call in self.widgets.calls if call[0] == "text_input"]
            self.assertEqual(labels, ["Admin username", "Admin password"] * 2)

    def test_sidebar_exposes_education_and_dispatches_the_actual_navigation(self):
        self.state["page"] = "Education"
        with patch.object(self.app, "load_config", return_value=({"idle_minutes": 15}, None)), \
                patch.object(self.app, "respiratory_parser_ready", return_value=True), \
                patch.object(self.app, "idle_guard"), \
                patch.object(self.app, "upgrade_existing_session"), \
                patch.object(self.app, "patient_list_startup", return_value=True), \
                patch.object(self.app, "education_page") as education:
            self.app.main()
        workspace = [call for call in self.widgets.calls if call[0] == "radio" and call[1][0] == "Workspace"]
        self.assertEqual(len(workspace), 1)
        self.assertIn("Education", workspace[0][1][1])
        self.assertIn("Utilities", workspace[0][1][1])
        self.assertIs(workspace[0][2]["on_change"], self.app.workspace_changed)
        education.assert_called_once_with(None)
        self.assertEqual(self.state["active_workspace"], "Education")

    def test_cross_protected_navigation_preserves_grant_and_leaving_clears_uploads(self):
        for destination in ("Handoff", "Print all"):
            with self.subTest(destination=destination):
                self.reset_state()
                education_event = Event()
                note_event = Event()
                self.state.update(education_admin_revocation=education_event,
                                  education_admin_upload=b"synthetic upload",
                                  education_admin_asset_url="synthetic-only",
                                  utility_note_batch_revocation=note_event,
                                  active_workspace="Admin")
                for protected in ("Education", "Utilities", "Admin"):
                    self.state["page"] = protected
                    self.app.workspace_changed(None)
                    self.assertTrue(self.state["admin_unlocked"])
                    self.assertFalse(education_event.is_set())
                    self.assertFalse(note_event.is_set())
                self.state["page"] = destination
                with patch.object(self.app, "autosave_before_print_all", return_value=True), \
                        patch.object(self.app, "discard_editor_widget_values"):
                    self.app.workspace_changed(None)
                self.assertTrue(education_event.is_set())
                self.assertTrue(note_event.is_set())
                self.assertNotIn("admin_unlocked", self.state)
                self.assertFalse(any(key.startswith("education_admin_") for key in self.state))
                self.assertEqual(self.state["active_workspace"], destination)

    def test_stale_protected_callbacks_recheck_authorization_before_storage(self):
        batch = self.make_batch()
        self.app.lock_admin_page()
        with patch("education_store.EducationStore") as backend:
            with self.assertRaisesRegex(ValueError, "Unlock Education"):
                self.app.education_asset_download({"id": "synthetic"}, object())
            backend.assert_not_called()
        store = SavedStore(self.state["vault"])
        with self.assertRaisesRegex(ValueError, "Unlock Utilities"):
            self.app.utility_note_batch_download(batch["zip_bytes"], batch, store)
        self.assertEqual(store.loads, 0)

    def test_asset_download_captures_descriptor_without_mutating_it(self):
        descriptor = {"id": "synthetic", "metadata": {"name": "Original"}}
        backend = types.SimpleNamespace(load_pdf=Mock(return_value=b"synthetic-pdf"))
        callback = self.asset_callback(backend, descriptor)
        descriptor["metadata"]["name"] = "Edited after capture"
        self.assertEqual(callback(), b"synthetic-pdf")
        self.assertEqual(backend.load_pdf.call_args.args[0], {"id": "synthetic", "metadata": {"name": "Original"}})
        self.assertEqual(descriptor["metadata"]["name"], "Edited after capture")

    def test_asset_captured_download_rejects_lock_logout_and_expiry(self):
        for reason in ("lock", "logout", "expiry"):
            with self.subTest(reason=reason):
                self.reset_state()
                backend = types.SimpleNamespace(load_pdf=Mock(return_value=b"synthetic-pdf"))
                callback = self.asset_callback(backend)
                event = self.state["education_admin_revocation"]
                if reason == "lock":
                    self.app.lock_admin_page()
                elif reason == "logout":
                    self.app.clear_session()
                    self.assertEqual(self.state, {})
                if reason == "expiry":
                    with patch("time.monotonic", return_value=time.monotonic() + MAX_SECONDS + 1):
                        with self.assertRaisesRegex(ValueError, "Education session expired"):
                            callback()
                else:
                    with self.assertRaisesRegex(ValueError, "Education session expired"):
                        callback()
                    self.assertTrue(event.is_set())
                backend.load_pdf.assert_not_called()

    def test_asset_checks_revocation_after_slow_storage_read(self):
        def load_pdf(descriptor):
            self.app.lock_admin_page()
            return b"synthetic-pdf"

        callback = self.asset_callback(types.SimpleNamespace(load_pdf=load_pdf))
        with self.assertRaisesRegex(ValueError, "Education session expired"):
            callback()

    def test_admin_idle_expiry_revokes_assets_before_a_new_action(self):
        backend = types.SimpleNamespace(load_pdf=Mock(return_value=b"synthetic-pdf"))
        callback = self.asset_callback(backend)
        event = self.state["education_admin_revocation"]
        self.state["admin_last_activity"] = time.monotonic() - IDLE_SECONDS - 1
        self.assertFalse(self.app.require_admin())
        self.assertTrue(event.is_set())
        with self.assertRaisesRegex(ValueError, "Education session expired"):
            callback()
        backend.load_pdf.assert_not_called()

    def test_routine_print_includes_education_without_an_admin_grant(self):
        from pypdf import PdfReader

        self.app.lock_admin_page()
        store = SavedStore(self.state["vault"])
        sheets = list(deepcopy(self.state["vault"]["rooms"]).values())
        before = deepcopy(sheets)
        selected = []
        page = teaching_page()

        def education_download(generate_packet, backend, captured_sheets, **kwargs):
            selected.append((captured_sheets, kwargs))

            def download():
                result = generate_packet(page)
                kwargs["verify_release"]()
                return result

            return download

        with patch("education_runtime.education_download", side_effect=education_download), \
                patch("education_store.EducationStore", return_value=object()), \
                patch.object(self.app, "require_admin", side_effect=AssertionError("Routine print must not unlock Admin")):
            callback = self.app.handoff_download(sheets, store, include_safety_cover=True)
            result = callback()
        reader = PdfReader(BytesIO(result))
        self.assertEqual(len(reader.pages), 4)
        self.assertIn("PICU Face Page", reader.pages[0].extract_text())
        self.assertIn("SYNTHETIC EDUCATION PAGE", reader.pages[1].extract_text())
        self.assertEqual(sum("SYNTHETIC EDUCATION PAGE" in page.extract_text() for page in reader.pages), 1)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0][0], sheets)
        self.assertEqual(selected[0][1]["settings"], self.state["vault"]["settings"])
        self.assertTrue(callable(selected[0][1]["verify_release"]))
        self.assertEqual(store.loads, 4)
        self.assertNotIn("admin_unlocked", self.state)
        self.assertNotIn("education_admin_revocation", self.state)
        self.assertEqual(sheets, before)

    def test_print_release_guard_rechecks_patient_and_settings_after_composition(self):
        page = teaching_page()
        for changed in ("patient", "settings"):
            with self.subTest(change=changed):
                self.reset_state()
                self.app.lock_admin_page()
                store = SavedStore(self.state["vault"])
                sheets = list(deepcopy(self.state["vault"]["rooms"]).values())

                def education_download(generate_packet, backend, captured_sheets, **kwargs):
                    self.assertTrue(callable(kwargs["verify_release"]))

                    def download():
                        payload = generate_packet(page)
                        self.assertTrue(payload.startswith(b"%PDF-"))
                        # Simulate a saved change during the later receipt write.
                        if changed == "patient":
                            store.vault["rooms"]["R9002"]["fields"]["Diagnoses"] = "Changed after composition"
                        else:
                            store.vault["settings"]["note_utility"] = {"phrase_style": "dot", "phrase_overrides": {}}
                        kwargs["verify_release"]()
                        return payload

                    return download

                with patch("education_runtime.education_download", side_effect=education_download), \
                        patch("education_store.EducationStore", return_value=object()):
                    callback = self.app.handoff_download(sheets, store, include_safety_cover=True)
                    with self.assertRaisesRegex(ValueError, "patient list changed"):
                        callback()
                self.assertTrue(self.state["download_revocation"].is_set())
                self.assertEqual(store.loads, 3)


if __name__ == "__main__":
    unittest.main()
