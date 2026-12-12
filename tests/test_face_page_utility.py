"""Standalone face-page actions with real rendering and test-only UI controls."""
from copy import deepcopy
from datetime import datetime, timedelta
from html import escape
from io import BytesIO
from threading import Event
import unittest
from unittest.mock import patch

from pypdf import PdfReader

from face_page_utility import (
    PREFIX, PREVIEW_KEY, REVOKE_KEY, clear_face_page, create_face_page,
    preview_matches, render_face_page_utility, source_signature,
)
from lab_windows import EASTERN, clock, display_clock
from models import new_sheet
from print_time import eastern_print_time
from safety_cover_render import safety_cover_html, safety_cover_pdf


NOW = datetime(2026, 12, 11, 12, 30, tzinfo=EASTERN)


def sources():
    result = {}
    for room in ("R9010", "R9002"):
        sheet = new_sheet(room)
        sheet["fields"]["Diagnoses"] = "Synthetic diagnosis"
        sheet["fields"]["Neurologic"] = "SYNTHETIC PATIENT HANDOFF BODY"
        result[room] = sheet
    return result


class Widgets:
    """Observe controls and lazy data without claiming native-browser coverage."""
    def __init__(self):
        self.session_state = {}
        self.pressed = set()
        self.buttons = []
        self.downloads = []
        self.embedded = []
        self.errors = []
        self.messages = []
        self.reruns = 0

    def subheader(self, text):
        self.messages.append(text)

    def caption(self, text):
        self.messages.append(text)

    def info(self, text):
        self.messages.append(text)

    def error(self, text):
        self.errors.append(text)

    def button(self, label, **kwargs):
        self.buttons.append((label, kwargs))
        if label in self.pressed:
            self.pressed.remove(label)
            return True
        return False

    def rerun(self):
        self.reruns += 1

    def embed_html(self, value, **kwargs):
        self.embedded.append((value, kwargs))

    def download_button(self, label, data, **kwargs):
        self.downloads.append((label, data, kwargs))


