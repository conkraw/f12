"""Background persistence for aggregate CAPD audit snapshots only.

The print worker submits a validated, copied count record and returns without
waiting for storage. One worker serializes this session's writes. Failures
remain available for an explicit retry and never retain exception text.
No Streamlit state, patient sheets, PDF bytes, or UI calls belong here.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from threading import RLock

from capd_audit import validate_morning_audit_record


class CapdAuditRecorder:
    """Queue compact audit records without delaying a handoff download.

    A date has one latest accepted event and at most one failed event. A newer
    event supersedes an older failure. Repeated submissions of the same event
    do not write again, while a later print with the same counts still advances
    the timestamp used by the durable store's concurrency checks.
    """

    def __init__(self, save_record):
        if not callable(save_record):
            raise ValueError("Supply an audit storage function.")
        self._save_record = save_record
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capd-audit")
        self._lock = RLock()
        self._latest: dict[str, dict] = {}
        self._failed: dict[str, dict] = {}
        self._pending = 0
        self._revision = 0
        self._last_saved_at: datetime | None = None
        self._last_saved_date = ""
        self._closed = False

    @staticmethod
    def _instant(record: dict) -> datetime:
        return datetime.fromisoformat(record["printed_at"])

    @property
    def closed(self) -> bool:
        with self._lock:
            return self._closed

    def _enqueue(self, record: dict) -> None:
        """Caller holds the lock and has already validated/copied the record."""
        self._pending += 1
        self._revision += 1
        try:
            self._executor.submit(self._persist, record)
        except Exception:
            # Thread startup/resource failure must be visible and retryable,
            # but must not make an otherwise completed PDF download fail.
            self._pending -= 1
            self._failed[record["date"]] = deepcopy(record)
            self._revision += 1

    def submit(self, record: dict) -> bool:
        """Accept a newer morning event without waiting for storage I/O.

        False means the event is already represented by a same/newer accepted
        event, or this recorder is closed. True means it was accepted for a
        save attempt. A worker-start failure is retained for explicit retry.
        """
        snapshot = deepcopy(record)
        validate_morning_audit_record(snapshot)
        instant = self._instant(snapshot)
        day = snapshot["date"]
        with self._lock:
            if self._closed:
                return False
            latest = self._latest.get(day)
            if latest is not None and instant <= self._instant(latest):
                return False
            self._latest[day] = deepcopy(snapshot)
            self._failed.pop(day, None)
            self._enqueue(snapshot)
        return True

    def _persist(self, record: dict) -> None:
        confirmed = False
        try:
            # A storage implementation cannot mutate the retained retry copy.
            outcome = self._save_record(deepcopy(record))
            confirmed = outcome in ("saved", "unchanged", "superseded")
        except Exception:
            # Do not store exception bodies, URLs, response data, or credentials.
            pass
        finally:
            with self._lock:
                day, instant = record["date"], self._instant(record)
                latest = self._latest.get(day)
                if confirmed:
                    failed = self._failed.get(day)
                    if failed is not None and self._instant(failed) <= instant:
                        self._failed.pop(day, None)
                    # "superseded" confirms a newer durable row for this day.
                    # Do not let a later retry of an older day regress the label.
                    if self._last_saved_at is None or instant > self._last_saved_at:
                        self._last_saved_at = instant
                        self._last_saved_date = day
                elif latest is not None and instant == self._instant(latest):
                    self._failed[day] = deepcopy(record)
                self._pending -= 1
                self._revision += 1

    def status(self) -> dict:
        """Return counts and a date only, never records or exception details."""
        with self._lock:
            return {"pending": self._pending, "failed": len(self._failed),
                    "last_saved_date": self._last_saved_date,
                    "revision": self._revision}

    def retry_failed(self) -> int:
        """Queue each currently failed daily event once after an explicit retry."""
        with self._lock:
            if self._closed:
                return 0
            retry = sorted(self._failed.values(), key=self._instant)
            self._failed.clear()
            for record in retry:
                self._enqueue(deepcopy(record))
            return len(retry)

    def close(self) -> None:
        """Stop accepting events without cancelling already accepted writes."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._revision += 1
        self._executor.shutdown(wait=False, cancel_futures=False)
