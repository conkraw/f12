"""Encrypted monthly audit persistence using simulated HTTP responses only."""
import base64
from copy import deepcopy
import json

from cryptography.fernet import Fernet
import pytest
import requests

from capd_audit_store import (CapdAuditStore, PREFIX, MAX_PLAINTEXT_BYTES,
                              MAX_TOKEN_BYTES, MAX_SAVE_ATTEMPTS)
from github_store import ConflictError, StorageError
from test_github import Response, checks, store_with


def record(day="2026-12-01", hour=14, *, census=10, eligible=8, documented=4):
    return {"date": day, "printed_at": day + f"T{hour:02d}:00:00.000000+00:00",
            "census": census, "eligible": eligible, "documented": documented}


def monthly(records=None, month="2026-12"):
    return {"schema": 1, "month": month,
            "records": [record()] if records is None else records}


def encrypted_response(vault, payload=None, sha="current-sha", *, plaintext=None):
    source = json.dumps(monthly() if payload is None else payload).encode() if plaintext is None else plaintext
    token = Fernet(vault.key.encode()).encrypt(source)
    return Response(200, {"type": "file", "encoding": "base64", "sha": sha,
                          "content": base64.b64encode(token).decode()})


def saved_payload(vault, call):
    token = base64.b64decode(call[2]["json"]["content"])
    return json.loads(Fernet(vault.key.encode()).decrypt(token))


def puts(http):
    return [call for call in http.calls if call[0] == "PUT"]


def test_new_record_is_encrypted_in_separate_month_and_roundtrips():
    vault, http = store_with(checks() + [Response(404), Response(201, {"content": {"sha": "saved-sha"}})])
    incoming = record()
    before = deepcopy(incoming)
    audit = CapdAuditStore(vault)
    assert audit.upsert(incoming) == "saved"
    put = puts(http)[0]
    assert put[1].endswith("/contents/" + PREFIX + "/2026-12.enc")
    assert "handoff-v1.enc" not in put[1]
    assert "sha" not in put[2]["json"]
    assert put[2]["json"]["message"] == "Update encrypted CAPD audit"
    assert put[2]["json"]["branch"] == "main"
    assert put[2]["allow_redirects"] is False
    assert saved_payload(vault, put) == monthly([incoming])
    transmitted = json.dumps(http.calls)
    assert "printed_at" not in transmitted and "documented" not in transmitted
    assert len(base64.b64decode(put[2]["json"]["content"])) < 1024
    http.responses.extend(checks() + [Response(200, {"type": "file", "encoding": "base64",
                                                   "sha": "saved-sha", "content": put[2]["json"]["content"]})])
    assert audit.load_month("2026-12") == [incoming]
    assert incoming == before


def test_order_counts_roundtrip_with_legacy_rows_in_the_same_encrypted_month():
    vault, http = store_with([])
    legacy = record("2026-12-01", hour=21)
    incoming = dict(record("2026-12-02"), order_evaluable=8, ordered=5)
    http.responses = checks() + [encrypted_response(vault, monthly([legacy]), "legacy-sha"),
                                 Response(200, {"content": {"sha": "updated-sha"}})]
    audit = CapdAuditStore(vault)
    assert audit.upsert(incoming) == "saved"
    put = puts(http)[0]
    assert saved_payload(vault, put) == monthly([legacy, incoming])
    assert "ordered" not in json.dumps(http.calls)
    http.responses.extend(checks() + [Response(200, {"type": "file", "encoding": "base64",
        "sha": "updated-sha", "content": put[2]["json"]["content"]})])
    assert audit.load_month("2026-12") == [incoming, legacy]


def test_morning_print_can_replace_legacy_pm_day_with_documentation_and_order_counts():
    vault, http = store_with([])
    legacy = record(hour=21)
    http.responses = checks() + [encrypted_response(vault, monthly([legacy])),
                                 Response(200, {"content": {"sha": "new-sha"}})]
    incoming = dict(record(hour=15, documented=6), order_evaluable=8, ordered=7)
    assert incoming["printed_at"] < legacy["printed_at"]
    assert CapdAuditStore(vault).upsert(incoming) == "saved"
    assert saved_payload(vault, puts(http)[0]) == monthly([incoming])


def test_loading_retains_mixed_legacy_pm_and_morning_history_without_writes():
    vault, http = store_with([])
    legacy_pm = record("2026-12-01", hour=21)
    current_pm = dict(record("2026-12-02", hour=20), order_evaluable=8, ordered=6)
    morning = dict(record("2026-12-03"), order_evaluable=8, ordered=7)
    payload = monthly([legacy_pm, current_pm, morning])
    http.responses = checks() + [encrypted_response(vault, payload)]
    assert CapdAuditStore(vault).load_month("2026-12") == [morning, current_pm, legacy_pm]
    assert not puts(http)


