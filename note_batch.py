"""Atomic, session-private Word note archives using the existing note engine."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from threading import Event
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

from batching import room_order
from models import normalize_room, validate_sheet
from note_settings import normalize_note_settings


BATCH_KEY = "utility_note_batch"
BATCH_REVOKE_KEY = "utility_note_batch_revocation"
BATCH_BUILD_KEY = "utility_note_batch_build_revocation"
MAX_BATCH_NOTES = 100
MAX_WORD_BYTES = 4_000_000
MAX_BATCH_BYTES = 32_000_000
ZIP_MIME = "application/zip"


def clear_note_batch(state) -> None:
    """Revoke saved downloads and any in-flight build before discarding bytes."""
    for key in (BATCH_REVOKE_KEY, BATCH_BUILD_KEY):
        event = state.pop(key, None)
        if event is not None:
            event.set()
    state.pop(BATCH_KEY, None)


def _clinical_signature(settings: dict | None) -> str:
    if settings is not None and not isinstance(settings, dict):
        raise ValueError("The note settings are invalid.")
    try:
        raw = json.dumps(settings or {}, sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError):
        raise ValueError("The note settings are invalid.") from None
    return sha256(raw).hexdigest()


def _source_manifest(sources: dict) -> dict:
    from note_utility import source_signature
    if not isinstance(sources, dict) or not 1 <= len(sources) <= MAX_BATCH_NOTES:
        raise ValueError("Choose between 1 and 100 current handoffs to generate notes.")
    if any(not isinstance(room, str) for room in sources):
        raise ValueError("The note handoff list is invalid.")
    rooms = sorted(sources, key=lambda room: (room_order(room), room))
    identifiers = {}
    signatures = {}
    for room in rooms:
        sheet = sources[room]
        validate_sheet(sheet)
        if normalize_room(room) != room or sheet["room"] != room:
            raise ValueError("A note handoff does not match its room.")
        identifiers[room] = sheet["id"]
        signatures[room] = source_signature(sheet)
    return {"rooms": rooms, "sheet_ids": identifiers, "source_signatures": signatures}


def batch_matches(batch: dict | None, sources: dict, *, note_type: str | None = None,
                  settings: dict | None = None, clinical_settings: dict | None = None) -> bool:
    """Require the whole current room set, source identities, and requested options."""
    if not isinstance(batch, dict) or batch.get("note_type") not in ("progress", "attestation"):
        return False
    try:
        manifest = _source_manifest(sources)
        if any(batch.get(key) != value for key, value in manifest.items()):
            return False
        if note_type is not None and batch["note_type"] != note_type:
            return False
        if settings is not None and batch.get("options") != normalize_note_settings(settings):
            return False
        if clinical_settings is not None and batch.get("clinical_signature") != _clinical_signature(clinical_settings):
            return False
        return bool(isinstance(batch.get("zip_bytes"), bytes)
                    and batch["zip_bytes"].startswith(b"PK"))
    except (ValueError, TypeError, KeyError):
        return False


def _word_bytes(value) -> bytes:
    if not isinstance(value, bytes) or not value or len(value) > MAX_WORD_BYTES:
        raise ValueError("A Word document could not be prepared within the note size limit.")
    try:
        with ZipFile(BytesIO(value)) as package:
            members = package.infolist()
            names = {member.filename for member in members}
            if (len(members) > 500 or sum(member.file_size for member in members) > MAX_WORD_BYTES
                    or not {"[Content_Types].xml", "word/document.xml"} <= names
                    or package.testzip() is not None):
                raise ValueError
    except (BadZipFile, ValueError, OSError):
        raise ValueError("A Word document could not be prepared. Generate all notes again.") from None
    return value


def create_note_batch(state, sources: dict, *, authorize, settings: dict,
                      clinical_settings: dict | None = None, note_type: str = "progress",
                      get_sources=None, generator=None, word_renderer=None) -> bool:
    """Publish one complete ZIP only after all documents and guards succeed.

    A generation error preserves an earlier valid archive. Access loss, source
    changes, and explicit clearing revoke it. The single-note review draft is
    separate and no clinical source, document, or archive is written to disk.
    """
    if not authorize():
        clear_note_batch(state)
        return False
    from note_utility import MAX_NOTE_LENGTH, NOTE_TYPES
    if note_type not in NOTE_TYPES:
        raise ValueError("Choose a progress note or attending attestation.")
    options = normalize_note_settings(settings)
    clinical = deepcopy(clinical_settings or {})
    clinical_signature = _clinical_signature(clinical_settings)
    snapshot = deepcopy(sources)
    manifest = _source_manifest(snapshot)

    def sources_unchanged() -> bool:
        try:
            current = get_sources() if get_sources is not None else sources
            return _source_manifest(current) == manifest
        except Exception:
            clear_note_batch(state)
            raise ValueError("The current handoffs could not be verified. Generate all notes again.") from None

    if not sources_unchanged():
        clear_note_batch(state)
        raise ValueError("The handoffs changed. Generate all notes again.")
    if generator is None:
        from note_generator import generate_note
        generator = generate_note
    if word_renderer is None:
        from note_word import render_note_docx
        word_renderer = render_note_docx

    previous_build = state.get(BATCH_BUILD_KEY)
    if previous_build is not None:
        previous_build.set()
    building = Event()
    state[BATCH_BUILD_KEY] = building

    def allowed() -> bool:
        if building.is_set() or state.get(BATCH_BUILD_KEY) is not building:
            return False
        if not authorize():
            clear_note_batch(state)
            return False
        return not building.is_set() and state.get(BATCH_BUILD_KEY) is building

    output = BytesIO()
    total_word_bytes = 0
    filenames = []
    prefix = "attending_attestation_" if note_type == "attestation" else "picu_progress_note_"
    try:
        from lab_windows import display_clock
        with display_clock(), ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
            for room in manifest["rooms"]:
                if not allowed():
                    return False
                result = generator(deepcopy(snapshot[room]),
                                   phrase_style=options["phrase_style"],
                                   phrase_overrides=deepcopy(options["phrase_overrides"]),
                                   selected_ids=None, settings=deepcopy(clinical), note_type=note_type)
                text = result.get("text") if isinstance(result, dict) else None
                if not isinstance(text, str) or len(text) > MAX_NOTE_LENGTH:
                    raise ValueError("A generated note is too long or invalid. No note archive was prepared.")
                if not allowed():
                    return False
                document = _word_bytes(word_renderer(result, note_type=note_type))
                if not allowed():
                    return False
                total_word_bytes += len(document)
                if total_word_bytes > MAX_BATCH_BYTES:
                    raise ValueError("The note archive is too large. Generate individual notes instead.")
                # Normalized room labels contain only letters, digits, spaces,
                # and hyphens. Spaces map uniquely to otherwise disallowed underscores.
                filename = prefix + room.replace(" ", "_") + ".docx"
                if filename in filenames:
                    raise ValueError("The note archive contains a repeated room filename.")
                info = ZipInfo(filename, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                info.external_attr = 0o600 << 16
                archive.writestr(info, document)
                filenames.append(filename)
                if output.tell() > MAX_BATCH_BYTES:
                    raise ValueError("The note archive is too large. Generate individual notes instead.")
        if not allowed():
            return False
        if not sources_unchanged():
            clear_note_batch(state)
            raise ValueError("The handoffs changed. Generate all notes again.")
        if not allowed():
            return False
        data = output.getvalue()
        if len(data) > MAX_BATCH_BYTES:
            raise ValueError("The note archive is too large. Generate individual notes instead.")
        batch = {**manifest, "options": deepcopy(options), "note_type": note_type,
                 "clinical_signature": clinical_signature, "filenames": filenames,
                 "zip_bytes": data}
        old = state.pop(BATCH_REVOKE_KEY, None)
        if old is not None:
            old.set()
        state[BATCH_KEY] = batch
        state[BATCH_REVOKE_KEY] = Event()
        return True
    finally:
        if state.get(BATCH_BUILD_KEY) is building:
            state.pop(BATCH_BUILD_KEY, None)
        output.close()
