"""Encrypted education storage and concurrent delivery tests with fake HTTP only."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha1, sha256
from io import BytesIO
import base64
import importlib.util
import json
import sys
from types import ModuleType, SimpleNamespace
import unittest

# The execution environment may omit the app's existing requests dependency.
# This fake transport permits isolated tests and refuses real network access.
if "requests" not in sys.modules and importlib.util.find_spec("requests") is None:
    requests_stub = ModuleType("requests")
    requests_stub.RequestException = type("RequestException", (Exception,), {})
    requests_stub.Timeout = type("Timeout", (requests_stub.RequestException,), {})
    def no_network_session(*args, **kwargs):
        raise AssertionError("These unit tests never create a real HTTP session.")
    requests_stub.Session = no_network_session
    sys.modules["requests"] = requests_stub

from cryptography.fernet import Fernet
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject

from education_store import (
    ASSET_PREFIX, COOLDOWN, INDEX_PATH, LEASE_DURATION, MAX_PDF_BYTES,
    DEFAULT_CTS_SERVICES, EducationStore, choose_due, configuration_signature,
    cooldown_until, create_topic, default_education, set_service, update_topic,
    upsert_topic, utc_timestamp, validate_education, validate_topic,
)
from github_store import ConflictError, StorageError


NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def ident(number):
    return format(number, "032x")


def descriptor(number=1):
    return {"asset_id": ident(number), "git_sha": format(number, "040x"),
            "sha256": format(number, "064x"), "size": 100}


def topic(number=1):
    result = create_topic("Teaching pager " + str(number), [
        {"kind": "diagnosis", "value": "asthma", "match": "contains"}], descriptor(number), now=NOW)
    result["id"] = ident(number)
    result["revision"] = ident(100 + number)
    return result


def library(count=1):
    result = set_service(default_education(), True)
    for number in range(1, count + 1):
        result = upsert_topic(result, topic(number))
    return result


def revisions(data):
    return {item["id"]: item["revision"] for item in data["topics"]}


def one_page_pdf(*, extra_bytes=0, pages=1, encrypted=False):
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=612, height=792)
        if extra_bytes:
            stream = DecodedStreamObject()
            stream.set_data(b"%" + b"synthetic " * (extra_bytes // 10) + b"\n")
            page[NameObject("/Contents")] = writer._add_object(stream)
    writer.add_metadata({"/Author": "PRIVATE_AUTHOR_SENTINEL"})
    if encrypted:
        writer.encrypt("synthetic-password")
    output = BytesIO()
    writer.write(output)
    writer.close()
    return output.getvalue()


class Response:
    def __init__(self, status, data):
        self.status_code = status
        self.data = data
    def json(self):
        return deepcopy(self.data)


class FakeVault:
    """Keep encrypted Git contents and SHA compare-and-swap semantics in memory."""
    def __init__(self):
        self.key = Fernet.generate_key().decode("ascii")
        self.config = SimpleNamespace(branch="main")
        self.files = {}
        self.blobs = {}
        self.calls = []
        self.checked = 0
        self.before_put = None
        self.failure = None
        self.read_failure = False

    def _check_repo(self):
        self.checked += 1

    def _json(self, response):
        value = response.json()
        if not isinstance(value, dict):
            raise StorageError("Unexpected fake response.")
        return value

    def install_file(self, path, token):
        blob = sha1(b"blob " + str(len(token)).encode() + b"\0" + token).hexdigest()
        self.files[path] = (token, blob)
        self.blobs[blob] = token
        return blob

    def install_library(self, data):
        token = Fernet(self.key.encode()).encrypt(json.dumps(data, separators=(",", ":")).encode())
        return self.install_file(INDEX_PATH, token)

    def read_library(self):
        token = self.files[INDEX_PATH][0]
        return json.loads(Fernet(self.key.encode()).decrypt(token))

    def _request(self, method, endpoint, **kwargs):
        self.calls.append((method, endpoint, deepcopy(kwargs)))
        if method == "GET" and self.read_failure:
            return Response(503, {"private_response": "never display"})
        if method == "GET" and endpoint.startswith("/git/blobs/"):
            blob = endpoint.rsplit("/", 1)[1]
            if blob not in self.blobs:
                return Response(404, {})
            token = self.blobs[blob]
            return Response(200, {"sha": blob, "encoding": "base64", "size": len(token),
                                  "content": base64.b64encode(token).decode()})
        if not endpoint.startswith("/contents/"):
            raise AssertionError("Unexpected endpoint")
        path = endpoint[len("/contents/"):]
        if method == "GET":
            if path not in self.files:
                return Response(404, {})
            token, blob = self.files[path]
            return Response(200, {"type": "file", "encoding": "base64", "sha": blob,
                                  "content": base64.b64encode(token).decode()})
        if method != "PUT":
            raise AssertionError("Unexpected method")
        if self.before_put is not None:
            hook, self.before_put = self.before_put, None
            hook(self)
        body = kwargs["json"]
        old = self.files.get(path)
        if (old is not None and body.get("sha") != old[1]) or (old is None and "sha" in body):
            return Response(409, {})
        failure, self.failure = self.failure, None
        if failure == "conflict":
            return Response(409, {})
        if failure == "before":
            raise StorageError("Opaque transport failure")
        token = base64.b64decode(body["content"], validate=True)
        blob = self.install_file(path, token)
        if failure == "after":
            raise StorageError("Opaque transport failure")
        if failure == "after_unreadable":
            self.read_failure = True
            raise StorageError("Opaque transport failure")
        if failure == "missing_sha":
            return Response(200, {"content": {}})
        return Response(200 if old else 201, {"content": {"sha": blob}})


class EducationModelTests(unittest.TestCase):
    def test_default_is_off_and_uses_known_cts_exclusions(self):
        data = default_education()
        validate_education(data)
        self.assertFalse(data["on_service"])
        self.assertEqual(data["excluded_services"], list(DEFAULT_CTS_SERVICES))
        self.assertEqual(data["topics"], [])
        data["excluded_services"].append("Synthetic service")
        self.assertNotIn("Synthetic service", default_education()["excluded_services"])

    def test_create_update_preserve_identity_and_source_objects(self):
        original = topic()
        before = deepcopy(original)
        revised = update_topic(original, title="Revised pager", pdf=descriptor(3), now=NOW + timedelta(days=1))
        self.assertEqual(original, before)
        self.assertEqual(revised["id"], original["id"])
        self.assertEqual(revised["created_at"], original["created_at"])
        self.assertNotEqual(revised["revision"], original["revision"])
        self.assertEqual(update_topic(original), original)

    def test_config_signature_ignores_only_delivery_bookkeeping(self):
        data = library()
        first = configuration_signature(data)
        data["history"][ident(1)] = {"packet_id": ident(300), "revision": ident(101), "printed_at": utc_timestamp(NOW)}
        self.assertEqual(configuration_signature(data), first)
        for change in (lambda row: row.update(on_service=False),
                       lambda row: row["excluded_services"].append("Other exact service"),
                       lambda row: row["topics"][0].update(title="Changed title"),
                       lambda row: row["topics"][0]["rules"][0].update(value="other diagnosis")):
            candidate = deepcopy(data)
            change(candidate)
            self.assertNotEqual(configuration_signature(candidate), first)

    def test_duplicate_pdf_is_rejected_even_if_the_old_topic_is_disabled(self):
        data = library()
        duplicate = topic(2)
        duplicate["pdf"] = deepcopy(data["topics"][0]["pdf"])
        with self.assertRaises(ValueError):
            upsert_topic(data, duplicate)
        data["topics"][0]["enabled"] = False
        with self.assertRaises(ValueError):
            upsert_topic(data, duplicate)

    def test_revision_and_pdf_edits_preserve_cooldown_history(self):
        data = library()
        data["history"][ident(1)] = {"packet_id": ident(300), "revision": ident(101), "printed_at": utc_timestamp(NOW)}
        changed = upsert_topic(data, update_topic(data["topics"][0], pdf=descriptor(3), now=NOW + timedelta(hours=1)))
        self.assertEqual(changed["history"], data["history"])
        self.assertIsNone(choose_due(changed, [ident(1)], now=NOW + timedelta(days=1)))

    def test_exact_14_day_boundary_and_selection_order(self):
        data = library(3)
        data["history"][ident(1)] = {"packet_id": ident(301), "revision": ident(101), "printed_at": utc_timestamp(NOW)}
        data["history"][ident(2)] = {"packet_id": ident(302), "revision": ident(102), "printed_at": utc_timestamp(NOW - timedelta(days=1))}
        self.assertEqual(choose_due(data, [ident(1), ident(2), ident(3)], now=NOW)["id"], ident(3))
        self.assertEqual(cooldown_until(data, ident(1)), NOW + COOLDOWN)
        self.assertIsNone(choose_due(data, [ident(1)], now=NOW + COOLDOWN - timedelta(microseconds=1)))
        self.assertEqual(choose_due(data, [ident(1)], now=NOW + COOLDOWN)["id"], ident(1))
        self.assertEqual(choose_due(data, [ident(1), ident(2)], now=NOW + COOLDOWN)["id"], ident(2))

    def test_preparation_helpers_are_read_only(self):
        data = library()
        before = deepcopy(data)
        for _ in range(3):
            choose_due(data, [ident(1)], now=NOW)
            cooldown_until(data, ident(1))
            configuration_signature(data)
        self.assertEqual(data, before)

    def test_schema_rejects_patient_history_fields_and_invalid_rule_shapes(self):
        for key in ("room", "diagnosis", "patient_id", "census_signature", "source_text"):
            data = library()
            data["history"][ident(1)] = {"packet_id": ident(301), "revision": ident(101), "printed_at": utc_timestamp(NOW), key: "PRIVATE_SENTINEL"}
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_education(data)
        for rule in ({"kind": "ventilator_mode", "value": "PRVC", "match": "contains"},
                     {"kind": "diagnosis_group", "value": "anything", "match": "exact"},
                     {"kind": "medication", "value": "", "match": "exact"},
                     {"kind": "diagnosis", "value": "asthma", "match": "regex"}):
            bad = topic()
            bad["rules"] = [rule]
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                validate_topic(bad)
        good = topic()
        good["rules"] = [{"kind": "diagnosis_group", "value": "overdose", "match": "exact"},
                         {"kind": "ventilator_mode", "value": "PRVC", "match": "exact"}]
        validate_topic(good)

    def test_timestamps_require_timezone_and_booleans_are_not_numeric_sizes(self):
        with self.assertRaises(ValueError):
            choose_due(library(), [ident(1)], now=NOW.replace(tzinfo=None))
        bad = topic()
        bad["pdf"]["size"] = True
        with self.assertRaises(ValueError):
            validate_topic(bad)


class EducationStoreTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeVault()
        self.store = EducationStore(self.fake)
        self.initial = library(2)
        self.fake.install_library(self.initial)

    def claim(self, packet=300, ids=None, now=NOW, data=None):
        current = self.fake.read_library() if data is None else data
        return self.store.claim(ids or [ident(1)], ident(packet), revisions(current), now=now,
                                expected_config_signature=configuration_signature(current))

    def puts(self):
        return [call for call in self.fake.calls if call[0] == "PUT"]

    def test_missing_index_returns_a_new_off_library(self):
        self.fake.files.clear()
        loaded, version = self.store.load()
        self.assertEqual(loaded, default_education())
        self.assertIsNone(version)
        self.assertTrue(self.fake.checked)

    def test_encrypted_index_round_trip_and_generic_request_metadata(self):
        loaded, version = self.store.load()
        changed = set_service(loaded, False)
        new_version = self.store.save(changed, version)
        self.assertEqual(self.store.load(), (changed, new_version))
        request = self.puts()[-1]
        self.assertEqual(request[1], "/contents/" + INDEX_PATH)
        body = request[2]["json"]
        self.assertEqual(body["message"], "Update encrypted education library")
        ciphertext = base64.b64decode(body["content"])
        self.assertNotIn(b"Teaching pager", ciphertext)
        self.assertNotIn(b"asthma", ciphertext)
        self.assertEqual(json.loads(Fernet(self.fake.key.encode()).decrypt(ciphertext)), changed)

    def test_stale_editor_cannot_erase_a_new_delivery_lease(self):
        old, old_sha = self.store.load()
        claim = self.claim()
        with self.assertRaises(ConflictError):
            self.store.save(set_service(old, False), old_sha)
        self.assertIn(claim["topic"]["id"], self.fake.read_library()["leases"])

    def test_wrong_key_and_invalid_encrypted_payload_fail_without_writes(self):
        self.fake.key = Fernet.generate_key().decode()
        with self.assertRaises(StorageError):
            self.store.load()
        self.assertFalse(self.puts())
        duplicate_json = b'{"schema":1,"schema":1}'
        self.fake.install_file(INDEX_PATH, Fernet(self.fake.key.encode()).encrypt(duplicate_json))
        with self.assertRaises(StorageError):
            self.store.load()
        self.assertFalse(self.puts())

    def test_claim_does_not_start_cooldown_and_release_restores_eligibility(self):
        claim = self.claim()
        stored = self.fake.read_library()
        self.assertEqual(stored["history"], {})
        self.assertIsNone(choose_due(stored, [ident(1)], now=NOW))
        self.assertEqual(self.store.release(claim), "released")
        self.assertEqual(self.store.release(claim), "unchanged")
        self.assertEqual(choose_due(self.fake.read_library(), [ident(1)], now=NOW)["id"], ident(1))

    def test_one_pager_is_claimed_from_multiple_candidates(self):
        claim = self.claim(ids=[ident(1), ident(2)])
        self.assertEqual(claim["topic"]["id"], ident(1))
        self.assertEqual(len(self.fake.read_library()["leases"]), 1)

    def test_other_session_cannot_claim_same_reserved_pager(self):
        first = self.claim()
        second = self.claim(packet=301)
        self.assertIsNone(second)
        another = self.claim(packet=301, ids=[ident(1), ident(2)])
        self.assertEqual(another["topic"]["id"], ident(2))
        self.assertEqual(self.fake.read_library()["history"], {})
        self.assertEqual(self.store.commit(first, now=NOW + timedelta(seconds=1)), "saved")

    def test_repeated_claim_and_download_are_idempotent(self):
        claim = self.claim()
        self.assertEqual(self.claim(), claim)
        self.assertEqual(self.store.commit(claim, now=NOW + timedelta(seconds=2)), "saved")
        first = self.fake.read_library()["history"]
        replay = self.claim(now=NOW + timedelta(minutes=1))
        self.assertTrue(replay["replay"])
        self.assertEqual(self.store.commit(replay, now=NOW + timedelta(minutes=2)), "unchanged")
        self.assertEqual(self.store.commit(claim, now=NOW + timedelta(minutes=3)), "unchanged")
        self.assertEqual(self.fake.read_library()["history"], first)
        self.assertIsNone(self.claim(packet=301, now=NOW + timedelta(days=1)))

    def test_expired_lease_does_not_consume_cooldown_or_allow_late_commit(self):
        old = self.claim()
        with self.assertRaises(ConflictError):
            self.store.commit(old, now=NOW + LEASE_DURATION)
        fresh = self.claim(packet=301, now=NOW + LEASE_DURATION)
        self.assertIsNotNone(fresh)
        self.assertEqual(self.store.release(old), "unchanged")
        self.assertEqual(self.fake.read_library()["leases"][ident(1)]["packet_id"], ident(301))

    def test_new_config_after_matching_blocks_claim(self):
        before = deepcopy(self.initial)
        after = deepcopy(before)
        after["excluded_services"].append("Synthetic excluded service")
        self.fake.install_library(after)
        with self.assertRaises(ConflictError):
            self.claim(data=before)
        self.assertFalse(self.fake.read_library()["leases"])

    def test_service_off_disable_and_trigger_edits_block_commit(self):
        for change in (lambda row: row.update(on_service=False),
                       lambda row: row["topics"][0].update(enabled=False),
                       lambda row: row["excluded_services"].append("Another service"),
                       lambda row: row["topics"][0]["rules"][0].update(value="other diagnosis")):
            with self.subTest(change=change):
                self.fake.install_library(self.initial)
                claim = self.claim()
                changed = self.fake.read_library()
                change(changed)
                self.fake.install_library(changed)
                with self.assertRaises(ConflictError):
                    self.store.commit(claim, now=NOW + timedelta(seconds=1))
                self.assertEqual(self.fake.read_library()["history"], {})
                self.assertEqual(self.store.release(claim), "released")

    def test_old_packet_cannot_print_a_new_revision_or_second_topic(self):
        claim = self.claim(ids=[ident(1), ident(2)])
        self.store.commit(claim, now=NOW + timedelta(seconds=1))
        changed = self.fake.read_library()
        changed = upsert_topic(changed, update_topic(changed["topics"][0], title="Revised", now=NOW + timedelta(minutes=1)))
        self.fake.install_library(changed)
        self.assertIsNone(self.claim(ids=[ident(1), ident(2)], now=NOW + timedelta(minutes=2)))
        self.assertEqual(len(self.fake.read_library()["history"]), 1)

    def test_explicit_sha_conflict_retries_against_fresh_history(self):
        claim = self.claim()
        def concurrent_delivery(fake):
            changed = fake.read_library()
            changed["history"][ident(2)] = {"packet_id": ident(900), "revision": ident(102), "printed_at": utc_timestamp(NOW)}
            fake.install_library(changed)
        self.fake.before_put = concurrent_delivery
        self.assertEqual(self.store.commit(claim, now=NOW + timedelta(seconds=1)), "saved")
        stored = self.fake.read_library()
        self.assertEqual(set(stored["history"]), {ident(1), ident(2)})
        self.assertEqual(stored["history"][ident(2)]["packet_id"], ident(900))

    def test_ambiguous_claim_write_recovers_only_the_exact_saved_lease(self):
        self.fake.failure = "after"
        claim = self.claim()
        self.assertIsNotNone(claim)
        self.assertEqual(len(self.puts()), 1)
        self.assertEqual(self.fake.read_library()["history"], {})

    def test_ambiguous_unwritten_claim_does_not_try_another_pager(self):
        self.fake.failure = "before"
        with self.assertRaises(StorageError):
            self.claim(ids=[ident(1), ident(2)])
        self.assertEqual(len(self.puts()), 1)
        self.assertEqual(self.fake.read_library()["leases"], {})

    def test_ambiguous_commit_is_verified_by_receipt_without_repeating_write(self):
        for failure in ("after", "missing_sha"):
            with self.subTest(failure=failure):
                self.fake.install_library(self.initial)
                claim = self.claim()
                before = len(self.puts())
                self.fake.failure = failure
                self.assertEqual(self.store.commit(claim, now=NOW + timedelta(seconds=1)), "unchanged")
                self.assertEqual(len(self.puts()), before + 1)
                self.assertEqual(self.fake.read_library()["history"][ident(1)]["packet_id"], ident(300))

    def test_unconfirmed_commit_is_not_blindly_repeated(self):
        claim = self.claim()
        before = len(self.puts())
        self.fake.failure = "before"
        with self.assertRaises(StorageError):
            self.store.commit(claim, now=NOW + timedelta(seconds=1))
        self.assertEqual(len(self.puts()), before + 1)
        self.assertEqual(self.fake.read_library()["history"], {})

    def test_receipt_cannot_be_assumed_if_postwrite_verification_is_unavailable(self):
        claim = self.claim()
        before = len(self.puts())
        self.fake.failure = "after_unreadable"
        with self.assertRaises(StorageError):
            self.store.commit(claim, now=NOW + timedelta(seconds=1))
        self.assertEqual(len(self.puts()), before + 1)


class EducationAssetTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeVault()
        self.store = EducationStore(self.fake)

    def test_asset_is_encrypted_at_opaque_path_and_read_by_blob_sha(self):
        asset = self.store.upload_pdf(one_page_pdf())
        path = ASSET_PREFIX + "/" + asset["asset_id"] + ".enc"
        encrypted = self.fake.files[path][0]
        self.assertFalse(encrypted.startswith(b"%PDF-"))
        restored = self.store.load_pdf(asset)
        self.assertEqual(sha256(restored).hexdigest(), asset["sha256"])
        self.assertEqual(len(PdfReader(BytesIO(restored)).pages), 1)
        self.assertNotIn(b"PRIVATE_AUTHOR_SENTINEL", restored)
        self.assertTrue(any(endpoint == "/git/blobs/" + asset["git_sha"] for _, endpoint, _ in self.fake.calls))
        self.assertEqual(self.fake.calls[1][2]["json"]["message"], "Add encrypted education asset")

    def test_encrypted_asset_larger_than_one_mb_uses_blob_reader(self):
        asset = self.store.upload_pdf(one_page_pdf(extra_bytes=1_200_000))
        self.assertGreater(asset["size"], 1_000_000)
        self.assertEqual(len(self.store.load_pdf(asset)), asset["size"])

    def test_duplicate_content_reuses_asset_but_cannot_create_second_topic(self):
        source = one_page_pdf()
        asset = self.store.upload_pdf(source)
        first = create_topic("First", [{"kind": "diagnosis", "value": "asthma", "match": "exact"}], asset, now=NOW)
        self.fake.install_library(upsert_topic(default_education(), first))
        count = sum(method == "PUT" for method, _, _ in self.fake.calls)
        again = self.store.upload_pdf(source)
        self.assertEqual(again, asset)
        self.assertEqual(sum(method == "PUT" for method, _, _ in self.fake.calls), count)
        second = create_topic("Second", first["rules"], again, now=NOW)
        with self.assertRaises(ValueError):
            upsert_topic(self.fake.read_library(), second)

    def test_non_single_page_encrypted_invalid_and_oversize_inputs_are_not_uploaded(self):
        for source in (b"not a PDF", one_page_pdf(pages=2), one_page_pdf(encrypted=True), b"x" * (MAX_PDF_BYTES + 1)):
            with self.subTest(size=len(source)), self.assertRaises(ValueError):
                self.store.upload_pdf(source)
        self.assertFalse(any(method == "PUT" for method, _, _ in self.fake.calls))

    def test_digest_size_key_or_blob_mismatch_fails_closed(self):
        asset = self.store.upload_pdf(one_page_pdf())
        for key, value in (("sha256", "f" * 64), ("size", asset["size"] + 1), ("git_sha", "f" * 40)):
            changed = dict(asset)
            changed[key] = value
            with self.subTest(key=key), self.assertRaises(StorageError):
                self.store.load_pdf(changed)
        self.fake.key = Fernet.generate_key().decode()
        with self.assertRaises(StorageError):
            self.store.load_pdf(asset)


if __name__ == "__main__":
    unittest.main()
