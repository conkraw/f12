"""Standalone Face Page callbacks with synthetic sources and no live storage."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from io import BytesIO
import importlib.util
from pathlib import Path
import sys
import time
import types
import unittest
from unittest.mock import patch

from pypdf import PdfReader

from admin_access import IDLE_SECONDS, MAX_SECONDS, unlock_admin
from anthropometrics import empty_anthropometrics
from batching import available_handoffs
from face_page_utility import PREVIEW_KEY, REVOKE_KEY, create_face_page
from lab_windows import EASTERN
from models import new_sheet, new_vault, save_sheet_in
from safety_cover_render import safety_cover_pdf
from security import hash_password
from test_education_app_callbacks import SavedStore, Widgets, requests_stub


NOW = datetime(2026, 12, 12, 9, 15, tzinfo=EASTERN)
BODY_ONLY = "SYNTHETIC_PATIENT_BODY_ONLY"


def pdf_text(data):
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)


class FacePageAppCallbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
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
        spec = importlib.util.spec_from_file_location("face_page_callbacks_app", path)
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
        for room, age in (("R9010", "12 years"), ("R9002", "4 years")):
            sheet = new_sheet(room)
            sheet["fields"]["Diagnoses"] = BODY_ONLY
            sheet["anthropometrics"] = empty_anthropometrics()
            sheet["anthropometrics"]["age"] = age
            self.state["vault"] = save_sheet_in(self.state["vault"], sheet)

    def make_preview(self):
        self.assertTrue(create_face_page(
            self.state, self.app.utility_face_page_sources(),
            authorize=self.app.require_admin, printed_at=NOW,
        ))
        return self.state[PREVIEW_KEY]

    def draft_for(self, room, *, empty=False):
        saved = self.state["vault"]["rooms"][room]
        self.state["base_sheets"][room] = deepcopy(saved)
        draft = new_sheet(room) if empty else deepcopy(saved)
        draft["id"] = saved["id"]
        self.state["drafts"][room] = draft
        return draft

    def test_current_sources_and_standalone_pdf_agree_without_other_print_side_effects(self):
        draft = self.draft_for("R9002")
        draft["anthropometrics"]["age"] = "5 years"
        new = new_sheet("R9004")
        new["fields"]["Diagnoses"] = BODY_ONLY
        self.state["drafts"]["R9004"] = new
        self.state["base_sheets"]["R9004"] = None
        before = deepcopy((self.state["vault"], self.state["drafts"]))
        self.assertEqual(self.app.utility_face_page_sources(),
                         available_handoffs(self.state["vault"], self.state["drafts"]))
        preview = self.make_preview()
        self.assertEqual(list(preview["sources"]), ["R9002", "R9004", "R9010"])
        self.assertIn("12/12/2026 09:15:00 AM EST", preview["html"])
        store = SavedStore(self.state["vault"])
        forbidden = AssertionError("Standalone Face Page must not create a full patient packet or write shared state")
        with patch.object(self.app, "handoff_download", side_effect=forbidden), \
                patch.object(self.app, "commit", side_effect=forbidden), \
                patch.object(self.app, "session_capd_audit_recorder", side_effect=forbidden), \
                patch("education_store.EducationStore", side_effect=forbidden), \
                patch("exports.handoffs_pdf", side_effect=forbidden), \
                patch("exports.handoff_pdf_body", side_effect=forbidden):
            callback = self.app.utility_face_page_download(preview, store)
            self.assertEqual(store.loads, 0)
            with ThreadPoolExecutor(max_workers=1) as executor:
                payload = executor.submit(callback).result(timeout=10)
        self.assertEqual(store.loads, 2)
        self.assertEqual(len(PdfReader(BytesIO(payload)).pages), 1)
        text = pdf_text(payload)
        self.assertIn("PICU Face Page", text)
        self.assertIn("12/12/2026 09:15:00 AM EST", text)
        self.assertIn("5y", text)
        self.assertNotIn("4y", text)
        self.assertLess(text.index("R9002"), text.index("R9004"))
        self.assertLess(text.index("R9004"), text.index("R9010"))
        self.assertNotIn(BODY_ONLY, text)
        self.assertEqual((self.state["vault"], self.state["drafts"]), before)

    def test_captured_pdf_keeps_the_displayed_source_and_timestamp(self):
        preview = self.make_preview()
        expected = pdf_text(safety_cover_pdf(list(preview["sources"].values()), NOW))
        store = SavedStore(self.state["vault"])
        callback = self.app.utility_face_page_download(preview, store)
        preview["sources"]["R9002"]["anthropometrics"]["age"] = "99 years"
        preview["printed_at"] = NOW + timedelta(days=1)
        self.assertEqual(pdf_text(callback()), expected)

    def test_stale_sources_and_replaced_preview_are_rejected_before_storage(self):
        for change in ("source", "preview", "preview source"):
            with self.subTest(change=change):
                self.reset_state()
                preview = self.make_preview()
                event = self.state[REVOKE_KEY]
                store = SavedStore(self.state["vault"])
                if change == "source":
                    self.state["vault"]["rooms"]["R9002"]["anthropometrics"]["age"] = "6 years"
                elif change == "preview":
                    self.make_preview()
                else:
                    preview["sources"]["R9002"]["anthropometrics"]["age"] = "99 years"
                with self.assertRaisesRegex(ValueError, "changed"):
                    self.app.utility_face_page_download(preview, store)
                self.assertEqual(store.loads, 0)
                self.assertTrue(event.is_set())

    def test_conflicting_saved_base_blocks_all_overriding_drafts(self):
        for empty in (False, True):
            with self.subTest(empty_draft=empty):
                self.reset_state()
                self.draft_for("R9010", empty=empty)
                preview = self.make_preview()
                self.state["vault"]["rooms"]["R9010"]["fields"]["Diagnoses"] = "Newer synthetic saved diagnosis"
                with self.assertRaisesRegex(ValueError, "saved handoff changed"):
                    self.app.utility_face_page_sources()
                store = SavedStore(self.state["vault"])
                with self.assertRaisesRegex(ValueError, "saved handoff changed"):
                    self.app.utility_face_page_download(preview, store)
                self.assertEqual(store.loads, 0)

    def test_empty_draft_cannot_hide_a_remote_change_to_its_saved_base(self):
        self.draft_for("R9010", empty=True)
        preview = self.make_preview()
        self.assertEqual(list(preview["sources"]), ["R9002"])
        store = SavedStore(self.state["vault"])
        callback = self.app.utility_face_page_download(preview, store)
        store.vault["rooms"]["R9010"]["fields"]["Diagnoses"] = "Changed hidden saved room"
        with self.assertRaisesRegex(ValueError, "patient list changed"):
            callback()
        self.assertEqual(store.loads, 1)
        self.assertTrue(self.state[REVOKE_KEY].is_set())

    def test_remote_patient_census_settings_and_reset_changes_block_pdf_release(self):
        for change, read in (("same patient", 1), ("same patient", 2),
                             ("new census", 1), ("settings", 2), ("reset", 1)):
            with self.subTest(change=change, saved_read=read):
                self.reset_state()
                preview = self.make_preview()
                store = SavedStore(self.state["vault"])

                def update_saved(source):
                    if source.loads != read:
                        return
                    if change == "same patient":
                        source.vault["rooms"]["R9002"]["fields"]["Diagnoses"] = "Changed synthetic diagnosis"
                    elif change == "new census":
                        new = new_sheet("R9099")
                        new["fields"]["Diagnoses"] = "New synthetic diagnosis"
                        source.vault = save_sheet_in(source.vault, new)
                    elif change == "settings":
                        source.vault["settings"]["diagnoses_destination"] = "Other"
                    else:
                        source.vault["reset_generation"] = "changed-synthetic-generation"

                store.on_load = update_saved
                with patch("safety_cover_render.safety_cover_pdf", wraps=safety_cover_pdf) as render:
                    callback = self.app.utility_face_page_download(preview, store)
                    with self.assertRaisesRegex(ValueError, "patient list changed"):
                        callback()
                    self.assertEqual(render.call_count, 1 if read == 2 else 0)
                self.assertEqual(store.loads, read)
                self.assertTrue(self.state[REVOKE_KEY].is_set())

    def test_factory_requires_live_app_and_admin_grants(self):
        for reason in ("app", "admin", "admin idle"):
            with self.subTest(reason=reason):
                self.reset_state()
                preview = self.make_preview()
                event = self.state[REVOKE_KEY]
                store = SavedStore(self.state["vault"])
                if reason == "app":
                    self.state["authenticated"] = False
                elif reason == "admin":
                    self.state["admin_unlocked"] = False
                else:
                    self.state["admin_last_activity"] = time.monotonic() - IDLE_SECONDS - 1
                with self.assertRaisesRegex(ValueError, "Unlock Utilities"):
                    self.app.utility_face_page_download(preview, store)
                self.assertEqual(store.loads, 0)
                self.assertTrue(event.is_set())
                self.assertNotIn(PREVIEW_KEY, self.state)

    def test_captured_download_is_revoked_on_lock_logout_discard_and_expiry(self):
        for reason in ("lock", "logout", "discard", "expiry"):
            with self.subTest(reason=reason):
                self.reset_state()
                preview = self.make_preview()
                event = self.state[REVOKE_KEY]
                store = SavedStore(self.state["vault"])
                callback = self.app.utility_face_page_download(preview, store)
                if reason == "lock":
                    self.app.lock_admin_page()
                elif reason == "logout":
                    self.app.clear_session()
                elif reason == "discard":
                    self.app.discard_all_handoff_state()
                if reason == "expiry":
                    expired = time.monotonic() + MAX_SECONDS + 1
                    with patch("time.monotonic", return_value=expired):
                        with self.assertRaisesRegex(ValueError, "expired"):
                            callback()
                else:
                    self.assertTrue(event.is_set())
                    self.assertNotIn(PREVIEW_KEY, self.state)
                    with self.assertRaisesRegex(ValueError, "cleared"):
                        callback()
                self.assertEqual(store.loads, 0)

    def test_read_only_archive_reload_retires_previews_for_rooms_settings_and_generation(self):
        for change in ("room", "settings", "generation"):
            with self.subTest(change=change):
                self.reset_state()
                preview = self.make_preview()
                event = self.state[REVOKE_KEY]
                store = SavedStore(self.state["vault"])
                callback = self.app.utility_face_page_download(preview, store)
                before = deepcopy(self.state["vault"])
                after = deepcopy(before)
                if change == "room":
                    after["rooms"]["R9002"]["fields"]["Diagnoses"] = "Updated synthetic diagnosis"
                elif change == "settings":
                    after["settings"]["diagnoses_destination"] = "Other"
                else:
                    after["reset_generation"] = "updated-synthetic-generation"
                self.app.retire_changed_downloads(before, after, revoke=False)
                self.assertTrue(event.is_set())
                self.assertNotIn(PREVIEW_KEY, self.state)
                with self.assertRaisesRegex(ValueError, "cleared"):
                    callback()
                self.assertEqual(store.loads, 0)

    def test_utilities_renders_face_page_before_notes_under_the_shared_grant(self):
        order = []
        with patch("face_page_utility.render_face_page_utility", side_effect=lambda *a, **k: order.append("face")) as face, \
                patch("note_utility.render_note_utility", side_effect=lambda *a, **k: order.append("notes")) as notes:
            self.app.utilities_page(None)
            self.assertEqual(order, ["face", "notes"])
            self.assertIs(face.call_args.kwargs["authorize"], self.app.require_admin)
            self.assertIs(face.call_args.kwargs["get_sources"], self.app.utility_face_page_sources)
            self.assertIs(notes.call_args.kwargs["authorize"], self.app.require_admin)
            self.app.lock_admin_page()
            self.app.utilities_page(None)
            self.assertEqual(order, ["face", "notes"])


if __name__ == "__main__":
    unittest.main()