@pytest.mark.parametrize("with_orders", [False, True])
def test_am_migration_replaces_only_same_date_pm_row_even_with_identical_counts(with_orders):
    vault, http = store_with([])
    legacy = record(hour=21)
    incoming = record()
    if with_orders:
        legacy.update(order_evaluable=8, ordered=4)
        incoming.update(order_evaluable=8, ordered=4)
    other = record("2026-12-02", hour=22)
    before = deepcopy(legacy), deepcopy(incoming), deepcopy(other)
    http.responses = checks() + [encrypted_response(vault, monthly([legacy, other]), "old-sha"),
                                 Response(200, {"content": {"sha": "new-sha"}})]
    assert CapdAuditStore(vault).upsert(incoming) == "saved"
    assert saved_payload(vault, puts(http)[0]) == monthly([incoming, other])
    assert (legacy, incoming, other) == before


@pytest.mark.parametrize("day,hour", [("2026-12-01", 17), ("2026-12-01", 21), ("2026-07-01", 16)])
def test_new_pm_submission_is_rejected_before_reading_or_overwriting_am_history(day, hour):
    vault, http = store_with([])
    existing = record(day)
    http.responses = checks() + [encrypted_response(vault, monthly([existing], month=day[:7]))]
    incoming = record(day, hour=hour)
    before = deepcopy(incoming)
    with pytest.raises(ValueError):
        CapdAuditStore(vault).upsert(incoming)
    assert not http.calls
    assert incoming == before


@pytest.mark.parametrize("conflict", [409, 422])
def test_am_migration_conflict_respects_a_newer_concurrent_morning_print(conflict):
    vault, http = store_with([])
    legacy = record(hour=21)
    newer_am = record(hour=15)
    http.responses = checks() + [encrypted_response(vault, monthly([legacy]), "pm-sha"),
        Response(conflict), encrypted_response(vault, monthly([newer_am]), "am-sha")]
    assert CapdAuditStore(vault).upsert(record(hour=14)) == "superseded"
    assert len(puts(http)) == 1
    assert puts(http)[0][2]["json"]["sha"] == "pm-sha"


def test_am_migration_conflict_replaces_a_concurrent_legacy_pm_row():
    vault, http = store_with([])
    other = record("2026-12-02", hour=21)
    http.responses = checks() + [encrypted_response(vault, monthly([record(hour=20)]), "pm-first"),
        Response(409), encrypted_response(vault, monthly([record(hour=22), other]), "pm-second"),
        Response(200, {"content": {"sha": "saved-am"}})]
    incoming = record()
    assert CapdAuditStore(vault).upsert(incoming) == "saved"
    assert len(puts(http)) == 2
    assert puts(http)[1][2]["json"]["sha"] == "pm-second"
    assert saved_payload(vault, puts(http)[1]) == monthly([incoming, other])


@pytest.mark.parametrize("change", [
    {"order_evaluable": 8}, {"ordered": 4},
    {"order_evaluable": 9, "ordered": 4},
    {"order_evaluable": 4, "ordered": 5},
    {"order_evaluable": 8, "ordered": True},
])
def test_invalid_saved_order_counts_are_not_overwritten(change):
    vault, http = store_with([])
    http.responses = checks() + [encrypted_response(vault, monthly([dict(record(), **change)]))]
    with pytest.raises(StorageError, match="could not be decrypted or validated"):
        CapdAuditStore(vault).upsert(dict(record(hour=15), order_evaluable=8, ordered=4))
    assert not puts(http)


def test_missing_directory_and_month_are_empty_without_writes():
    vault, http = store_with(checks() + [Response(404)] + checks() + [Response(404)])
    audit = CapdAuditStore(vault)
    assert audit.list_months() == []
    assert audit.load_month("2026-12") == []
    assert not puts(http)


def test_month_listing_and_loaded_dates_are_newest_first():
    vault, http = store_with([])
    entries = [{"type": "file", "name": name} for name in
               ("2026-11.enc", ".gitkeep", "2025-12.enc", "2026-12.enc")]
    http.responses = checks() + [Response(200, entries)] + checks() + [
        encrypted_response(vault, monthly([record("2026-12-01"), record("2026-12-03")]))]
    audit = CapdAuditStore(vault)
    assert audit.list_months() == ["2026-12", "2026-11", "2025-12"]
    assert [item["date"] for item in audit.load_month("2026-12")] == ["2026-12-03", "2026-12-01"]
    assert all(call[2]["params"] == {"ref": "main"}
               for call in http.calls if "/contents/" in call[1])


