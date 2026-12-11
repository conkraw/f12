"""One education page per guarded packet, with no UI calls in download workers."""
from __future__ import annotations

from copy import deepcopy
from threading import RLock
import time
import uuid

from education_rules import matching_topic_ids
from education_store import configuration_signature


def education_download(generate_packet, store, sheets, *, settings=None,
                       cancelled=None, expires_at=None, failed=None, packet_id=None,
                       verify_release=None):
    """Choose and record a page only during the actual packet download.

    ``generate_packet(page_or_none)`` must retain the existing clinical archive
    checks before and after PDF generation. A teaching-storage failure falls
    back to that same guarded clinical packet. No patient identifiers or match
    evidence are passed to the education store. ``verify_release()`` rechecks
    the clinical snapshot after the education receipt has been committed. Its
    failure blocks the download and leaves the confirmed receipt used, since
    clinical records and education receipts cannot be committed atomically.
    """
    snapshot = deepcopy(sheets)
    options = deepcopy(settings or {})
    delivery_id = packet_id or uuid.uuid4().hex
    lock = RLock()

    def check_local():
        if cancelled is not None and cancelled.is_set():
            raise ValueError("This download was cleared. Prepare a new handoff download.")
        if expires_at is not None and time.monotonic() >= expires_at:
            raise ValueError("The session expired. Sign in and prepare a new download.")

    def status(error=False):
        if failed is not None:
            (failed.set if error else failed.clear)()

    def release(claim):
        if claim and not claim.get("replay"):
            try:
                store.release(claim)
            except Exception:
                # A bounded lease expires if an explicit release cannot be
                # confirmed. Do not erase any committed delivery receipt.
                pass

    def plain():
        check_local()
        payload = generate_packet(None)
        check_local()
        return payload

    def download():
        with lock:
            check_local()
            if store is None:
                return plain()
            claim = None
            try:
                library, _ = store.load()
                check_local()
                if not library["on_service"]:
                    status()
                    return plain()
                candidates = matching_topic_ids(
                    library["topics"], snapshot, settings=options,
                    excluded_services=library["excluded_services"],
                )
                if not candidates:
                    status()
                    return plain()
                revisions = {topic["id"]: topic["revision"] for topic in library["topics"]
                             if topic["id"] in candidates}
                claim = store.claim(
                    candidates, delivery_id, revisions,
                    expected_config_signature=configuration_signature(library),
                )
                check_local()
                if claim is None:
                    status()
                    return plain()
                page = store.load_pdf(claim["topic"]["pdf"])
                check_local()
            except Exception:
                release(claim)
                status(True)
                return plain()

            try:
                # Both shared-patient-list checks happen inside this call.
                payload = generate_packet(page)
                check_local()
            except Exception:
                release(claim)
                raise
            try:
                # The final saved receipt starts the 14-day interval. The
                # store checks service, topic revision and configuration again.
                store.commit(claim)
            except Exception:
                release(claim)
                status(True)
                return plain()
            check_local()
            if verify_release is not None:
                verify_release()
            check_local()
            status()
            return payload

    return download
