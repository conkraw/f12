"""Encrypted reusable education PDFs and anonymous delivery bookkeeping.

The existing private GitHub connection and vault encryption key are reused.
Titles, trigger settings, PDFs, service state, and delivery history are encrypted.
Only fixed paths, random asset names, and generic commit messages are public to
the repository API. History and leases never contain patient or census data.

Preparation is read-only. Actual download workers claim a short lease, compose
and verify the clinical packet, then commit immediately before returning bytes.
The receipt describes that guarded server release, not a physical print or a
browser acknowledgement. Replaying one packet never restarts its cooldown.

GitHub's Contents endpoint omits ordinary base64 content above 1 MB. Immutable
PDF assets are therefore read by their Git blob SHA, whose endpoint supports
base64 content for larger files: https://docs.github.com/en/rest/git/blobs
"""
from __future__ import annotations

import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re
import uuid

from cryptography.fernet import Fernet, InvalidToken

from github_store import GitHubVault, StorageError, ConflictError


INDEX_PATH = "encrypted-data/education/library.enc"
ASSET_PREFIX = "encrypted-data/education/assets"
MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_ASSET_TOKEN_BYTES = (MAX_PDF_BYTES * 4 // 3) + 1024
MAX_INDEX_BYTES = 384_000
MAX_INDEX_TOKEN_BYTES = 520_000
MAX_TOPICS = 100
MAX_RULES = 30
MAX_SAVE_ATTEMPTS = 3
COOLDOWN = timedelta(days=14)
LEASE_DURATION = timedelta(minutes=10)
DEFAULT_CTS_SERVICES = (
    "Ped Cardiothoracic Surgery", "Peds Cardiothoracic Surgery",
    "Pediatric Cardiothoracic Surgery",
)
_TOPIC_KEYS = {"id", "title", "enabled", "rules", "match_mode", "revision", "pdf", "created_at", "updated_at"}
_UUID = re.compile(r"[0-9a-f]{32}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_GIT_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_INVALID = "The education library could not be decrypted or validated. Nothing was overwritten."
_UNCONFIRMED = "Education saving was not confirmed. Reload the library before retrying."
_CHANGED = "Education settings changed. Reload the library before preparing another packet."


def _text(value, limit: int) -> bool:
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= limit
            and not re.search(r"[\x00-\x1f\x7f]", value))


def _ident(value) -> bool:
    return isinstance(value, str) and _UUID.fullmatch(value) is not None


def _digest(value) -> bool:
    return isinstance(value, str) and _DIGEST.fullmatch(value) is not None


def _git_sha(value) -> bool:
    return isinstance(value, str) and _GIT_SHA.fullmatch(value) is not None


def _utc(now: datetime | None = None) -> datetime:
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Use an explicit timezone for education timestamps.")
    return now.astimezone(timezone.utc)


def _time(value: str) -> datetime:
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("An education timestamp is invalid.")
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("An education timestamp is invalid.") from None
    return parsed.astimezone(timezone.utc)


def utc_timestamp(now: datetime | None = None) -> str:
    return _utc(now).isoformat()


def _json(data) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate education fields are not permitted.")
        result[key] = value
    return result


def default_education() -> dict:
    return {"schema": 1, "on_service": False, "excluded_services": list(DEFAULT_CTS_SERVICES),
            "topics": [], "history": {}, "leases": {}}


def validate_pdf_descriptor(data: dict) -> None:
    if (not isinstance(data, dict) or set(data) != {"asset_id", "git_sha", "sha256", "size"}
            or not _ident(data["asset_id"]) or not _git_sha(data["git_sha"])
            or not _digest(data["sha256"]) or type(data["size"]) is not int
            or not 1 <= data["size"] <= MAX_PDF_BYTES):
        raise ValueError("The education PDF reference is invalid.")


def validate_topic_fields(title: str, rules: list[dict], *, enabled: bool = True,
                          match_mode: str = "any") -> None:
    """Validate editable settings before uploading an immutable PDF asset."""
    if (not _text(title, 160) or type(enabled) is not bool
            or match_mode not in ("any", "all")):
        raise ValueError("An education pager has an invalid structure.")
    if (not isinstance(rules, list) or len(rules) > MAX_RULES
            or (enabled and not rules)):
        raise ValueError("Add at least one trigger for an enabled education pager.")
    seen = set()
    for rule in rules:
        if (not isinstance(rule, dict) or set(rule) != {"kind", "value", "match"}
                or rule["kind"] not in ("diagnosis", "medication", "ventilator_mode", "diagnosis_group", "monitoring")
                or not _text(rule["value"], 200) or rule["match"] not in ("exact", "contains")):
            raise ValueError("An education trigger is invalid.")
        if rule["kind"] == "diagnosis_group" and (rule["value"] != "overdose" or rule["match"] != "exact"):
            raise ValueError("Choose the supported overdose diagnosis group.")
        if rule["kind"] == "ventilator_mode" and rule["match"] != "exact":
            raise ValueError("Ventilator-mode triggers use exact mode matching.")
        if rule["kind"] == "monitoring" and (rule["value"] != "icp_cpp" or rule["match"] != "exact"):
            raise ValueError("Choose ICP / CPP monitoring.")
        identity = (rule["kind"], rule["value"].strip().casefold(), rule["match"])
        if identity in seen:
            raise ValueError("An education trigger is duplicated.")
        seen.add(identity)


def validate_topic(topic: dict) -> None:
    if (not isinstance(topic, dict) or set(topic) != _TOPIC_KEYS
            or not _ident(topic["id"]) or not _ident(topic["revision"])):
        raise ValueError("An education pager has an invalid structure.")
    validate_topic_fields(topic["title"], topic["rules"], enabled=topic["enabled"],
                          match_mode=topic["match_mode"])
    validate_pdf_descriptor(topic["pdf"])
    if _time(topic["updated_at"]) < _time(topic["created_at"]):
        raise ValueError("An education pager's update time is invalid.")


def validate_education(library: dict) -> None:
    if (not isinstance(library, dict)
            or set(library) != {"schema", "on_service", "excluded_services", "topics", "history", "leases"}
            or type(library["schema"]) is not int or library["schema"] != 1
            or type(library["on_service"]) is not bool):
        raise ValueError("The education library has an invalid structure.")
    services = library["excluded_services"]
    if (not isinstance(services, list) or len(services) > 30
            or any(not _text(value, 160) for value in services)
            or len({value.strip().casefold() for value in services}) != len(services)):
        raise ValueError("The excluded education services are invalid.")
    topics = library["topics"]
    if not isinstance(topics, list) or len(topics) > MAX_TOPICS:
        raise ValueError("The education library has too many pagers.")
    identifiers, content = set(), set()
    for topic in topics:
        validate_topic(topic)
        if topic["id"] in identifiers:
            raise ValueError("An education pager identifier is duplicated.")
        if topic["pdf"]["sha256"] in content:
            raise ValueError("This PDF is already in Education. Edit its existing pager instead of adding a duplicate.")
        identifiers.add(topic["id"])
        content.add(topic["pdf"]["sha256"])
    history, leases = library["history"], library["leases"]
    if (not isinstance(history, dict) or not isinstance(leases, dict)
            or set(history) - identifiers or set(leases) - identifiers):
        raise ValueError("The education delivery records are invalid.")
    packets, lease_ids = set(), set()
    for record in history.values():
        if (not isinstance(record, dict) or set(record) != {"packet_id", "printed_at", "revision"}
                or not _ident(record["packet_id"]) or not _ident(record["revision"])
                or record["packet_id"] in packets):
            raise ValueError("An education delivery receipt is invalid.")
        _time(record["printed_at"])
        packets.add(record["packet_id"])
    for record in leases.values():
        if (not isinstance(record, dict)
                or set(record) != {"packet_id", "lease_id", "revision", "claimed_at", "expires_at", "config_signature"}
                or not _ident(record["packet_id"]) or not _ident(record["lease_id"])
                or not _ident(record["revision"]) or not _digest(record["config_signature"])
                or record["packet_id"] in packets or record["lease_id"] in lease_ids):
            raise ValueError("An education download lease is invalid.")
        duration = _time(record["expires_at"]) - _time(record["claimed_at"])
        if not timedelta(0) < duration <= LEASE_DURATION:
            raise ValueError("An education download lease has an invalid duration.")
        packets.add(record["packet_id"])
        lease_ids.add(record["lease_id"])


def create_topic(title: str, rules: list[dict], pdf: dict, *, match_mode: str = "any",
                 enabled: bool = True, now: datetime | None = None) -> dict:
    stamp = utc_timestamp(now)
    topic = {"id": uuid.uuid4().hex, "title": title.strip(), "enabled": enabled,
             "rules": deepcopy(rules), "match_mode": match_mode, "revision": uuid.uuid4().hex,
             "pdf": deepcopy(pdf), "created_at": stamp, "updated_at": stamp}
    validate_topic(topic)
    return topic


def update_topic(topic: dict, *, title=None, rules=None, pdf=None, match_mode=None,
                 enabled=None, now: datetime | None = None) -> dict:
    validate_topic(topic)
    result = deepcopy(topic)
    changes = {"title": title, "rules": rules, "pdf": pdf, "match_mode": match_mode, "enabled": enabled}
    for key, value in changes.items():
        if value is not None:
            result[key] = value.strip() if key == "title" and isinstance(value, str) else deepcopy(value)
    if result != topic:
        result["revision"] = uuid.uuid4().hex
        result["updated_at"] = utc_timestamp(now)
    validate_topic(result)
    return result


def upsert_topic(library: dict, topic: dict) -> dict:
    validate_education(library)
    validate_topic(topic)
    result = deepcopy(library)
    for index, existing in enumerate(result["topics"]):
        if existing["id"] == topic["id"]:
            if existing["created_at"] != topic["created_at"]:
                raise ValueError("Keep the original education pager identity and creation time.")
            result["topics"][index] = deepcopy(topic)
            break
    else:
        result["topics"].append(deepcopy(topic))
    validate_education(result)
    return result


def set_service(library: dict, enabled: bool) -> dict:
    validate_education(library)
    if type(enabled) is not bool:
        raise ValueError("Choose whether you are on service.")
    result = deepcopy(library)
    result["on_service"] = enabled
    return result


def configuration_signature(library: dict) -> str:
    validate_education(library)
    config = {key: library[key] for key in ("schema", "on_service", "excluded_services", "topics")}
    return sha256(_json(config)).hexdigest()


def cooldown_until(library: dict, topic_id: str) -> datetime | None:
    validate_education(library)
    record = library["history"].get(topic_id)
    return _time(record["printed_at"]) + COOLDOWN if record else None


def _candidate_ids(candidate_ids) -> list[str]:
    if (not isinstance(candidate_ids, (list, tuple)) or len(candidate_ids) > MAX_TOPICS
            or any(not _ident(value) for value in candidate_ids)):
        raise ValueError("The eligible education pager list is invalid.")
    return list(dict.fromkeys(candidate_ids))


def choose_due(library: dict, candidate_ids: list[str], *, now: datetime | None = None) -> dict | None:
    """Choose one never-printed or least-recently-printed eligible pager, without writing."""
    validate_education(library)
    candidates = set(_candidate_ids(candidate_ids))
    instant = _utc(now)
    if not library["on_service"]:
        return None
    eligible = []
    for index, topic in enumerate(library["topics"]):
        if topic["id"] not in candidates or not topic["enabled"]:
            continue
        history = library["history"].get(topic["id"])
        if history and instant < _time(history["printed_at"]) + COOLDOWN:
            continue
        lease = library["leases"].get(topic["id"])
        if lease and instant < _time(lease["expires_at"]):
            continue
        age = _time(history["printed_at"]) if history else datetime.min.replace(tzinfo=timezone.utc)
        eligible.append((age, index, topic))
    return deepcopy(min(eligible, key=lambda row: (row[0], row[1]))[2]) if eligible else None


def _claim(topic: dict, packet_id: str, signature: str, *, lease=None, replay=False) -> dict:
    return {"topic": deepcopy(topic), "packet_id": packet_id, "lease_id": lease["lease_id"] if lease else "",
            "revision": topic["revision"], "config_signature": signature, "replay": replay}


def _validate_claim(claim: dict) -> None:
    if (not isinstance(claim, dict)
            or set(claim) != {"topic", "packet_id", "lease_id", "revision", "config_signature", "replay"}
            or not _ident(claim["packet_id"]) or not _ident(claim["revision"])
            or not _digest(claim["config_signature"]) or type(claim["replay"]) is not bool
            or (claim["lease_id"] != "" if claim["replay"] else not _ident(claim["lease_id"]))):
        raise ValueError("The education download claim is invalid.")
    validate_topic(claim["topic"])
    if claim["revision"] != claim["topic"]["revision"]:
        raise ValueError("The education download revision is invalid.")


def _receipt_matches(library: dict, claim: dict) -> bool:
    receipt = library["history"].get(claim["topic"]["id"])
    return bool(receipt and receipt["packet_id"] == claim["packet_id"] and receipt["revision"] == claim["revision"])


def _lease_matches(lease, claim: dict) -> bool:
    return bool(lease and all(lease[key] == claim[key] for key in ("packet_id", "lease_id", "revision", "config_signature")))


def _check_claim_config(library: dict, claim: dict) -> None:
    topic = next((row for row in library["topics"] if row["id"] == claim["topic"]["id"]), None)
    if (not library["on_service"] or topic is None or not topic["enabled"] or topic != claim["topic"]
            or configuration_signature(library) != claim["config_signature"]):
        raise ConflictError(_CHANGED)


class EducationStore:
    """Small encrypted index plus immutable encrypted PDF assets."""

    def __init__(self, vault: GitHubVault):
        self.vault = vault

    def _cipher(self) -> Fernet:
        try:
            if not isinstance(self.vault.key, str):
                raise ValueError
            return Fernet(self.vault.key.encode("ascii"))
        except (ValueError, TypeError, UnicodeError):
            raise StorageError("The education encryption key is invalid. Nothing was saved.") from None

    def _read(self) -> tuple[dict, str | None]:
        response = self.vault._request("GET", "/contents/" + INDEX_PATH, params={"ref": self.vault.config.branch})
        if response.status_code == 404:
            return default_education(), None
        if response.status_code != 200:
            raise StorageError("The education library could not be loaded. Nothing was overwritten.")
        try:
            data = self.vault._json(response)
            if data.get("type") != "file" or data.get("encoding") != "base64" or not _git_sha(data.get("sha")):
                raise ValueError
            encoded = data["content"]
            if not isinstance(encoded, str) or len(encoded) > MAX_INDEX_TOKEN_BYTES * 2:
                raise ValueError
            token = base64.b64decode("".join(encoded.split()), validate=True)
            if len(token) > MAX_INDEX_TOKEN_BYTES:
                raise ValueError
            plaintext = self._cipher().decrypt(token)
            if len(plaintext) > MAX_INDEX_BYTES:
                raise ValueError
            library = json.loads(plaintext, object_pairs_hook=_unique_object)
            validate_education(library)
        except (StorageError, ValueError, TypeError, KeyError, UnicodeError, InvalidToken, RecursionError):
            raise StorageError(_INVALID) from None
        return library, data["sha"]

    def load(self) -> tuple[dict, str | None]:
        self.vault._check_repo()
        return self._read()

    def _write(self, library: dict, expected_sha: str | None) -> str:
        validate_education(library)
        if expected_sha is not None and not _git_sha(expected_sha):
            raise ValueError("The education library version is invalid.")
        plaintext = _json(library)
        if len(plaintext) > MAX_INDEX_BYTES:
            raise StorageError("The education library is too large. Nothing was saved.")
        token = self._cipher().encrypt(plaintext)
        if len(token) > MAX_INDEX_TOKEN_BYTES:
            raise StorageError("The education library is too large. Nothing was saved.")
        body = {"message": "Update encrypted education library", "branch": self.vault.config.branch,
                "content": base64.b64encode(token).decode("ascii")}
        if expected_sha is not None:
            body["sha"] = expected_sha
        response = self.vault._request("PUT", "/contents/" + INDEX_PATH, json=body)
        if response.status_code in (409, 422):
            raise ConflictError("The education library changed or a repository rule blocked this save. Reload and compare before retrying.")
        if response.status_code not in (200, 201):
            raise StorageError(_UNCONFIRMED)
        data = self.vault._json(response)
        saved = data.get("content")
        if not isinstance(saved, dict) or not _git_sha(saved.get("sha")):
            raise StorageError(_UNCONFIRMED)
        return saved["sha"]

    def save(self, library: dict, expected_sha: str | None) -> str:
        """Reject stale editors instead of overwriting a newer receipt or lease."""
        validate_education(library)
        self.vault._check_repo()
        return self._write(deepcopy(library), expected_sha)

    def upload_pdf(self, data: bytes) -> dict:
        from education_print import normalize_education_pdf
        if not isinstance(data, bytes) or not 1 <= len(data) <= MAX_PDF_BYTES:
            raise ValueError("Choose a one-page PDF no larger than 5 MiB.")
        pdf = normalize_education_pdf(data)
        if not isinstance(pdf, bytes) or not 1 <= len(pdf) <= MAX_PDF_BYTES:
            raise ValueError("The normalized education PDF is too large.")
        digest = sha256(pdf).hexdigest()
        self.vault._check_repo()
        library, _ = self._read()
        for topic in library["topics"]:
            if topic["pdf"]["sha256"] == digest:
                # Reuse the asset for an edit. Adding a second topic with this
                # hash is rejected by upsert_topic/validate_education.
                return deepcopy(topic["pdf"])
        asset_id = uuid.uuid4().hex
        token = self._cipher().encrypt(pdf)
        body = {"message": "Add encrypted education asset", "branch": self.vault.config.branch,
                "content": base64.b64encode(token).decode("ascii")}
        response = self.vault._request("PUT", "/contents/" + ASSET_PREFIX + "/" + asset_id + ".enc", json=body)
        if response.status_code not in (200, 201):
            raise StorageError("The education PDF upload was not confirmed. Reload the library before retrying.")
        result = self.vault._json(response)
        saved = result.get("content")
        if not isinstance(saved, dict) or not _git_sha(saved.get("sha")):
            raise StorageError("The education PDF upload was not confirmed. Reload the library before retrying.")
        return {"asset_id": asset_id, "git_sha": saved["sha"], "sha256": digest, "size": len(pdf)}

    def load_pdf(self, descriptor: dict) -> bytes:
        validate_pdf_descriptor(descriptor)
        self.vault._check_repo()
        response = self.vault._request("GET", "/git/blobs/" + descriptor["git_sha"])
        if response.status_code != 200:
            raise StorageError("The education PDF could not be loaded.")
        try:
            result = self.vault._json(response)
            encoded = result["content"]
            if (result.get("encoding") != "base64" or result.get("sha") != descriptor["git_sha"]
                    or not isinstance(encoded, str) or len(encoded) > MAX_ASSET_TOKEN_BYTES * 2
                    or type(result.get("size")) is not int or not 1 <= result["size"] <= MAX_ASSET_TOKEN_BYTES):
                raise ValueError
            token = base64.b64decode("".join(encoded.split()), validate=True)
            if len(token) != result["size"] or len(token) > MAX_ASSET_TOKEN_BYTES:
                raise ValueError
            pdf = self._cipher().decrypt(token)
            if len(pdf) != descriptor["size"] or sha256(pdf).hexdigest() != descriptor["sha256"]:
                raise ValueError
            from education_print import normalize_education_pdf
            normalize_education_pdf(pdf)
        except (StorageError, ValueError, TypeError, KeyError, UnicodeError, InvalidToken):
            raise StorageError("The education PDF could not be decrypted or validated.") from None
        return pdf

    def claim(self, candidate_ids: list[str], packet_id: str, expected_revisions: dict, *,
              now: datetime | None = None, expected_config_signature: str | None = None) -> dict | None:
        """Reserve at most one due pager. No 14-day history is written here."""
        candidates = _candidate_ids(candidate_ids)
        if (not _ident(packet_id) or not isinstance(expected_revisions, dict)
                or any(not _ident(key) or not _ident(value) for key, value in expected_revisions.items())
                or any(key not in expected_revisions for key in candidates)
                or (expected_config_signature is not None and not _digest(expected_config_signature))):
            raise ValueError("The education matching snapshot is invalid.")
        instant = _utc(now)
        self.vault._check_repo()
        for _ in range(MAX_SAVE_ATTEMPTS):
            library, version = self._read()
            signature = configuration_signature(library)
            if expected_config_signature is not None and signature != expected_config_signature:
                raise ConflictError(_CHANGED)
            if not library["on_service"]:
                return None
            topics = {row["id"]: row for row in library["topics"]}
            matching = [key for key in candidates if key in topics and topics[key]["enabled"]
                        and topics[key]["revision"] == expected_revisions[key]]
            for topic_id, receipt in library["history"].items():
                if receipt["packet_id"] == packet_id:
                    if topic_id in matching and topics[topic_id]["revision"] == receipt["revision"]:
                        return _claim(topics[topic_id], packet_id, signature, replay=True)
                    return None
            for topic_id, lease in library["leases"].items():
                if lease["packet_id"] == packet_id and instant < _time(lease["expires_at"]):
                    if (topic_id in matching and topics[topic_id]["revision"] == lease["revision"]
                            and lease["config_signature"] == signature):
                        return _claim(topics[topic_id], packet_id, signature, lease=lease)
                    return None
            topic = choose_due(library, matching, now=instant)
            if topic is None:
                return None
            result = deepcopy(library)
            result["leases"] = {key: value for key, value in result["leases"].items()
                                if instant < _time(value["expires_at"])}
            lease = {"packet_id": packet_id, "lease_id": uuid.uuid4().hex, "revision": topic["revision"],
                     "claimed_at": utc_timestamp(instant), "expires_at": utc_timestamp(instant + LEASE_DURATION),
                     "config_signature": signature}
            result["leases"][topic["id"]] = lease
            claim = _claim(topic, packet_id, signature, lease=lease)
            try:
                self._write(result, version)
            except ConflictError:
                continue
            except StorageError:
                # An uncertain response may follow a completed write. Verify
                # this exact lease once, without making a different claim.
                try:
                    fresh, _ = self._read()
                    _check_claim_config(fresh, claim)
                    if _lease_matches(fresh["leases"].get(topic["id"]), claim):
                        return claim
                except (StorageError, ValueError):
                    pass
                raise StorageError("The education reservation was not confirmed. Reload before trying another packet.") from None
            return claim
        raise ConflictError("Education changed during reservation. Prepare another packet after reloading.")

    def commit(self, claim: dict, *, now: datetime | None = None) -> str:
        """Record a successfully composed and guarded packet immediately before release."""
        _validate_claim(claim)
        instant = _utc(now)
        self.vault._check_repo()
        for _ in range(MAX_SAVE_ATTEMPTS):
            library, version = self._read()
            _check_claim_config(library, claim)
            if _receipt_matches(library, claim):
                return "unchanged"
            lease = library["leases"].get(claim["topic"]["id"])
            if (claim["replay"] or not _lease_matches(lease, claim)
                    or instant >= _time(lease["expires_at"]) or instant < _time(lease["claimed_at"])):
                raise ConflictError("The education reservation expired or changed. Prepare another packet.")
            result = deepcopy(library)
            result["leases"].pop(claim["topic"]["id"])
            result["history"][claim["topic"]["id"]] = {
                "packet_id": claim["packet_id"], "printed_at": utc_timestamp(instant), "revision": claim["revision"]}
            try:
                self._write(result, version)
            except ConflictError:
                continue
            except StorageError:
                # Do not blindly repeat an ambiguous delivery write. A reload
                # must show this packet's exact receipt before release proceeds.
                try:
                    fresh, _ = self._read()
                    _check_claim_config(fresh, claim)
                    if _receipt_matches(fresh, claim):
                        return "unchanged"
                except (StorageError, ValueError):
                    pass
                raise StorageError("The education delivery receipt was not confirmed. Reload before retrying.") from None
            return "saved"
        raise ConflictError("Education changed during delivery recording. Reload before retrying.")

    def release(self, claim: dict) -> str:
        """Release only this worker's lease after a failed or cancelled generation."""
        _validate_claim(claim)
        if claim["replay"]:
            return "unchanged"
        self.vault._check_repo()
        for _ in range(MAX_SAVE_ATTEMPTS):
            library, version = self._read()
            topic_id = claim["topic"]["id"]
            if not _lease_matches(library["leases"].get(topic_id), claim):
                return "unchanged"
            result = deepcopy(library)
            result["leases"].pop(topic_id)
            try:
                self._write(result, version)
            except ConflictError:
                continue
            return "released"
        raise ConflictError("The education reservation changed. It will expire automatically.")