class FacePagePreviewTests(unittest.TestCase):
    def test_signature_covers_source_identity_content_and_census_without_order_dependence(self):
        current = sources()
        signature = source_signature(current)
        self.assertEqual(signature, source_signature(dict(reversed(list(current.items())))))
        for changed in ("content", "identity", "timestamp", "census"):
            with self.subTest(change=changed):
                other = deepcopy(current)
                if changed == "content":
                    other["R9002"]["fields"]["Diagnoses"] = "Changed source"
                elif changed == "identity":
                    other["R9002"]["id"] = "f" * 32
                elif changed == "timestamp":
                    other["R9002"]["updated_at"] = NOW.isoformat()
                else:
                    other.pop("R9010")
                self.assertNotEqual(signature, source_signature(other))
        with self.assertRaises(ValueError):
            source_signature({"R9099": current["R9002"]})

    def test_real_html_is_escaped_and_uses_a_private_sorted_snapshot_and_one_clock(self):
        current = sources()
        text = '<script>synthetic()</script>'
        current["R9002"]["viral_panel"]["rows"] = [{
            "id": "e" * 32, "component": text, "name": text, "result": "Detected",
            "date": "12/11/2026 10:00", "include": True}]
        before = deepcopy(current)
        state = {}
        observed = []

        def render(sheets, *, printed_at):
            observed.append((clock(), printed_at))
            return safety_cover_html(sheets, printed_at=printed_at)

        with patch("safety_cover_render.safety_cover_html", side_effect=render):
            self.assertTrue(create_face_page(state, current, authorize=lambda: True, printed_at=NOW))
        preview = state[PREVIEW_KEY]
        self.assertEqual([(NOW, NOW)], observed)
        self.assertEqual(NOW, preview["printed_at"])
        self.assertEqual(["R9002", "R9010"], list(preview["sources"]))
        self.assertEqual(current, before)
        self.assertIsNot(preview["sources"]["R9002"], current["R9002"])
        self.assertIn(escape(text), preview["html"])
        self.assertNotIn(text, preview["html"])
        self.assertIn(eastern_print_time(NOW), preview["html"])
        self.assertTrue(preview_matches(preview, current))
        current["R9002"]["fields"]["Diagnoses"] = "Later edit"
        self.assertEqual(before["R9002"], preview["sources"]["R9002"])
        self.assertFalse(preview_matches(preview, current))

    def test_authorization_is_required_before_and_after_generation(self):
        for grants, expected_renders in (([False], 0), ([True, False], 1)):
            with self.subTest(grants=grants):
                old = Event()
                state = {REVOKE_KEY: old, PREVIEW_KEY: {"old": True}, "unrelated": "keep"}
                sequence = iter(grants)
                with patch("safety_cover_render.safety_cover_html", wraps=safety_cover_html) as renderer:
                    created = create_face_page(state, sources(), authorize=lambda: next(sequence), printed_at=NOW)
                self.assertFalse(created)
                self.assertEqual(expected_renders, renderer.call_count)
                self.assertTrue(old.is_set())
                self.assertEqual({"unrelated": "keep"}, state)

    def test_refresh_revokes_prior_download_and_changes_the_captured_time(self):
        current, state = sources(), {}
        create_face_page(state, current, authorize=lambda: True, printed_at=NOW)
        old_event = state[REVOKE_KEY]
        old_preview = state[PREVIEW_KEY]
        later = NOW + timedelta(minutes=30)
        create_face_page(state, current, authorize=lambda: True, printed_at=later)
        self.assertTrue(old_event.is_set())
        self.assertFalse(state[REVOKE_KEY].is_set())
        self.assertIsNot(old_preview, state[PREVIEW_KEY])
        self.assertEqual(later, state[PREVIEW_KEY]["printed_at"])
        self.assertIn(eastern_print_time(later), state[PREVIEW_KEY]["html"])
        self.assertTrue(preview_matches(state[PREVIEW_KEY], current))

    def test_empty_invalid_and_interrupted_generation_never_publish_a_preview(self):
        for current, instant in (({}, NOW), ({"R9002": {}}, NOW), (sources(), NOW.replace(tzinfo=None))):
            with self.subTest(empty=not current, instant=instant):
                old = Event()
                state = {REVOKE_KEY: old, "unrelated": "keep"}
                with self.assertRaises(ValueError):
                    create_face_page(state, current, authorize=lambda: True, printed_at=instant)
                self.assertTrue(old.is_set())
                self.assertEqual({"unrelated": "keep"}, state)

        current, state = sources(), {}

        def interrupted(sheets, *, printed_at):
            clear_face_page(state)
            return "<div>Discarded synthetic preview</div>"

        with patch("safety_cover_render.safety_cover_html", side_effect=interrupted):
            self.assertFalse(create_face_page(state, current, authorize=lambda: True, printed_at=NOW))
        self.assertNotIn(PREVIEW_KEY, state)
        self.assertNotIn(REVOKE_KEY, state)

    def test_changed_source_during_generation_and_altered_snapshot_are_rejected(self):
        current, state = sources(), {}

        def changed(sheets, *, printed_at):
            current["R9002"]["fields"]["Diagnoses"] = "Changed during rendering"
            return safety_cover_html(sheets, printed_at=printed_at)

        with patch("safety_cover_render.safety_cover_html", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "handoffs changed"):
                create_face_page(state, current, authorize=lambda: True, printed_at=NOW)
        self.assertNotIn(PREVIEW_KEY, state)
        create_face_page(state, current, authorize=lambda: True, printed_at=NOW)
        state[PREVIEW_KEY]["sources"]["R9002"]["fields"]["Diagnoses"] = "Altered snapshot"
        self.assertFalse(preview_matches(state[PREVIEW_KEY], current))
        self.assertFalse(preview_matches(state[PREVIEW_KEY], {}))


