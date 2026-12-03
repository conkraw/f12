"""Deterministic background audit tests with synthetic aggregate records only."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from threading import Event, Lock
import time

import pytest

from capd_audit_runtime import CapdAuditRecorder


def record(day="2026-12-01", hour=14, documented=5):
    stamp = datetime.fromisoformat(day).replace(hour=hour, tzinfo=timezone.utc)
    return {"date": day, "printed_at": stamp.isoformat(timespec="microseconds"),
            "census": 10, "eligible": 10, "documented": documented}


def idle(recorder, timeout=2):
    deadline = time.monotonic() + timeout
    changed = Event()
    while recorder.status()["pending"]:
        if time.monotonic() >= deadline:
            pytest.fail("Audit worker did not finish within the bounded test window.")
        changed.wait(0.002)


@pytest.fixture
def make_recorder():
    created = []
    def make(save):
        result = CapdAuditRecorder(save)
        created.append(result)
        return result
    yield make
    for item in created:
        item.close()


def test_submit_returns_before_storage_finishes_and_only_copies_aggregate_data(make_recorder):
    entered, release = Event(), Event()
    received = []
    def save(value):
        entered.set()
        assert release.wait(2)
        received.append(deepcopy(value))
        return "saved"
    recorder = make_recorder(save)
    source = record()
    started = time.monotonic()
    assert recorder.submit(source) is True
    assert time.monotonic() - started < 0.5
    assert entered.wait(1)
    assert recorder.status()["pending"] == 1
    source["documented"] = 0
    source["patient_name"] = "NOT_AN_AUDIT_FIELD"
    release.set()
    idle(recorder)
    assert received == [record()]
    assert recorder.status()["last_saved_date"] == "2026-12-01"


def test_background_retry_preserves_order_counts_without_patient_source_data(make_recorder):
    attempts = []
    def save(value):
        attempts.append(deepcopy(value))
        if len(attempts) == 1:
            value["ordered"] = 0
            raise RuntimeError("SYNTHETIC_FAILURE")
        return "saved"
    recorder = make_recorder(save)
    source = dict(record(), order_evaluable=10, ordered=7)
    assert recorder.submit(source)
    idle(recorder)
    assert recorder.status()["failed"] == 1
    assert recorder.retry_failed() == 1
    idle(recorder)
    assert attempts == [source, source]
    assert recorder.status()["failed"] == 0
    assert "ordered" not in recorder.status()


def test_one_worker_serializes_multiple_save_requests(make_recorder):
    entered, release = Event(), Event()
    calls = []
    active, peak = [0], [0]
    lock = Lock()
    def save(value):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            calls.append(value["printed_at"])
        if len(calls) == 1:
            entered.set()
            assert release.wait(2)
        with lock:
            active[0] -= 1
        return "saved"
    recorder = make_recorder(save)
    assert recorder.submit(record(hour=13))
    assert entered.wait(1)
    assert recorder.submit(record(hour=14))
    assert recorder.status()["pending"] == 2
    assert len(calls) == 1
    release.set()
    idle(recorder)
    assert len(calls) == 2 and peak[0] == 1


def test_same_or_older_event_is_ignored_but_later_identical_counts_are_saved(make_recorder):
    calls = []
    def save(value):
        calls.append(deepcopy(value))
        return "saved"
    recorder = make_recorder(save)
    assert recorder.submit(record(hour=13))
    assert not recorder.submit(record(hour=13))
    assert not recorder.submit(record(hour=12))
    assert recorder.submit(record(hour=14))
    idle(recorder)
    assert not recorder.submit(record(hour=14))
    assert [row["printed_at"] for row in calls] == [record(hour=13)["printed_at"],
                                                     record(hour=14)["printed_at"]]


def test_equal_timestamp_with_different_counts_cannot_replace_an_accepted_event(make_recorder):
    calls = []
    recorder = make_recorder(lambda value: calls.append(value) or "saved")
    assert recorder.submit(record(documented=5))
    assert not recorder.submit(record(documented=6))
    idle(recorder)
    assert len(calls) == 1 and calls[0]["documented"] == 5


def test_failure_is_visible_without_exception_details_and_waits_for_explicit_retry(make_recorder):
    calls = []
    def save(value):
        calls.append(deepcopy(value))
        if len(calls) == 1:
            value["sensitive_response"] = "PRIVATE_SENTINEL"
            raise RuntimeError("PRIVATE_SENTINEL credentials and response must not be retained")
        return "unchanged"
    recorder = make_recorder(save)
    assert recorder.submit(record())
    idle(recorder)
    state = recorder.status()
    assert state["failed"] == 1 and state["last_saved_date"] == ""
    assert set(state) == {"pending", "failed", "last_saved_date", "revision"}
    assert "PRIVATE_SENTINEL" not in str(state)
    assert len(calls) == 1
    assert not recorder.submit(record())
    assert recorder.retry_failed() == 1
    idle(recorder)
    assert calls == [record(), record()]
    assert recorder.status()["failed"] == 0
    assert recorder.status()["last_saved_date"] == record()["date"]
    assert recorder.retry_failed() == 0


def test_newer_success_clears_an_older_failed_event(make_recorder):
    calls = []
    def save(value):
        calls.append(value)
        if len(calls) == 1:
            raise RuntimeError("Synthetic storage failure")
        return "saved"
    recorder = make_recorder(save)
    assert recorder.submit(record(hour=13))
    idle(recorder)
    assert recorder.status()["failed"] == 1
    assert recorder.submit(record(hour=14, documented=6))
    idle(recorder)
    assert recorder.status()["failed"] == 0
    assert recorder.retry_failed() == 0
    assert len(calls) == 2


def test_older_inflight_failure_does_not_replace_the_newer_pending_event(make_recorder):
    entered, release = Event(), Event()
    calls = []
    def save(value):
        calls.append(value)
        if len(calls) == 1:
            entered.set()
            assert release.wait(2)
            raise RuntimeError("Old event failed")
        raise RuntimeError("New event failed")
    recorder = make_recorder(save)
    assert recorder.submit(record(hour=13, documented=5))
    assert entered.wait(1)
    assert recorder.submit(record(hour=14, documented=6))
    release.set()
    idle(recorder)
    assert recorder.status()["failed"] == 1
    assert recorder.retry_failed() == 1
    idle(recorder)
    assert len(calls) == 3
    assert calls[-1] == record(hour=14, documented=6)


@pytest.mark.parametrize("outcome", [None, False, "pending", "not_confirmed"])
def test_unconfirmed_storage_outcome_remains_retryable(make_recorder, outcome):
    recorder = make_recorder(lambda value: outcome)
    assert recorder.submit(record())
    idle(recorder)
    assert recorder.status()["failed"] == 1


def test_superseded_storage_result_confirms_a_newer_durable_daily_row(make_recorder):
    recorder = make_recorder(lambda value: "superseded")
    assert recorder.submit(record())
    idle(recorder)
    assert recorder.status()["failed"] == 0
    assert recorder.status()["last_saved_date"] == record()["date"]


def test_an_older_day_completing_later_does_not_regress_latest_saved_date(make_recorder):
    recorder = make_recorder(lambda value: "saved")
    assert recorder.submit(record(day="2026-12-02"))
    assert recorder.submit(record(day="2026-12-01"))
    idle(recorder)
    assert recorder.status()["last_saved_date"] == "2026-12-02"


def test_close_returns_without_waiting_and_all_accepted_records_finish(make_recorder):
    entered, release = Event(), Event()
    calls = []
    def save(value):
        calls.append(value)
        if len(calls) == 1:
            entered.set()
            assert release.wait(2)
        return "saved"
    recorder = make_recorder(save)
    assert recorder.submit(record(hour=13))
    assert entered.wait(1)
    assert recorder.submit(record(hour=14))
    started = time.monotonic()
    recorder.close()
    assert time.monotonic() - started < 0.5
    assert recorder.closed
    assert not recorder.submit(record(hour=15))
    assert recorder.retry_failed() == 0
    release.set()
    idle(recorder)
    assert len(calls) == 2
    assert recorder.status()["pending"] == 0
    assert recorder.status()["failed"] == 0
    recorder.close()


def test_status_returns_an_independent_count_snapshot(make_recorder):
    recorder = make_recorder(lambda value: "saved")
    initial = recorder.status()
    initial["pending"] = 500
    assert recorder.status()["pending"] == 0
    assert recorder.submit(record())
    idle(recorder)
    assert recorder.status()["revision"] > initial["revision"]


def test_worker_start_failure_is_retained_for_retry_without_blocking_download(make_recorder, monkeypatch):
    recorder = make_recorder(lambda value: "saved")
    original = recorder._executor.submit
    def cannot_start(*args, **kwargs):
        raise RuntimeError("PRIVATE_THREAD_DETAIL")
    monkeypatch.setattr(recorder._executor, "submit", cannot_start)
    assert recorder.submit(record())
    assert recorder.status()["pending"] == 0
    assert recorder.status()["failed"] == 1
    assert "PRIVATE_THREAD_DETAIL" not in str(recorder.status())
    monkeypatch.setattr(recorder._executor, "submit", original)
    assert recorder.retry_failed() == 1
    idle(recorder)
    assert recorder.status()["failed"] == 0


def test_invalid_record_cannot_enter_queue_or_reach_storage(make_recorder):
    calls = []
    recorder = make_recorder(lambda value: calls.append(value) or "saved")
    invalid = dict(record(), patient_name="NOT_ALLOWED")
    with pytest.raises(ValueError):
        recorder.submit(invalid)
    assert calls == []
    assert recorder.status() == {"pending": 0, "failed": 0, "last_saved_date": "", "revision": 0}


@pytest.mark.parametrize("day,hour", [("2026-12-01", 17), ("2026-12-01", 21), ("2026-07-01", 16)])
def test_pm_record_cannot_enter_queue_or_reach_storage(make_recorder, day, hour):
    calls = []
    recorder = make_recorder(lambda value: calls.append(value) or "saved")
    source = record(day=day, hour=hour)
    before = deepcopy(source)
    with pytest.raises(ValueError):
        recorder.submit(source)
    assert calls == [] and source == before
    assert recorder.status() == {"pending": 0, "failed": 0, "last_saved_date": "", "revision": 0}


def test_rejected_pm_submission_cannot_replace_or_clear_accepted_morning_event(make_recorder):
    calls = []
    def save(value):
        calls.append(deepcopy(value))
        if len(calls) == 1:
            raise RuntimeError("Synthetic save failure")
        return "saved"
    recorder = make_recorder(save)
    morning = record(hour=14)
    assert recorder.submit(morning)
    idle(recorder)
    status = recorder.status()
    assert status["failed"] == 1
    with pytest.raises(ValueError):
        recorder.submit(record(hour=21))
    assert recorder.status() == status
    assert recorder.retry_failed() == 1
    idle(recorder)
    assert calls == [morning, morning]
    assert recorder.status()["failed"] == 0


def test_noncallable_storage_is_rejected():
    with pytest.raises(ValueError):
        CapdAuditRecorder(None)
