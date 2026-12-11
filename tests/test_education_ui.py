"""Education callbacks with a fake session, authenticated actions and local storage."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import importlib.util
import sys
from types import ModuleType
import unittest

# Keep this suite independent of an optional local requests installation. The
# deployment dependency is unchanged, and no test may construct a real session.
if "requests" not in sys.modules and importlib.util.find_spec("requests") is None:
    requests_stub = ModuleType("requests")
    requests_stub.RequestException = type("RequestException", (Exception,), {})
    requests_stub.Timeout = type("Timeout", (requests_stub.RequestException,), {})
    def no_network_session(*args, **kwargs):
        raise AssertionError("Education callback tests do not use a real HTTP session.")
    requests_stub.Session = no_network_session
    sys.modules["requests"] = requests_stub

from pypdf import PdfWriter

from education_print import normalize_education_pdf
from education_store import (
    EducationStore, INDEX_PATH, create_topic, default_education, update_topic,
    upsert_topic, utc_timestamp, validate_education, validate_topic_fields,
)
from education_ui import (
    PREFIX, _seed_editor, editor_rules, reload_education, render_education,
    save_exclusions, save_service, save_topic,
)
from github_store import ConflictError, StorageError


STAMP = datetime(2020, 1, 1, tzinfo=timezone.utc)


def ident(value):
    return format(value, "032x")


def descriptor(value=1):
    return {"asset_id": ident(value), "git_sha": format(value, "040x"),
            "sha256": format(value, "064x"), "size": 100}


def existing_library():
    page = create_topic("Synthetic teaching page", [
        {"kind": "diagnosis", "value": "asthma", "match": "contains"}],
        descriptor(), now=STAMP)
    page["id"] = ident(1)
    page["revision"] = ident(2)
    return upsert_topic(default_education(), page)


def pdf_bytes(pages=1):
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    output = BytesIO()
    writer.write(output)
    writer.close()
    return output.getvalue()


MONITORING_RULE = {"kind": "monitoring", "value": "icp_cpp", "match": "exact"}
LEGACY_OVERDOSE_RULE = {"kind": "diagnosis_group", "value": "overdose", "match": "exact"}


class WidgetScope:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class Widgets:
    """Record the actual rendered controls without simulating a browser."""
    def __init__(self, state):
        self.session_state = state
        self.calls = []

    def _record(self, method, label, args, kwargs):
        self.calls.append((method, label, args, kwargs))

    def form(self, label, *args, **kwargs):
        self._record("form", label, args, kwargs)
        return WidgetScope()

    def expander(self, label, *args, **kwargs):
        self._record("expander", label, args, kwargs)
        return WidgetScope()

    def selectbox(self, label, options, **kwargs):
        self._record("selectbox", label, (options,), kwargs)
        return self.session_state.get(kwargs.get("key"), options[0])

    def multiselect(self, label, options, **kwargs):
        self._record("multiselect", label, (options,), kwargs)
        return self.session_state.get(kwargs.get("key"), [])

    def __getattr__(self, method):
        if method not in {"caption", "info", "error", "success", "button", "checkbox",
                          "text_input", "text_area", "file_uploader", "form_submit_button",
                          "dataframe", "download_button"}:
            raise AttributeError(method)

        def widget(label, *args, **kwargs):
            self._record(method, label, args, kwargs)
            if method in {"button", "form_submit_button", "download_button"}:
                return False
            return self.session_state.get(kwargs.get("key"))
        return widget


class Authorization:
    def __init__(self, events, values=(True,)):
        self.events = events
        self.values = list(values)
        self.calls = 0
        self.last = None

    def __call__(self):
        self.last = self.values[min(self.calls, len(self.values) - 1)]
        self.calls += 1
        self.events.append(("authorize", self.last))
        return self.last


class FakeStore:
    def __init__(self, data=None, *, events=None, authorization=None):
        self.library = deepcopy(data if data is not None else default_education())
        self.events = events if events is not None else []
        self.authorization = authorization
        self.generation = 1
        self.sha = format(self.generation, "040x")
        self.saved = []
        self.uploads = []
        self.loaded = 0
        self.before_save = None
        self.load_error = False
        self.save_error = False

    def load(self):
        self.events.append(("load",))
        self.loaded += 1
        if self.load_error:
            raise StorageError("Synthetic unreadable storage.")
        return deepcopy(self.library), self.sha

    def _authorized(self):
        if self.authorization is not None and self.authorization.last is not True:
            raise AssertionError("A callback attempted a write without authorization.")

    def save(self, data, expected_sha):
        self._authorized()
        self.events.append(("save",))
        validate_education(data)
        if self.before_save is not None:
            callback, self.before_save = self.before_save, None
            callback(self)
        if self.save_error:
            raise StorageError("Synthetic unconfirmed save.")
        if expected_sha != self.sha:
            raise ConflictError("Synthetic stale version.")
        self.library = deepcopy(data)
        self.generation += 1
        self.sha = format(self.generation, "040x")
        self.saved.append((deepcopy(data), expected_sha))
        return self.sha

    def upload_pdf(self, data):
        self._authorized()
        self.events.append(("upload",))
        normalized = normalize_education_pdf(data)
        digest = sha256(normalized).hexdigest()
        for topic in self.library["topics"]:
            if topic["pdf"]["sha256"] == digest:
                return deepcopy(topic["pdf"])
        self.uploads.append(normalized)
        return {"asset_id": ident(100 + len(self.uploads)),
                "git_sha": format(100 + len(self.uploads), "040x"),
                "sha256": digest, "size": len(normalized)}

    def record_delivery(self):
        topic = self.library["topics"][0]
        self.library["history"][topic["id"]] = {
            "packet_id": ident(50), "printed_at": utc_timestamp(STAMP),
            "revision": topic["revision"]}
        self.generation += 1
        self.sha = format(self.generation, "040x")


class EducationCallbacksTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.authorization = Authorization(self.events)
        self.store = FakeStore(existing_library(), events=self.events,
                               authorization=self.authorization)
        self.state = {
            PREFIX + "library": deepcopy(self.store.library),
            PREFIX + "sha": self.store.sha,
            PREFIX + "service": False,
            PREFIX + "service_labels": "Ped Cardiothoracic Surgery",
            PREFIX + "selected": ident(1),
            PREFIX + "upload_generation": 0,
            PREFIX + "editor_revision": (ident(1), ident(2)),
            PREFIX + "edit_title": "Edited synthetic teaching page",
            PREFIX + "edit_diagnoses": "asthma",
            PREFIX + "edit_medications": "",
            PREFIX + "edit_modes": "",
            PREFIX + "edit_monitoring": [],
            PREFIX + "edit_match": "contains",
            PREFIX + "edit_match_mode": "any",
            PREFIX + "edit_enabled": True,
        }

    def grant(self, *values):
        self.authorization = Authorization(self.events, values)
        self.store.authorization = self.authorization
        return self.authorization

    def assert_notice(self, kind):
        self.assertEqual(kind, self.state[PREFIX + "notice"][0])

    def make_new(self):
        self.state[PREFIX + "selected"] = "__new__"
        self.state[PREFIX + "upload_0"] = BytesIO(pdf_bytes())

    def test_all_callbacks_require_the_existing_authorizer_before_storage_access(self):
        for callback in (reload_education, save_service, save_exclusions, save_topic):
            with self.subTest(callback=callback.__name__):
                self.events.clear()
                before = deepcopy(self.store.library)
                callback(self.state, self.store, self.grant(False))
                self.assertEqual([("authorize", False)], self.events)
                self.assertEqual(before, self.store.library)
                self.assertEqual([], self.store.saved)
                self.assertEqual([], self.store.uploads)

    def test_reload_rechecks_authorization_before_showing_decrypted_content(self):
        before = deepcopy(self.state)
        reload_education(self.state, self.store, self.grant(True, False))
        self.assertEqual(before, self.state)
        self.assertEqual([("authorize", True), ("load",), ("authorize", False)], self.events)

    def test_reload_refreshes_cache_and_clears_stale_upload_without_writing(self):
        self.store.record_delivery()
        self.store.library["excluded_services"] = [
            "Ped Cardiothoracic Surgery", "Pediatric Cardiothoracic Surgery"]
        self.state[PREFIX + "upload_0"] = BytesIO(pdf_bytes())
        self.state[PREFIX + "load_error"] = "Previous failure"
        reload_education(self.state, self.store, self.authorization)
        self.assertEqual(self.store.library, self.state[PREFIX + "library"])
        self.assertEqual(self.store.sha, self.state[PREFIX + "sha"])
        self.assertEqual("Ped Cardiothoracic Surgery\nPediatric Cardiothoracic Surgery",
                         self.state[PREFIX + "service_labels"])
        self.assertNotIn(PREFIX + "upload_0", self.state)
        self.assertNotIn(PREFIX + "editor_revision", self.state)
        self.assertNotIn(PREFIX + "load_error", self.state)
        self.assertEqual(1, self.state[PREFIX + "upload_generation"])
        self.assertEqual([], self.store.saved)
        self.state[PREFIX + "library"]["topics"][0]["title"] = "Local draft"
        self.assertNotEqual("Local draft", self.store.library["topics"][0]["title"])

    def test_reload_failure_preserves_current_draft(self):
        self.store.load_error = True
        previous = deepcopy(self.state[PREFIX + "library"])
        reload_education(self.state, self.store, self.authorization)
        self.assertEqual(previous, self.state[PREFIX + "library"])
        self.assertIn(PREFIX + "load_error", self.state)
        self.assertEqual([], self.store.saved)

    def test_service_toggles_are_persistent_and_preserve_new_history(self):
        self.store.record_delivery()
        history = deepcopy(self.store.library["history"])
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                self.events.clear()
                self.state[PREFIX + "service"] = enabled
                save_service(self.state, self.store, self.authorization)
                self.assertIs(enabled, self.store.library["on_service"])
                self.assertEqual(history, self.store.library["history"])
                self.assertEqual(self.store.library, self.state[PREFIX + "library"])
                self.assertEqual([("authorize", True), ("load",), ("authorize", True), ("save",)],
                                 self.events)
                self.assert_notice("success")

    def test_service_and_exclusion_writes_recheck_authorization_after_loading(self):
        for callback in (save_service, save_exclusions):
            with self.subTest(callback=callback.__name__):
                self.events.clear()
                before = deepcopy(self.store.library)
                callback(self.state, self.store, self.grant(True, False))
                self.assertEqual(before, self.store.library)
                self.assertEqual([], self.store.saved)
                self.assertEqual([("authorize", True), ("load",), ("authorize", False)], self.events)

    def test_failed_service_save_restores_the_last_confirmed_setting(self):
        self.state[PREFIX + "service"] = True
        self.store.save_error = True
        save_service(self.state, self.store, self.authorization)
        self.assertFalse(self.state[PREFIX + "service"])
        self.assertFalse(self.store.library["on_service"])
        self.assert_notice("error")

    def test_exclusion_update_uses_fresh_history_and_deduplicates_exact_labels(self):
        self.store.record_delivery()
        history = deepcopy(self.store.library["history"])
        self.state[PREFIX + "service_labels"] = (
            "  Ped Cardiothoracic Surgery\nPED CARDIOTHORACIC SURGERY\n"
            "Pediatric Cardiothoracic Surgery\n")
        save_exclusions(self.state, self.store, self.authorization)
        self.assertEqual(["Ped Cardiothoracic Surgery", "Pediatric Cardiothoracic Surgery"],
                         self.store.library["excluded_services"])
        self.assertEqual(history, self.store.library["history"])
        self.assert_notice("success")

    def test_invalid_service_exclusions_do_not_write_the_index(self):
        for value in (" \n", 3, "A" * 161):
            with self.subTest(value=value):
                self.state[PREFIX + "service_labels"] = value
                before = deepcopy(self.store.library)
                save_exclusions(self.state, self.store, self.authorization)
                self.assertEqual([], self.store.saved)
                self.assertEqual(before, self.store.library)
                self.assert_notice("error")

    def test_new_topic_validates_pdf_rules_and_uses_an_authorized_write_for_each(self):
        self.make_new()
        # A stale value from the retired checkbox must not create a hidden rule.
        self.state[PREFIX + "edit_overdose"] = True
        self.state[PREFIX + "edit_monitoring"] = ["icp_cpp"]
        self.state[PREFIX + "edit_medications"] = "Dobutamine\ndobutamine\n"
        self.state[PREFIX + "edit_modes"] = "PRVC"
        save_topic(self.state, self.store, self.authorization)
        created = self.store.library["topics"][-1]
        self.assertEqual(2, len(self.store.library["topics"]))
        self.assertEqual("any", created["match_mode"])
        self.assertCountEqual([
            {"kind": "diagnosis", "value": "asthma", "match": "contains"},
            {"kind": "medication", "value": "Dobutamine", "match": "contains"},
            {"kind": "ventilator_mode", "value": "PRVC", "match": "exact"},
            MONITORING_RULE], created["rules"])
        self.assertEqual(sha256(self.store.uploads[0]).hexdigest(), created["pdf"]["sha256"])
        self.assertEqual(created["id"], self.state[PREFIX + "selected"])
        self.assertNotIn(PREFIX + "upload_0", self.state)
        self.assertEqual(1, self.state[PREFIX + "upload_generation"])
        self.assertEqual([("authorize", True), ("authorize", True), ("upload",),
                          ("load",), ("authorize", True), ("save",)], self.events)
        self.assert_notice("success")

    def test_upload_rechecks_authorization_and_does_not_write_when_denied(self):
        self.make_new()
        save_topic(self.state, self.store, self.grant(True, False))
        self.assertEqual([], self.store.uploads)
        self.assertEqual([], self.store.saved)
        self.assertEqual([("authorize", True), ("authorize", False)], self.events)

    def test_revoked_grant_after_upload_does_not_save_or_expose_a_new_topic(self):
        self.make_new()
        before = deepcopy(self.state[PREFIX + "library"])
        save_topic(self.state, self.store, self.grant(True, True, False))
        self.assertEqual(1, len(self.store.uploads))
        self.assertEqual([], self.store.saved)
        self.assertEqual(before, self.state[PREFIX + "library"])
        self.assertEqual(1, len(self.store.library["topics"]))

    def test_edit_rechecks_authorization_before_its_index_write(self):
        before = deepcopy(self.store.library)
        save_topic(self.state, self.store, self.grant(True, False))
        self.assertEqual([], self.store.saved)
        self.assertEqual(before, self.store.library)
        self.assertEqual([("authorize", True), ("load",), ("authorize", False)], self.events)

    def test_edit_pdf_and_rules_preserve_identity_cooldown_and_fresh_history(self):
        original = deepcopy(self.store.library["topics"][0])
        self.store.record_delivery()
        history = deepcopy(self.store.library["history"])
        self.state[PREFIX + "upload_0"] = BytesIO(pdf_bytes())
        self.state[PREFIX + "edit_medications"] = "dobutamine"
        self.state[PREFIX + "edit_enabled"] = False
        self.state[PREFIX + "edit_match_mode"] = "all"
        save_topic(self.state, self.store, self.authorization)
        edited = self.store.library["topics"][0]
        self.assertEqual(1, len(self.store.library["topics"]))
        self.assertEqual(original["id"], edited["id"])
        self.assertEqual(original["created_at"], edited["created_at"])
        self.assertNotEqual(original["revision"], edited["revision"])
        self.assertNotEqual(original["pdf"], edited["pdf"])
        self.assertFalse(edited["enabled"])
        self.assertEqual("all", edited["match_mode"])
        self.assertEqual(history, self.store.library["history"])
        self.assertEqual(history, self.state[PREFIX + "library"]["history"])
        self.assert_notice("success")

    def test_concurrent_topic_edit_is_rejected_and_form_is_kept(self):
        self.store.library["topics"][0] = update_topic(
            self.store.library["topics"][0], title="Saved in another session")
        before = deepcopy(self.store.library)
        save_topic(self.state, self.store, self.authorization)
        self.assertEqual(before, self.store.library)
        self.assertEqual([], self.store.saved)
        self.assertEqual("Edited synthetic teaching page", self.state[PREFIX + "edit_title"])
        self.assertIn("changed in another session", self.state[PREFIX + "notice"][1])
        self.assert_notice("error")

    def test_history_race_at_save_is_refused_without_overwriting_new_receipt(self):
        self.store.before_save = lambda store: store.record_delivery()
        save_topic(self.state, self.store, self.authorization)
        self.assertEqual([], self.store.saved)
        self.assertIn(ident(1), self.store.library["history"])
        self.assertEqual("Synthetic teaching page", self.store.library["topics"][0]["title"])
        self.assertEqual("Edited synthetic teaching page", self.state[PREFIX + "edit_title"])
        self.assert_notice("error")

    def test_invalid_topic_forms_do_not_write_the_index(self):
        cases = (
            ("edit_title", "  "),
            ("edit_title", "A" * 161),
            ("edit_diagnoses", ""),
            ("edit_diagnoses", "\n".join("condition " + str(i) for i in range(31))),
            ("edit_match", "regex"),
            ("edit_match_mode", "either"),
        )
        for key, value in cases:
            with self.subTest(key=key, value=value):
                state = deepcopy(self.state)
                state[PREFIX + key] = value
                before = deepcopy(self.store.library)
                save_topic(state, self.store, self.authorization)
                self.assertEqual([], self.store.saved)
                self.assertEqual(before, self.store.library)
                self.assertEqual("error", state[PREFIX + "notice"][0])

    def test_new_topic_requires_a_single_page_readable_pdf(self):
        for upload in (None, BytesIO(b"invalid synthetic PDF"), BytesIO(pdf_bytes(pages=2))):
            with self.subTest(upload=upload is None):
                state = deepcopy(self.state)
                state[PREFIX + "selected"] = "__new__"
                if upload is not None:
                    state[PREFIX + "upload_0"] = upload
                save_topic(state, self.store, self.authorization)
                self.assertEqual([], self.store.saved)
                self.assertEqual([], self.store.uploads)
                self.assertEqual("error", state[PREFIX + "notice"][0])

    def test_invalid_new_topic_fields_are_rejected_before_upload_or_load(self):
        self.make_new()
        cases = (
            ("edit_title", "A" * 161),
            ("edit_diagnoses", "\n".join("condition " + str(i) for i in range(31))),
            ("edit_match_mode", "either"),
            ("edit_match", "regex"),
        )
        for key, value in cases:
            with self.subTest(key=key):
                self.events.clear()
                state = deepcopy(self.state)
                state[PREFIX + key] = value
                save_topic(state, self.store, self.authorization)
                self.assertEqual([], self.store.uploads)
                self.assertEqual([], self.store.saved)
                self.assertEqual(0, self.store.loaded)
                self.assertEqual([("authorize", True)], self.events)
                self.assertEqual("error", state[PREFIX + "notice"][0])

    def test_duplicate_pdf_cannot_create_another_topic_or_reset_history(self):
        data = pdf_bytes()
        self.authorization()
        self.store.library["topics"][0]["pdf"] = self.store.upload_pdf(data)
        self.store.record_delivery()
        history = deepcopy(self.store.library["history"])
        self.state[PREFIX + "library"] = deepcopy(self.store.library)
        self.make_new()
        save_topic(self.state, self.store, self.authorization)
        self.assertEqual([], self.store.saved)
        self.assertEqual(1, len(self.store.library["topics"]))
        self.assertEqual(history, self.store.library["history"])
        self.assertIn("already in Education", self.state[PREFIX + "notice"][1])

    def test_monitoring_only_topic_roundtrips_through_encrypted_storage_and_keeps_history(self):
        from tests.test_education_store import FakeVault

        vault = FakeVault()
        backend = EducationStore(vault)
        self.make_new()
        self.state[PREFIX + "edit_title"] = "Synthetic ICP teaching sheet"
        self.state[PREFIX + "edit_diagnoses"] = ""
        self.state[PREFIX + "edit_monitoring"] = ["icp_cpp"]
        save_topic(self.state, backend, self.authorization)
        self.assert_notice("success")

        saved, sha = backend.load()
        self.assertEqual(1, len(saved["topics"]))
        original = deepcopy(saved["topics"][0])
        self.assertEqual([MONITORING_RULE], original["rules"])
        self.assertEqual("any", original["match_mode"])
        self.assertEqual(original["id"], self.state[PREFIX + "selected"])
        self.assertTrue(backend.load_pdf(original["pdf"]).startswith(b"%PDF-"))
        self.assertNotIn(b"Synthetic ICP teaching sheet", vault.files[INDEX_PATH][0])
        self.assertNotIn(b"icp_cpp", vault.files[INDEX_PATH][0])

        saved["history"][original["id"]] = {
            "packet_id": ident(99), "printed_at": utc_timestamp(STAMP),
            "revision": original["revision"]}
        backend.save(saved, sha)
        history = deepcopy(saved["history"])
        self.state[PREFIX + "edit_title"] = "Edited synthetic ICP teaching sheet"
        self.state[PREFIX + "edit_match_mode"] = "all"
        self.state[PREFIX + "edit_medications"] = "dobutamine"
        save_topic(self.state, backend, self.authorization)
        self.assert_notice("success")
        edited_library, _ = backend.load()
        edited = edited_library["topics"][0]
        self.assertEqual(original["id"], edited["id"])
        self.assertEqual(original["created_at"], edited["created_at"])
        self.assertEqual(original["pdf"], edited["pdf"])
        self.assertNotEqual(original["revision"], edited["revision"])
        self.assertEqual("all", edited["match_mode"])
        self.assertCountEqual([MONITORING_RULE, {"kind": "medication", "value": "dobutamine",
                                               "match": "contains"}], edited["rules"])
        self.assertEqual(history, edited_library["history"])

    def test_monitoring_choices_are_explicit_deduplicated_and_validated_before_storage(self):
        self.state[PREFIX + "edit_monitoring"] = ["icp_cpp", "icp_cpp"]
        rules = editor_rules(self.state)
        self.assertEqual(1, rules.count(MONITORING_RULE))
        for value in ("icp_cpp", None, ["cpp"], ["icp_cpp", "unknown"], ["icp_cpp", 1]):
            with self.subTest(value=value):
                state = deepcopy(self.state)
                state[PREFIX + "edit_monitoring"] = value
                save_topic(state, self.store, self.authorization)
                self.assertEqual([], self.store.saved)
                self.assertEqual([], self.store.uploads)
                self.assertEqual(0, self.store.loaded)
                self.assertEqual("error", state[PREFIX + "notice"][0])

    def test_saved_monitoring_is_seeded_and_stale_overdose_state_is_cleared_on_every_render(self):
        topic = update_topic(self.store.library["topics"][0], rules=[MONITORING_RULE],
                             match_mode="all")
        self.state[PREFIX + "edit_overdose"] = True
        _seed_editor(self.state, topic)
        self.assertEqual(["icp_cpp"], self.state[PREFIX + "edit_monitoring"])
        self.assertEqual("", self.state[PREFIX + "edit_diagnoses"])
        self.assertEqual("all", self.state[PREFIX + "edit_match_mode"])
        self.assertNotIn(PREFIX + "edit_overdose", self.state)
        self.state[PREFIX + "edit_diagnoses"] = "Unsaved manual diagnosis"
        self.state[PREFIX + "edit_overdose"] = True
        _seed_editor(self.state, topic)
        self.assertNotIn(PREFIX + "edit_overdose", self.state)
        self.assertEqual("Unsaved manual diagnosis", self.state[PREFIX + "edit_diagnoses"])

    def test_render_has_monitoring_selector_and_no_overdose_checkbox(self):
        self.state[PREFIX + "edit_overdose"] = True
        widgets = Widgets(self.state)
        render_education(widgets, self.store, authorize=self.authorization, get_sources=lambda: {})
        checkbox_labels = [label for method, label, _, _ in widgets.calls if method == "checkbox"]
        self.assertFalse(any("overdose" in label.casefold() for label in checkbox_labels))
        monitor = [call for call in widgets.calls if call[0:2] == ("multiselect", "Monitoring triggers")]
        self.assertEqual(1, len(monitor))
        self.assertEqual(["icp_cpp"], monitor[0][2][0])
        self.assertEqual(PREFIX + "edit_monitoring", monitor[0][3]["key"])
        self.assertEqual("ICP / CPP monitoring", monitor[0][3]["format_func"]("icp_cpp"))
        self.assertEqual([], self.state[PREFIX + "edit_monitoring"])
        self.assertNotIn(PREFIX + "edit_overdose", self.state)
        self.assertFalse(any(method == "caption" and "overdose" in str(label).casefold()
                             for method, label, _, _ in widgets.calls))
        self.assertEqual([], self.store.saved)

    def test_legacy_shortcut_is_visible_until_explicit_manual_replacement(self):
        legacy = update_topic(self.store.library["topics"][0], rules=[LEGACY_OVERDOSE_RULE])
        self.store.library["topics"][0] = legacy
        self.store.record_delivery()
        before = deepcopy(self.store.library)
        self.state[PREFIX + "library"] = deepcopy(before)
        widgets = Widgets(self.state)
        render_education(widgets, self.store, authorize=self.authorization, get_sources=lambda: {})
        captions = [label for method, label, _, _ in widgets.calls if method == "caption"]
        self.assertTrue(any("saved overdose shortcut" in label for label in captions))
        self.assertEqual(before, self.store.library)
        self.assertNotIn(PREFIX + "edit_overdose", self.state)
        self.assertEqual("", self.state[PREFIX + "edit_diagnoses"])

        self.state[PREFIX + "edit_diagnoses"] = "overdose\npoisoning"
        self.state[PREFIX + "edit_overdose"] = True
        save_topic(self.state, self.store, self.authorization)
        self.assert_notice("success")
        replaced = self.store.library["topics"][0]
        self.assertEqual(legacy["id"], replaced["id"])
        self.assertEqual(legacy["pdf"], replaced["pdf"])
        self.assertEqual(before["history"], self.store.library["history"])
        self.assertEqual([
            {"kind": "diagnosis", "value": "overdose", "match": "contains"},
            {"kind": "diagnosis", "value": "poisoning", "match": "contains"}], replaced["rules"])
        self.assertNotIn(LEGACY_OVERDOSE_RULE, replaced["rules"])

    def test_retired_checkbox_alone_cannot_save_an_invisible_shortcut(self):
        self.state[PREFIX + "edit_diagnoses"] = ""
        self.state[PREFIX + "edit_overdose"] = True
        before = deepcopy(self.store.library)
        save_topic(self.state, self.store, self.authorization)
        self.assert_notice("error")
        self.assertEqual(before, self.store.library)
        self.assertEqual([], self.store.saved)
        self.assertEqual(0, self.store.loaded)

    def test_storage_validation_accepts_only_the_supported_monitoring_rule(self):
        validate_topic_fields("Synthetic monitoring", [MONITORING_RULE])
        # Existing encrypted libraries remain readable until their owner edits them.
        validate_topic_fields("Existing synthetic shortcut", [LEGACY_OVERDOSE_RULE])
        for invalid in (
            {"kind": "monitoring", "value": "cpp", "match": "exact"},
            {"kind": "monitoring", "value": "icp_cpp", "match": "contains"},
            {"kind": "monitoring", "value": "anything", "match": "exact"},
        ):
            with self.subTest(rule=invalid):
                with self.assertRaises(ValueError):
                    validate_topic_fields("Synthetic invalid monitoring", [invalid])


if __name__ == "__main__":
    unittest.main()
