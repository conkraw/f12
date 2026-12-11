"""Guarded education downloads with real matching/PDFs and fake transactions."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
from io import BytesIO
import importlib.util
from importlib.machinery import ModuleSpec
import json
import sys
from threading import Event
from types import ModuleType, SimpleNamespace
import unittest


if "requests" not in sys.modules and importlib.util.find_spec("requests") is None:
    requests_stub = ModuleType("requests")
    requests_stub.__spec__ = ModuleSpec("requests", loader=None)
    requests_stub.RequestException = type("RequestException", (Exception,), {})
    requests_stub.Timeout = type("Timeout", (requests_stub.RequestException,), {})
    def no_network_session(*args, **kwargs):
        raise AssertionError("Education coordinator tests never create an HTTP session.")
    requests_stub.Session = no_network_session
    sys.modules["requests"] = requests_stub

from pypdf import PdfReader
from reportlab.pdfgen import canvas

from census_guard import guard_download, saved_room_version
from education_print import education_handoffs_pdf
from education_runtime import education_download
from education_store import (configuration_signature, create_topic, default_education,
                             set_service, upsert_topic)
from github_store import ConflictError, StorageError
from lab_windows import EASTERN
from models import new_sheet, new_vault
from pdf_cache import SessionPdfCache


NOW = datetime(2026, 12, 11, 9, tzinfo=EASTERN)
EDUCATION = "SYNTHETIC COORDINATOR EDUCATION"
PRIVATE = "SYNTHETIC_PATIENT_ONLY_SENTINEL"
PACKET_ID = "f" * 32


def one_page(title):
    output = BytesIO()
    document = canvas.Canvas(output, pagesize=(612, 792))
    document.drawString(30, 740, title)
    document.showPage()
    document.save()
    return output.getvalue()


def library_and_pages():
    library = set_service(default_education(), True)
    documents = {}
    for index, kind, value, match_type in ((1, "diagnosis", "asthma", "contains"),
                                          (2, "ventilator_mode", "PRVC", "exact")):
        data = one_page(EDUCATION + " " + str(index))
        descriptor = {"asset_id": format(index, "032x"), "git_sha": format(index, "040x"),
                      "sha256": sha256(data).hexdigest(), "size": len(data)}
        topic = create_topic("Synthetic education " + str(index),
                             [{"kind": kind, "value": value, "match": match_type}],
                             descriptor, now=NOW)
        library = upsert_topic(library, topic)
        documents[descriptor["asset_id"]] = data
    return library, documents


def handoffs():
    sheet = new_sheet("R9001")
    sheet["fields"]["Diagnoses"] = "Asthma " + PRIVATE
    sheet["ventilation"] = {"mode": "PRVC", "values": {}}
    sheet["hospital_service"] = "PICU"
    return [sheet]


def document_text(data):
    return "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)


class TransactionStore:
    """Record the coordinator contract, without duplicating durable-store tests."""
    def __init__(self, events, library, documents):
        self.events = events
        self.library = deepcopy(library)
        self.documents = documents
        self.calls = []
        self.fail_at = ""
        self.cooldown = False
        self.config_race = ""
        self.cancel_at = ""
        self.cancelled = None
        self.active_claim = None
        self.committed = []

    def record(self, name, *args, **kwargs):
        self.events.append(name)
        self.calls.append((name, deepcopy(args), deepcopy(kwargs)))
        if self.cancel_at == name:
            self.cancelled.set()
        if self.fail_at == name:
            raise StorageError("Synthetic education storage failure.")

    def load(self):
        self.record("load")
        return deepcopy(self.library), "synthetic-library-version"

    def claim(self, candidate_ids, packet_id, expected_revisions, *, expected_config_signature):
        self.record("claim", candidate_ids, packet_id, expected_revisions,
                    expected_config_signature=expected_config_signature)
        if self.config_race == "claim":
            self.library["excluded_services"].append("PICU")
        if configuration_signature(self.library) != expected_config_signature:
            raise ConflictError("Synthetic service configuration changed.")
        if self.cooldown:
            return None
        selected = next(topic for topic in self.library["topics"] if topic["id"] in candidate_ids)
        assert expected_revisions[selected["id"]] == selected["revision"]
        self.active_claim = {"topic": deepcopy(selected), "packet_id": packet_id,
                             "lease_id": "e" * 32, "revision": selected["revision"],
                             "config_signature": expected_config_signature, "replay": False}
        return deepcopy(self.active_claim)

    def load_pdf(self, descriptor):
        self.record("load_pdf", descriptor)
        return self.documents[descriptor["asset_id"]]

    def commit(self, claim):
        self.record("commit", claim)
        if not self.events or "guard_after:education" not in self.events:
            raise AssertionError("Education was committed before the final clinical guard.")
        if self.config_race == "commit":
            self.library["on_service"] = False
        if configuration_signature(self.library) != claim["config_signature"]:
            raise ConflictError("Synthetic service configuration changed.")
        self.committed.append(deepcopy(claim))
        self.active_claim = None
        return "synthetic-committed-version"

    def release(self, claim):
        self.record("release", claim)
        self.active_claim = None
        return "synthetic-released-version"


class EducationRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.sheets = handoffs()
        self.library, self.documents = library_and_pages()
        self.store = TransactionStore(self.events, self.library, self.documents)
        self.cache = SessionPdfCache()
        self.cancelled = Event()
        self.failed = Event()
        self.store.cancelled = self.cancelled
        self.guard_error = False
        self.cancel_after_generation = False
        self.education_render_error = False

    def guarded_packet(self, page):
        kind = "education" if page is not None else "clinical"
        self.events.append("guard_before:" + kind)
        if page is not None and self.education_render_error:
            raise ValueError("Synthetic PDF rendering failure.")
        result = education_handoffs_pdf(self.sheets, page, pdf_cache=self.cache, printed_at=NOW)
        if self.guard_error:
            self.events.append("guard_denied:" + kind)
            raise ValueError("Synthetic saved handoff changed.")
        self.events.append("guard_after:" + kind)
        if page is not None and self.cancel_after_generation:
            self.cancelled.set()
        return result

    def download(self, **kwargs):
        return education_download(self.guarded_packet, self.store, self.sheets,
                                  cancelled=self.cancelled, failed=self.failed,
                                  packet_id=PACKET_ID, **kwargs)

    def assert_clinical_only(self, payload):
        text = document_text(payload)
        self.assertIn("PICU Face Page", text)
        self.assertIn(PRIVATE, "".join(text.split()))
        self.assertNotIn(EDUCATION, text)
        self.assertEqual(len(PdfReader(BytesIO(payload)).pages), 2)

    def test_success_runs_in_worker_and_commits_after_final_clinical_guard(self):
        before = deepcopy(self.sheets)
        download = self.download()
        self.assertEqual(self.events, [])
        with ThreadPoolExecutor(max_workers=1) as executor:
            payload = executor.submit(download).result(timeout=10)
        result = PdfReader(BytesIO(payload))
        self.assertEqual(len(result.pages), 3)
        self.assertIn("PICU Face Page", result.pages[0].extract_text())
        self.assertIn(EDUCATION + " 1", result.pages[1].extract_text())
        self.assertIn(PRIVATE, "".join(result.pages[2].extract_text().split()))
        self.assertEqual(self.events, ["load", "claim", "load_pdf", "guard_before:education",
                                       "guard_after:education", "commit"])
        self.assertEqual(len(self.store.committed), 1)
        self.assertIsNone(self.store.active_claim)
        self.assertFalse(self.failed.is_set())
        self.assertEqual(self.sheets, before)
        transmitted = json.dumps(self.store.calls)
        for private in (PRIVATE, self.sheets[0]["room"], self.sheets[0]["id"]):
            self.assertNotIn(private, transmitted)
        claim_call = next(call for call in self.store.calls if call[0] == "claim")
        self.assertEqual(claim_call[1][1], PACKET_ID)
        self.assertEqual(set(claim_call[1][0]), {topic["id"] for topic in self.library["topics"]})
        self.assertEqual(set(claim_call[1][2]), set(claim_call[1][0]))

    def test_off_no_matches_and_cooldown_return_only_clinical_packet(self):
        for reason in ("off", "no_matches", "cooldown"):
            with self.subTest(reason=reason):
                self.setUp()
                self.failed.set()
                if reason == "off":
                    self.store.library["on_service"] = False
                elif reason == "no_matches":
                    self.sheets[0]["fields"]["Diagnoses"] = PRIVATE
                    self.sheets[0]["ventilation"] = None
                else:
                    self.store.cooldown = True
                self.assert_clinical_only(self.download()())
                self.assertNotIn("load_pdf", self.events)
                self.assertNotIn("commit", self.events)
                self.assertNotIn("release", self.events)
                self.assertEqual("claim" in self.events, reason == "cooldown")
                self.assertFalse(self.failed.is_set())

    def test_no_education_store_keeps_clinical_download(self):
        download = education_download(self.guarded_packet, None, self.sheets,
                                      cancelled=self.cancelled, failed=self.failed)
        self.assert_clinical_only(download())
        self.assertEqual(self.events, ["guard_before:clinical", "guard_after:clinical"])

    def test_storage_failures_omit_untracked_education_and_keep_patient_packet(self):
        for stage in ("load", "claim", "load_pdf", "commit"):
            with self.subTest(stage=stage):
                self.setUp()
                self.store.fail_at = stage
                payload = self.download()()
                self.assert_clinical_only(payload)
                self.assertTrue(self.failed.is_set())
                self.assertEqual(self.store.committed, [])
                self.assertIsNone(self.store.active_claim)
                self.assertEqual("release" in self.events, stage in {"load_pdf", "commit"})
                if stage == "commit":
                    self.assertLess(self.events.index("guard_after:education"), self.events.index("commit"))
                    self.assertLess(self.events.index("release"), self.events.index("guard_before:clinical"))
                    self.assertEqual(self.cache.stats["builds"], 1)

    def test_failed_release_does_not_return_an_untracked_education_page(self):
        original_commit = self.store.commit
        def unavailable_commit(claim):
            self.store.fail_at = "release"
            raise StorageError("Synthetic commit was not confirmed.")
        self.store.commit = unavailable_commit
        self.assert_clinical_only(self.download()())
        self.assertIn("release", self.events)
        self.assertEqual(self.store.committed, [])
        self.assertTrue(self.failed.is_set())
        self.assertIsNotNone(self.store.active_claim)
        self.store.commit = original_commit

    def test_generation_or_final_guard_error_releases_lease_without_commit(self):
        for stage in ("generation", "final_guard"):
            with self.subTest(stage=stage):
                self.setUp()
                self.education_render_error = stage == "generation"
                self.guard_error = stage == "final_guard"
                with self.assertRaises(ValueError):
                    self.download()()
                self.assertIn("release", self.events)
                self.assertNotIn("commit", self.events)
                self.assertNotIn("guard_before:clinical", self.events)
                self.assertIsNone(self.store.active_claim)

    def test_cancellation_before_commit_releases_lease_and_returns_no_packet(self):
        for stage in ("before", "claim", "load_pdf", "generation"):
            with self.subTest(stage=stage):
                self.setUp()
                if stage == "before":
                    self.cancelled.set()
                elif stage == "generation":
                    self.cancel_after_generation = True
                else:
                    self.store.cancel_at = stage
                with self.assertRaises(ValueError):
                    self.download()()
                self.assertNotIn("commit", self.events)
                self.assertEqual("release" in self.events, stage != "before")
                self.assertIsNone(self.store.active_claim)
                self.assertNotIn("guard_before:clinical", self.events)
        self.setUp()
        with self.assertRaises(ValueError):
            self.download(expires_at=0)()
        self.assertEqual(self.events, [])

    def test_service_configuration_races_omit_education_at_claim_or_commit(self):
        for stage in ("claim", "commit"):
            with self.subTest(stage=stage):
                self.setUp()
                self.store.config_race = stage
                self.assert_clinical_only(self.download()())
                self.assertEqual(self.store.committed, [])
                self.assertIsNone(self.store.active_claim)
                self.assertTrue(self.failed.is_set())
                self.assertEqual("load_pdf" in self.events, stage == "commit")
                self.assertEqual("release" in self.events, stage == "commit")

    def test_release_guard_blocks_patient_save_during_confirmed_education_commit(self):
        for changed in (False, True):
            with self.subTest(patient_saved_during_commit=changed):
                self.setUp()
                before = deepcopy(self.sheets)
                room = self.sheets[0]["room"]
                archive = new_vault()
                archive["reset_generation"] = "synthetic-generation"
                archive["rooms"][room] = deepcopy(self.sheets[0])
                reads = []

                def load_clinical():
                    reads.append("read")
                    return deepcopy(archive), "synthetic-clinical-version"

                clinical_store = SimpleNamespace(load=load_clinical)
                options = {
                    "cancelled": self.cancelled,
                    "expected_rooms": {room: self.sheets[0]["id"]},
                    "expected_versions": {room: saved_room_version(self.sheets[0])},
                    "expected_census": {room},
                    "expected_settings": deepcopy(archive["settings"]),
                }

                def checked_packet(page):
                    return guard_download(lambda: self.guarded_packet(page), clinical_store,
                                          archive["reset_generation"], **options)()

                release_guard = guard_download(lambda: None, clinical_store,
                                               archive["reset_generation"], **options)

                def verify_release():
                    self.events.append("verify_release")
                    release_guard()

                original_commit = self.store.commit

                def commit(claim):
                    result = original_commit(claim)
                    if changed:
                        archive["rooms"][room]["fields"]["Diagnoses"] = "Changed synthetic diagnosis"
                    return result

                self.store.commit = commit
                download = education_download(checked_packet, self.store, self.sheets,
                                              cancelled=self.cancelled,
                                              verify_release=verify_release)
                if changed:
                    with self.assertRaisesRegex(ValueError, "patient list changed"):
                        download()
                else:
                    payload = download()
                    self.assertEqual(len(PdfReader(BytesIO(payload)).pages), 3)
                    self.assertIn(EDUCATION, document_text(payload))
                self.assertLess(self.events.index("commit"), self.events.index("verify_release"))
                self.assertEqual(len(reads), 3 if changed else 4)
                self.assertEqual(len(self.store.committed), 1)
                self.assertIsNone(self.store.active_claim)
                self.assertNotIn("release", self.events)
                self.assertNotIn("guard_before:clinical", self.events)
                self.assertEqual(self.sheets, before)


if __name__ == "__main__":
    unittest.main()
