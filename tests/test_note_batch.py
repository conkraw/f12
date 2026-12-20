"""Stdlib tests for atomic note ZIPs, guards, and optional note controls."""
from contextlib import nullcontext
from copy import deepcopy
from io import BytesIO
from threading import Event
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from census_guard import guard_download, saved_room_version
from models import new_sheet, new_vault
import note_batch
from note_batch import (
    BATCH_BUILD_KEY, BATCH_KEY, BATCH_REVOKE_KEY, batch_matches,
    clear_note_batch, create_note_batch,
)
from note_generator import generate_note
import note_utility
from note_utility import (
    DRAFT_KEY, PREFIX, REVOKE_KEY, SELECTION_KEY, STYLE_KEY,
    clear_note_draft, create_note_draft, note_download, render_note_utility,
)
from note_word import render_note_docx


def sources():
    result = {}
    for room, diagnosis in (("R9010", "Noonan syndrome"), ("R9002", "DiGeorge syndrome")):
        sheet = new_sheet(room)
        sheet["fields"]["Diagnoses"] = diagnosis
        result[room] = sheet
    return result


def word_text(value):
    with ZipFile(BytesIO(value)) as package:
        if package.testzip() is not None:
            raise AssertionError("Corrupt Word document")
        root = ET.fromstring(package.read("word/document.xml"))
    return "".join(node.text or "" for node in root.iter(
        "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))


class NoteBatchTests(unittest.TestCase):
    def test_real_word_documents_are_separate_sorted_and_match_chosen_type(self):
        current = sources()
        before = deepcopy(current)
        for kind in ("progress", "attestation"):
            with self.subTest(note_type=kind):
                state = {}
                self.assertTrue(create_note_batch(state, current, authorize=lambda: True,
                                                 settings={}, note_type=kind))
                batch = state[BATCH_KEY]
                self.assertEqual(batch["rooms"], ["R9002", "R9010"])
                prefix = "attending_attestation_" if kind == "attestation" else "picu_progress_note_"
                with ZipFile(BytesIO(batch["zip_bytes"])) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(archive.namelist(), [prefix + room + ".docx" for room in batch["rooms"]])
                    first = word_text(archive.read(prefix + "R9002.docx"))
                    second = word_text(archive.read(prefix + "R9010.docx"))
                self.assertIn("@ACKZDIGEORGESYNDROME@", first)
                self.assertNotIn("@ACKZNOONANSYNDROME@", first)
                self.assertIn("@ACKZNOONANSYNDROME@", second)
                self.assertNotIn("@ACKZDIGEORGESYNDROME@", second)
                self.assertTrue(batch_matches(batch, current, note_type=kind, settings={}, clinical_settings={}))
                self.assertNotIn("result", batch)
                self.assertNotIn("sheets", batch)
                self.assertNotIn(BATCH_BUILD_KEY, state)
        self.assertEqual(current, before)

    def test_thirty_five_handoffs_produce_thirty_five_complete_documents(self):
        current = {}
        for index in range(35):
            room = "R" + str(9200 + index)
            current[room] = new_sheet(room)
            current[room]["fields"]["Diagnoses"] = "Synthetic handoff"
        state = {}
        self.assertTrue(create_note_batch(state, current, authorize=lambda: True, settings={}))
        with ZipFile(BytesIO(state[BATCH_KEY]["zip_bytes"])) as archive:
            self.assertEqual(len(archive.namelist()), 35)
            self.assertEqual(len(set(archive.namelist())), 35)
            for name in archive.namelist():
                self.assertIn("@ACKZCRITICALCARETIME@", word_text(archive.read(name)))

    def test_reordered_input_has_same_names_and_bytes_and_revokes_old_zip(self):
        current = sources()
        state = {}
        create_note_batch(state, current, authorize=lambda: True, settings={})
        first = state[BATCH_KEY]["zip_bytes"]
        previous = state[BATCH_REVOKE_KEY]
        create_note_batch(state, dict(reversed(list(current.items()))), authorize=lambda: True, settings={})
        self.assertEqual(state[BATCH_KEY]["zip_bytes"], first)
        self.assertTrue(previous.is_set())

    def test_batch_keeps_existing_single_note_review_choices(self):
        current = sources()
        state = {}
        create_note_draft(state, current["R9002"], authorize=lambda: True,
                          settings={}, selected_ids=[])
        draft = state[DRAFT_KEY]
        event = state[REVOKE_KEY]
        create_note_batch(state, current, authorize=lambda: True, settings={})
        self.assertIs(state[DRAFT_KEY], draft)
        self.assertEqual(state[SELECTION_KEY], [])
        self.assertFalse(event.is_set())
        self.assertIsNot(event, state[BATCH_REVOKE_KEY])

    def test_generation_failure_never_publishes_a_partial_archive(self):
        current = sources()
        state = {}
        create_note_batch(state, current, authorize=lambda: True, settings={})
        previous = state[BATCH_KEY]
        event = state[BATCH_REVOKE_KEY]
        calls = []

        def failing(sheet, **kwargs):
            calls.append(sheet["room"])
            if len(calls) == 2:
                raise RuntimeError("Synthetic renderer failure")
            return generate_note(sheet, **kwargs)

        with self.assertRaises(RuntimeError):
            create_note_batch(state, current, authorize=lambda: True,
                              settings={}, generator=failing)
        self.assertEqual(calls, ["R9002", "R9010"])
        self.assertIs(state[BATCH_KEY], previous)
        self.assertFalse(event.is_set())
        self.assertNotIn(BATCH_BUILD_KEY, state)

    def test_invalid_word_document_never_publishes_archive(self):
        state = {}
        with self.assertRaises(ValueError):
            create_note_batch(state, sources(), authorize=lambda: True, settings={},
                              word_renderer=lambda *args, **kwargs: b"PK not a document")
        self.assertNotIn(BATCH_KEY, state)
        self.assertNotIn(BATCH_BUILD_KEY, state)

    def test_access_is_checked_before_generation_and_after_rendering(self):
        calls = []
        state = {}
        self.assertFalse(create_note_batch(state, sources(), authorize=lambda: False,
                                          settings={}, generator=lambda *a, **k: calls.append("called")))
        self.assertEqual(calls, [])
        allowed = [True]

        def revoke(result, **kwargs):
            value = render_note_docx(result, **kwargs)
            allowed[0] = False
            return value

        self.assertFalse(create_note_batch(state, sources(), authorize=lambda: allowed[0],
                                          settings={}, word_renderer=revoke))
        self.assertNotIn(BATCH_KEY, state)
        self.assertNotIn(BATCH_BUILD_KEY, state)

    def test_explicit_clear_during_rendering_prevents_republication(self):
        state = {}

        def clear(result, **kwargs):
            value = render_note_docx(result, **kwargs)
            clear_note_draft(state, all_values=True)
            return value

        self.assertFalse(create_note_batch(state, sources(), authorize=lambda: True,
                                          settings={}, word_renderer=clear))
        self.assertFalse(any(key.startswith(PREFIX) for key in state))

    def test_changed_or_empty_source_before_or_after_build_revokes_archive(self):
        for when in ("before", "after", "empty"):
            with self.subTest(when=when):
                current = sources()
                state = {}
                create_note_batch(state, current, authorize=lambda: True, settings={})
                event = state[BATCH_REVOKE_KEY]
                reads = []

                def latest():
                    reads.append(True)
                    if when == "empty":
                        return {}
                    if when == "before" or len(reads) > 1:
                        changed = deepcopy(current)
                        changed["R9002"]["fields"]["Diagnoses"] = "Asthma"
                        return changed
                    return current

                with self.assertRaises(ValueError):
                    create_note_batch(state, current, authorize=lambda: True,
                                      settings={}, get_sources=latest)
                self.assertTrue(event.is_set())
                self.assertNotIn(BATCH_KEY, state)

    def test_source_membership_identity_settings_and_format_are_checked(self):
        current = sources()
        state = {}
        clinical = {"diagnoses_destination": "Diagnoses"}
        create_note_batch(state, current, authorize=lambda: True, settings={}, clinical_settings=clinical)
        batch = state[BATCH_KEY]
        changed = deepcopy(current)
        changed["R9002"]["updated_at"] = "2026-12-11T12:00:00+00:00"
        self.assertTrue(batch_matches(batch, changed))
        for change in ("added", "removed", "replaced", "edited"):
            modified = deepcopy(current)
            if change == "added":
                modified["R9003"] = new_sheet("R9003")
            elif change == "removed":
                modified.pop("R9002")
            elif change == "replaced":
                modified["R9002"]["id"] = "f" * 32
            else:
                modified["R9002"]["fields"]["Diagnoses"] = "Asthma"
            self.assertFalse(batch_matches(batch, modified), change)
        self.assertFalse(batch_matches(batch, current, note_type="attestation"))
        self.assertFalse(batch_matches(batch, current, settings={"phrase_style": "dot"}))
        self.assertFalse(batch_matches(batch, current, clinical_settings={"diagnoses_destination": "Neurologic"}))
        with patch.object(note_utility, "NOTE_FORMAT_VERSION", "different-format"):
            self.assertFalse(batch_matches(batch, current))

    def test_room_names_are_safe_unique_and_source_mismatch_is_rejected(self):
        current = {room: new_sheet(room) for room in ("BED A", "BED-A")}
        state = {}
        create_note_batch(state, current, authorize=lambda: True, settings={})
        with ZipFile(BytesIO(state[BATCH_KEY]["zip_bytes"])) as archive:
            self.assertEqual(set(archive.namelist()), {
                "picu_progress_note_BED_A.docx", "picu_progress_note_BED-A.docx",
            })
        for key in ("../R9002", "R9003"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                create_note_batch({}, {key: new_sheet("R9002")}, authorize=lambda: True, settings={})

    def test_work_and_memory_limits_fail_without_partial_output(self):
        too_many = {"R" + str(9300 + index): new_sheet("R" + str(9300 + index)) for index in range(101)}
        with self.assertRaises(ValueError):
            create_note_batch({}, too_many, authorize=lambda: True, settings={})
        for limit in ("MAX_WORD_BYTES", "MAX_BATCH_BYTES"):
            state = {}
            with self.subTest(limit=limit), patch.object(note_batch, limit, 100), self.assertRaises(ValueError):
                create_note_batch(state, sources(), authorize=lambda: True, settings={})
            self.assertNotIn(BATCH_KEY, state)
            self.assertNotIn(BATCH_BUILD_KEY, state)

    def test_full_clear_revokes_single_and_batch_downloads(self):
        current = sources()
        state = {"unrelated": "retained"}
        create_note_draft(state, current["R9002"], authorize=lambda: True, settings={})
        create_note_batch(state, current, authorize=lambda: True, settings={})
        handles = [note_download(state[DRAFT_KEY]["word_bytes"], revoked=state[REVOKE_KEY],
                                 expires_at=time.monotonic() + 100),
                   note_download(state[BATCH_KEY]["zip_bytes"], revoked=state[BATCH_REVOKE_KEY],
                                 expires_at=time.monotonic() + 100)]
        clear_note_draft(state, all_values=True)
        self.assertEqual(state, {"unrelated": "retained"})
        for handle in handles:
            with self.assertRaises(ValueError):
                handle()


class SavedSettingsGuardTests(unittest.TestCase):
    class Store:
        def __init__(self, vault):
            self.vault = deepcopy(vault)
            self.loads = 0

        def load(self):
            self.loads += 1
            return deepcopy(self.vault), "synthetic-sha"

    def test_remote_settings_only_change_blocks_existing_batch_download(self):
        vault = new_vault()
        store = self.Store(vault)
        cancelled = Event()
        calls = []
        download = guard_download(lambda: calls.append(True) or b"synthetic ZIP", store,
                                  vault["reset_generation"], cancelled=cancelled,
                                  expected_settings=deepcopy(vault["settings"]))
        store.vault["settings"]["diagnoses_destination"] = "Neurologic"
        with self.assertRaises(ValueError):
            download()
        self.assertEqual(calls, [])
        self.assertTrue(cancelled.is_set())
        self.assertEqual(store.loads, 1)

    def test_settings_are_checked_after_generation_without_extra_loads(self):
        vault = new_vault()
        store = self.Store(vault)
        cancelled = Event()

        def change():
            store.vault["settings"]["diagnoses_destination"] = "Neurologic"
            return b"synthetic ZIP"

        download = guard_download(change, store, vault["reset_generation"], cancelled=cancelled,
                                  expected_settings=vault["settings"])
        with self.assertRaises(ValueError):
            download()
        self.assertTrue(cancelled.is_set())
        self.assertEqual(store.loads, 2)

    def test_settings_capture_is_immutable_and_default_guard_behavior_is_unchanged(self):
        vault = new_vault()
        store = self.Store(vault)
        supplied = deepcopy(vault["settings"])
        download = guard_download(lambda: b"synthetic ZIP", store, vault["reset_generation"],
                                  expected_settings=supplied)
        supplied["diagnoses_destination"] = "Neurologic"
        self.assertEqual(download(), b"synthetic ZIP")
        ordinary = guard_download(lambda: b"ordinary download", store, vault["reset_generation"])
        store.vault["settings"]["diagnoses_destination"] = "Neurologic"
        self.assertEqual(ordinary(), b"ordinary download")


class NoteUi:
    """Small control adapter for stdlib smoke checks, not a browser substitute."""
    def __init__(self):
        self.session_state = {}
        self.pressed = set()
        self.warnings = []
        self.errors = []
        self.downloads = []
        self.markup = []

    def subheader(self, *args, **kwargs): pass
    def caption(self, *args, **kwargs): pass
    def markdown(self, value, **kwargs): self.markup.append(value)
    def info(self, *args, **kwargs): pass
    def success(self, *args, **kwargs): pass
    def code(self, *args, **kwargs): pass
    def text(self, *args, **kwargs): pass
    def warning(self, value): self.warnings.append(value)
    def error(self, value): self.errors.append(value)
    def expander(self, *args, **kwargs): return nullcontext()
    def spinner(self, *args, **kwargs): return nullcontext()

    def selectbox(self, label, options, *, key, **kwargs):
        return self.session_state.setdefault(key, options[0])

    def radio(self, label, options, *, key, **kwargs):
        return self.session_state.setdefault(key, options[0])

    def text_input(self, label, *, key, **kwargs):
        return self.session_state.get(key, "")

    def text_area(self, label, *, key, **kwargs):
        return self.session_state.get(key, "")

    def multiselect(self, label, options, *, key, **kwargs):
        return self.session_state.setdefault(key, [])

    def button(self, label, **kwargs):
        if label in self.pressed:
            self.pressed.remove(label)
            return True
        return False

    def download_button(self, label, data, **kwargs):
        self.downloads.append((label, data, kwargs))


class BatchUiTests(unittest.TestCase):
    def render(self, ui, current):
        def single(value, draft):
            return note_download(value, revoked=ui.session_state[REVOKE_KEY],
                                 expires_at=time.monotonic() + 100)

        def batch(value, draft):
            return note_download(value, revoked=ui.session_state[BATCH_REVOKE_KEY],
                                 expires_at=time.monotonic() + 100)

        render_note_utility(ui, authorize=lambda: True, get_sources=lambda: current,
                            stored_settings=None, save_settings=lambda value: None,
                            make_download=single, make_batch_download=batch,
                            clinical_settings={})

    def test_all_notes_available_without_single_generation_and_settings_revoke_zip(self):
        ui = NoteUi()
        current = sources()
        ui.pressed.add("Generate all notes")
        self.render(ui, current)
        self.assertFalse(ui.errors)
        self.assertNotIn(DRAFT_KEY, ui.session_state)
        self.assertIn(BATCH_KEY, ui.session_state)
        download = next(item for item in ui.downloads if item[0] == "Download all notes (.zip)")
        self.assertEqual(download[2]["file_name"], "picu_progress_notes.zip")
        self.assertTrue(download[1]().startswith(b"PK"))
        event = ui.session_state[BATCH_REVOKE_KEY]
        ui.session_state[STYLE_KEY] = "dot"
        self.render(ui, current)
        self.assertNotIn(BATCH_KEY, ui.session_state)
        self.assertTrue(event.is_set())
        with self.assertRaises(ValueError):
            download[1]()

    def test_note_generation_warning_metadata_does_not_create_alerts(self):
        ui = NoteUi()
        current = sources()

        def warned(sheet, **kwargs):
            result = generate_note(sheet, **kwargs)
            result["warnings"] = ["Synthetic nonblocking review message"]
            return result

        ui.pressed.update({"Generate note", "Generate all notes"})
        with patch("note_generator.generate_note", warned):
            self.render(ui, current)
        self.assertFalse(ui.errors)
        self.assertEqual(ui.warnings, [])
        self.assertIn(DRAFT_KEY, ui.session_state)
        self.assertIn(BATCH_KEY, ui.session_state)
        self.assertTrue(any(".st-key-utility_note_editor textarea" in item and
                            "font-family: Aptos" in item and "font-size: 12pt" in item
                            for item in ui.markup))
        self.assertEqual(ui.session_state[DRAFT_KEY]["result"]["warnings"], ["Synthetic nonblocking review message"])

    def test_adding_a_handoff_revokes_prepared_all_notes_archive(self):
        ui = NoteUi()
        current = sources()
        ui.pressed.add("Generate all notes")
        self.render(ui, current)
        event = ui.session_state[BATCH_REVOKE_KEY]
        current["R9003"] = new_sheet("R9003")
        current["R9003"]["fields"]["Diagnoses"] = "Asthma"
        self.render(ui, current)
        self.assertTrue(event.is_set())
        self.assertNotIn(BATCH_KEY, ui.session_state)


if __name__ == "__main__":
    unittest.main()