class FacePageUiTests(unittest.TestCase):
    def setUp(self):
        self.ui = Widgets()
        self.current = sources()
        self.factory_calls = []
        self.pdf_calls = []

    def make_download(self, preview):
        self.factory_calls.append(preview)
        captured = deepcopy(preview)
        cancelled = self.ui.session_state[REVOKE_KEY]

        def download():
            if cancelled.is_set():
                raise ValueError("This synthetic download was revoked.")
            self.pdf_calls.append(captured["printed_at"])
            return safety_cover_pdf(list(captured["sources"].values()), captured["printed_at"])
        return download

    def render(self, *, authorize=lambda: True, get_sources=None, make_download=None):
        with display_clock(NOW):
            render_face_page_utility(
                self.ui, authorize=authorize, get_sources=get_sources or (lambda: self.current),
                make_download=make_download or self.make_download, embed_html=self.ui.embed_html)

    def show(self):
        self.ui.pressed.add("Show PICU Face Page")
        self.render()
        self.assertEqual(1, self.ui.reruns)
        self.render()

    def test_at_rest_does_not_generate_html_pdf_or_patient_handoffs(self):
        with patch("safety_cover_render.safety_cover_html") as html, \
                patch("safety_cover_render.safety_cover_pdf") as pdf, \
                patch("exports.handoff_pdf") as patient, \
                patch("exports.handoffs_pdf") as packet, \
                patch("education_print.education_handoffs_pdf") as education:
            self.render()
        for renderer in (html, pdf, patient, packet, education):
            renderer.assert_not_called()
        self.assertEqual([], self.factory_calls)
        self.assertEqual([], self.ui.embedded)
        self.assertEqual([], self.ui.downloads)
        self.assertEqual("Show PICU Face Page", self.ui.buttons[0][0])
        self.assertEqual("primary", self.ui.buttons[0][1]["type"])

    def test_show_reuses_cached_html_and_keeps_the_pdf_lazy_and_standalone(self):
        with patch("safety_cover_render.safety_cover_html", wraps=safety_cover_html) as renderer:
            self.show()
            self.render()
        self.assertEqual(1, renderer.call_count)
        self.assertEqual([], self.pdf_calls)
        self.assertIn("Refresh PICU Face Page", [label for label, _ in self.ui.buttons])
        html, kwargs = self.ui.embedded[-1]
        self.assertIn("overflow-x:auto", html)
        self.assertIn("min-width:1008px", html)
        self.assertIn(self.ui.session_state[PREVIEW_KEY]["html"], html)
        self.assertEqual({"height": 650, "scrolling": True}, kwargs)
        label, lazy, options = self.ui.downloads[-1]
        self.assertEqual("Download face page (PDF)", label)
        self.assertTrue(callable(lazy))
        self.assertEqual("picu_face_page.pdf", options["file_name"])
        self.assertEqual("application/pdf", options["mime"])
        self.assertEqual("ignore", options["on_click"])
        with display_clock(NOW + timedelta(days=3)):
            pdf = PdfReader(BytesIO(lazy()))
        self.assertEqual([NOW], self.pdf_calls)
        self.assertEqual(1, len(pdf.pages))
        text = pdf.pages[0].extract_text()
        self.assertIn("PICU Face Page", text)
        self.assertIn(eastern_print_time(NOW), text)
        self.assertNotIn("SYNTHETIC PATIENT HANDOFF BODY", text)

    def test_hide_refresh_and_external_revocation_invalidate_captured_downloads(self):
        for action in ("hide", "refresh", "revoked"):
            with self.subTest(action=action):
                self.setUp()
                self.show()
                lazy = self.ui.downloads[-1][1]
                event = self.ui.session_state[REVOKE_KEY]
                embedded = len(self.ui.embedded)
                if action == "revoked":
                    event.set()
                else:
                    self.ui.pressed.add("Hide face page" if action == "hide" else "Refresh PICU Face Page")
                self.render()
                self.assertTrue(event.is_set())
                with self.assertRaisesRegex(ValueError, "revoked"):
                    lazy()
                self.assertEqual(embedded, len(self.ui.embedded))
                if action == "refresh":
                    self.assertIn(PREVIEW_KEY, self.ui.session_state)
                    self.assertFalse(self.ui.session_state[REVOKE_KEY].is_set())
                else:
                    self.assertNotIn(PREVIEW_KEY, self.ui.session_state)

    def test_changed_empty_and_unauthorized_sources_clear_existing_preview(self):
        for changed in ("edited patient", "new patient", "empty", "access"):
            with self.subTest(change=changed):
                self.setUp()
                self.show()
                event = self.ui.session_state[REVOKE_KEY]
                embedded = len(self.ui.embedded)
                if changed == "edited patient":
                    self.current["R9002"]["fields"]["Diagnoses"] = "New diagnosis"
                elif changed == "new patient":
                    self.current["R9003"] = new_sheet("R9003")
                elif changed == "empty":
                    self.current.clear()
                self.render(authorize=lambda: changed != "access")
                self.assertTrue(event.is_set())
                self.assertNotIn(PREVIEW_KEY, self.ui.session_state)
                self.assertEqual(embedded, len(self.ui.embedded))

    def test_source_and_download_factory_errors_revoke_preview_and_report_safe_messages(self):
        for failure in ("source conflict", "source failure", "download factory", "render"):
            with self.subTest(failure=failure):
                self.setUp()
                self.show()
                event = self.ui.session_state[REVOKE_KEY]
                embedded = len(self.ui.embedded)

                def failed_source():
                    if failure == "source conflict":
                        raise ValueError("A saved handoff changed. Load that room's saved handoff first.")
                    raise RuntimeError("PRIVATE_FAILURE_SENTINEL")

                def failed_download(preview):
                    raise RuntimeError("PRIVATE_FAILURE_SENTINEL")

                if failure.startswith("source"):
                    self.render(get_sources=failed_source)
                elif failure == "download factory":
                    self.render(make_download=failed_download)
                else:
                    self.ui.pressed.add("Refresh PICU Face Page")
                    with patch("safety_cover_render.safety_cover_html", side_effect=RuntimeError("PRIVATE_FAILURE_SENTINEL")):
                        self.render()
                self.assertTrue(event.is_set())
                self.assertNotIn(PREVIEW_KEY, self.ui.session_state)
                self.assertEqual(embedded, len(self.ui.embedded))
                self.assertTrue(self.ui.errors)
                self.assertNotIn("PRIVATE_FAILURE_SENTINEL", " ".join(self.ui.errors))
                if failure == "source conflict":
                    self.assertIn("A saved handoff changed", self.ui.errors[-1])


if __name__ == "__main__":
    unittest.main()