@pytest.mark.parametrize("incoming, status", [(record(), "unchanged"), (record(hour=13), "superseded")])
def test_exact_or_older_print_does_not_write(incoming, status):
    vault, http = store_with([])
    http.responses = checks() + [encrypted_response(vault)]
    assert CapdAuditStore(vault).upsert(incoming) == status
    assert not puts(http)


@pytest.mark.parametrize("documented", [4, 6])
def test_later_print_replaces_one_day_even_if_counts_are_unchanged(documented):
    vault, http = store_with([])
    other = record("2026-12-02")
    http.responses = checks() + [encrypted_response(vault, monthly([record(), other]), "old-sha"),
                                 Response(200, {"content": {"sha": "new-sha"}})]
    incoming = record(hour=15, documented=documented)
    assert CapdAuditStore(vault).upsert(incoming) == "saved"
    put = puts(http)[0]
    assert put[2]["json"]["sha"] == "old-sha"
    assert saved_payload(vault, put) == monthly([incoming, other])


def test_same_time_with_different_counts_is_not_silently_replaced():
    vault, http = store_with([])
    http.responses = checks() + [encrypted_response(vault)]
    with pytest.raises(ConflictError, match="same print time"):
        CapdAuditStore(vault).upsert(record(documented=5))
    assert not puts(http)


@pytest.mark.parametrize("conflict", [409, 422])
def test_conflict_retry_reloads_and_merges_other_days(conflict):
    vault, http = store_with([])
    initial = record("2026-12-01")
    concurrent = record("2026-12-02")
    incoming = record("2026-12-03")
    http.responses = checks() + [encrypted_response(vault, monthly([initial]), "first-sha"),
        Response(conflict), encrypted_response(vault, monthly([initial, concurrent]), "second-sha"),
        Response(200, {"content": {"sha": "saved-sha"}})]
    assert CapdAuditStore(vault).upsert(incoming) == "saved"
    first, second = puts(http)
    assert first[2]["json"]["sha"] == "first-sha"
    assert second[2]["json"]["sha"] == "second-sha"
    assert saved_payload(vault, second) == monthly([initial, concurrent, incoming])


@pytest.mark.parametrize("raced, status", [(record(), "unchanged"), (record(hour=15), "superseded")])
def test_create_race_checks_saved_print_before_retrying(raced, status):
    vault, http = store_with([])
    http.responses = checks() + [Response(404), Response(409), encrypted_response(vault, monthly([raced]))]
    assert CapdAuditStore(vault).upsert(record()) == status
    assert len(puts(http)) == 1
    assert "sha" not in puts(http)[0][2]["json"]


def test_conflict_retries_are_bounded():
    vault, http = store_with(checks() + [item for _ in range(MAX_SAVE_ATTEMPTS)
                                       for item in (Response(404), Response(409))])
    with pytest.raises(ConflictError, match="changed during saving"):
        CapdAuditStore(vault).upsert(record())
    assert len(puts(http)) == MAX_SAVE_ATTEMPTS
    assert not http.responses


@pytest.mark.parametrize("ack", [None, {}, {"content": None}, {"content": {}},
                                 {"content": {"sha": ""}}, {"content": {"sha": 10}},
                                 ValueError("PRIVATE_RESPONSE_SENTINEL")])
def test_uncertain_success_acknowledgment_is_not_retried(ack):
    vault, http = store_with(checks() + [Response(404), Response(201, ack)])
    with pytest.raises(StorageError, match="saving was not confirmed") as error:
        CapdAuditStore(vault).upsert(record())
    assert "PRIVATE_RESPONSE_SENTINEL" not in str(error.value)
    assert len(puts(http)) == 1


@pytest.mark.parametrize("failure", [Response(500), requests.Timeout("PRIVATE_NETWORK_SENTINEL")])
def test_failed_or_uncertain_put_stops_without_blind_retry(failure):
    vault, http = store_with(checks() + [Response(404), failure])
    with pytest.raises(StorageError) as error:
        CapdAuditStore(vault).upsert(record())
    assert "PRIVATE_NETWORK_SENTINEL" not in str(error.value)
    assert len(puts(http)) == 1


def test_explicit_retry_after_uncertain_ack_recovers_without_duplicate_write():
    vault, http = store_with(checks() + [Response(404), Response(201, {})])
    audit = CapdAuditStore(vault)
    with pytest.raises(StorageError):
        audit.upsert(record())
    content = puts(http)[0][2]["json"]["content"]
    http.responses.extend(checks() + [Response(200, {"type": "file", "encoding": "base64",
                                                   "sha": "saved-sha", "content": content})])
    assert audit.upsert(record()) == "unchanged"
    assert len(puts(http)) == 1


@pytest.mark.parametrize("payload", [
    {"schema": True, "month": "2026-12", "records": []},
    {"schema": 2, "month": "2026-12", "records": []},
    {"schema": 1, "month": "2026-11", "records": []},
    {"schema": 1, "month": "2026-12", "records": {}},
    {"schema": 1, "month": "2026-12", "records": [], "notes": "PRIVATE_PAYLOAD_SENTINEL"},
    monthly([record(), record()]),
    monthly([record()] * 32),
    monthly([record("2026-11-30")]),
    monthly([dict(record(), patient="PRIVATE_PAYLOAD_SENTINEL")]),
    monthly([dict(record(), documented=True)]),
    monthly([dict(record(), documented=9)]),
])
def test_malformed_existing_month_is_never_overwritten(payload):
    vault, http = store_with([])
    http.responses = checks() + [encrypted_response(vault, payload)]
    with pytest.raises(StorageError, match="could not be decrypted or validated") as error:
        CapdAuditStore(vault).upsert(record(hour=15))
    assert "PRIVATE_PAYLOAD_SENTINEL" not in str(error.value)
    assert not puts(http)


@pytest.mark.parametrize("plaintext", [b'{"schema":1,"schema":1,"month":"2026-12","records":[]}',
                                       b"PRIVATE_INVALID_JSON", b" " * (MAX_PLAINTEXT_BYTES + 1)])
def test_duplicate_json_fields_invalid_json_and_oversized_plaintext_fail_closed(plaintext):
    vault, http = store_with([])
    http.responses = checks() + [encrypted_response(vault, plaintext=plaintext)]
    with pytest.raises(StorageError, match="could not be decrypted or validated"):
        CapdAuditStore(vault).upsert(record())
    assert not puts(http)


@pytest.mark.parametrize("content", ["not valid base64!", "A" * (MAX_TOKEN_BYTES * 2 + 1), None])
def test_invalid_encoded_content_is_not_overwritten(content):
    vault, http = store_with(checks() + [Response(200, {"type": "file", "encoding": "base64",
                                                       "sha": "old", "content": content})])
    with pytest.raises(StorageError):
        CapdAuditStore(vault).upsert(record())
    assert not puts(http)


def test_wrong_encryption_key_does_not_overwrite_existing_month():
    vault, http = store_with([])
    encrypted = encrypted_response(vault)
    vault.key = Fernet.generate_key().decode()
    http.responses = checks() + [encrypted]
    with pytest.raises(StorageError, match="could not be decrypted or validated"):
        CapdAuditStore(vault).upsert(record())
    assert not puts(http)


@pytest.mark.parametrize("method", ["list", "load", "save"])
def test_private_repository_required_for_every_operation(method):
    vault, http = store_with([Response(200, {"private": False})])
    audit = CapdAuditStore(vault)
    call = {"list": audit.list_months, "load": lambda: audit.load_month("2026-12"),
            "save": lambda: audit.upsert(record())}[method]
    with pytest.raises(StorageError, match="not private"):
        call()
    assert len(http.calls) == 1
    assert not puts(http)


@pytest.mark.parametrize("month", ["../2026-12", "2026-1", "2026-13", "0000-12", "", None])
def test_invalid_month_never_enters_a_storage_url(month):
    vault, http = store_with([])
    with pytest.raises(ValueError):
        CapdAuditStore(vault).load_month(month)
    assert not http.calls


@pytest.mark.parametrize("incoming", [dict(record(), patient="PRIVATE_INPUT_SENTINEL"),
                                      dict(record(), census=True), dict(record(), printed_at="invalid"),
                                      record(hour=17)])
def test_invalid_incoming_record_is_rejected_before_network(incoming):
    vault, http = store_with([])
    with pytest.raises(ValueError) as error:
        CapdAuditStore(vault).upsert(incoming)
    assert "PRIVATE_INPUT_SENTINEL" not in str(error.value)
    assert not http.calls


@pytest.mark.parametrize("listing", [None, {}, [None],
    [{"type": "file", "name": "2026-13.enc"}],
    [{"type": "file", "name": "2026-12.enc"}] * 2,
    [{"type": "file", "name": "unrelated"}] * 1000])
def test_invalid_or_incomplete_month_listing_is_not_reported_as_complete(listing):
    vault, http = store_with(checks() + [Response(200, listing)])
    with pytest.raises(StorageError, match="listing is invalid or incomplete"):
        CapdAuditStore(vault).list_months()


@pytest.mark.parametrize("operation", ["list", "load", "save"])
def test_storage_read_failure_does_not_look_like_an_empty_audit(operation):
    vault, http = store_with(checks() + [Response(503)])
    audit = CapdAuditStore(vault)
    call = {"list": audit.list_months, "load": lambda: audit.load_month("2026-12"),
            "save": lambda: audit.upsert(record())}[operation]
    with pytest.raises(StorageError):
        call()
    assert not puts(http)
