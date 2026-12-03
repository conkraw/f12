"""Small encrypted monthly CAPD aggregates, independent of patient handoffs.

Only a fixed path and a generic commit message are sent unencrypted. Records
contain dates, print times, and counts. They never contain patient identifiers
or source handoff text. Concurrent saves merge by day and latest print time.
"""
from __future__ import annotations

import base64
from copy import deepcopy
from datetime import datetime
import json
import re

from cryptography.fernet import Fernet, InvalidToken

from capd_audit import validate_audit_record, validate_morning_audit_record, is_morning_audit
from github_store import GitHubVault, StorageError, ConflictError


PREFIX = "encrypted-data/capd-audit"
MAX_PLAINTEXT_BYTES = 16_384
MAX_TOKEN_BYTES = 24_000
MAX_SAVE_ATTEMPTS = 3

_INVALID = "The saved CAPD audit could not be decrypted or validated. Nothing was overwritten."
_UNCONFIRMED = "CAPD audit saving was not confirmed. Refresh the audit before retrying."


def _validate_month(month: str) -> None:
    if not isinstance(month, str) or not re.fullmatch(r"\d{4}-\d{2}", month):
        raise ValueError("Choose a CAPD audit month in YYYY-MM format.")
    try:
        datetime.strptime(month + "-01", "%Y-%m-%d")
    except ValueError:
        raise ValueError("The CAPD audit month is invalid.") from None


def _valid_sha(value) -> bool:
    return (isinstance(value, str) and 1 <= len(value) <= 128
            and not any(char.isspace() or ord(char) < 32 or ord(char) == 127
                        for char in value))


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate fields are not permitted.")
        result[key] = value
    return result


def _validate_payload(payload: dict, month: str) -> None:
    if (not isinstance(payload, dict) or set(payload) != {"schema", "month", "records"}
            or type(payload["schema"]) is not int or payload["schema"] != 1
            or payload["month"] != month or not isinstance(payload["records"], list)
            or len(payload["records"]) > 31):
        raise ValueError("The CAPD audit monthly structure is invalid.")
    dates = set()
    for record in payload["records"]:
        validate_audit_record(record)
        if record["date"][:7] != month or record["date"] in dates:
            raise ValueError("The CAPD audit monthly dates are invalid.")
        dates.add(record["date"])


class CapdAuditStore:
    """Use the existing private-storage connection and Fernet encryption key."""

    def __init__(self, vault: GitHubVault):
        self.vault = vault

    def _cipher(self) -> Fernet:
        try:
            if not isinstance(self.vault.key, str):
                raise ValueError
            return Fernet(self.vault.key.encode("ascii"))
        except (ValueError, TypeError, UnicodeError):
            raise StorageError("The CAPD audit encryption key is invalid. Nothing was saved.") from None

    def _read_month(self, month: str) -> tuple[list[dict], str | None]:
        response = self.vault._request("GET", "/contents/" + PREFIX + "/" + month + ".enc",
                                       params={"ref": self.vault.config.branch})
        if response.status_code == 404:
            return [], None
        if response.status_code != 200:
            raise StorageError("The CAPD audit month could not be loaded. Nothing was overwritten.")
        try:
            data = self.vault._json(response)
            if (data.get("type") != "file" or data.get("encoding") != "base64"
                    or not _valid_sha(data.get("sha"))):
                raise ValueError
            encoded = data["content"]
            if not isinstance(encoded, str) or len(encoded) > MAX_TOKEN_BYTES * 2:
                raise ValueError
            token = base64.b64decode("".join(encoded.split()), validate=True)
            if len(token) > MAX_TOKEN_BYTES:
                raise ValueError
            plaintext = self._cipher().decrypt(token)
            if len(plaintext) > MAX_PLAINTEXT_BYTES:
                raise ValueError
            payload = json.loads(plaintext, object_pairs_hook=_unique_object)
            _validate_payload(payload, month)
        except (StorageError, ValueError, TypeError, KeyError, UnicodeError, InvalidToken):
            raise StorageError(_INVALID) from None
        return sorted(payload["records"], key=lambda row: row["date"], reverse=True), data["sha"]

    def list_months(self) -> list[str]:
        self.vault._check_repo()
        response = self.vault._request("GET", "/contents/" + PREFIX,
                                       params={"ref": self.vault.config.branch})
        if response.status_code == 404:
            return []
        if response.status_code != 200:
            raise StorageError("The CAPD audit months could not be loaded.")
        try:
            listing = response.json()
            # GitHub's Contents directory listing is capped at 1,000 entries.
            # Refuse a possibly incomplete report instead of silently truncating.
            if not isinstance(listing, list) or len(listing) >= 1000:
                raise ValueError
            months = set()
            for entry in listing:
                if not isinstance(entry, dict):
                    raise ValueError
                name = entry.get("name")
                if (entry.get("type") != "file" or not isinstance(name, str)
                        or not re.fullmatch(r"\d{4}-\d{2}\.enc", name)):
                    continue
                month = name[:-4]
                _validate_month(month)
                if month in months:
                    raise ValueError
                months.add(month)
        except (ValueError, TypeError):
            raise StorageError("The CAPD audit month listing is invalid or incomplete.") from None
        return sorted(months, reverse=True)

    def load_month(self, month: str) -> list[dict]:
        _validate_month(month)
        self.vault._check_repo()
        records, _ = self._read_month(month)
        return records

    def _put_payload(self, records: list[dict], month: str, sha: str | None) -> dict:
        payload = {"schema": 1, "month": month,
                   "records": sorted(records, key=lambda row: row["date"])}
        _validate_payload(payload, month)
        plaintext = json.dumps(payload, sort_keys=True, ensure_ascii=False,
                               separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(plaintext) > MAX_PLAINTEXT_BYTES:
            raise StorageError("The CAPD audit month is too large. Nothing was saved.")
        token = self._cipher().encrypt(plaintext)
        if len(token) > MAX_TOKEN_BYTES:
            raise StorageError("The CAPD audit month is too large. Nothing was saved.")
        body = {"message": "Update encrypted CAPD audit", "branch": self.vault.config.branch,
                "content": base64.b64encode(token).decode("ascii")}
        if sha is not None:
            body["sha"] = sha
        return body

    def upsert(self, record: dict) -> str:
        """Keep one morning row per day, with a strictly later AM print replacing it.

        An incoming morning print replaces a legacy PM row for the same date.
        PM history on other dates is retained without changes.

        Returns saved, unchanged, or superseded. Only explicit conflict
        responses are retried. An uncertain write is never blindly repeated.
        """
        incoming = deepcopy(record)
        validate_morning_audit_record(incoming)
        month = incoming["date"][:7]
        self.vault._check_repo()
        for _ in range(MAX_SAVE_ATTEMPTS):
            records, sha = self._read_month(month)
            by_date = {row["date"]: row for row in records}
            current = by_date.get(incoming["date"])
            if current is not None:
                if current == incoming:
                    return "unchanged"
                if is_morning_audit(current):
                    old_time = datetime.fromisoformat(current["printed_at"])
                    new_time = datetime.fromisoformat(incoming["printed_at"])
                    if old_time > new_time:
                        return "superseded"
                    if old_time == new_time:
                        raise ConflictError("CAPD audit snapshots disagree at the same print time. Refresh the audit before retrying.")
            by_date[incoming["date"]] = incoming
            response = self.vault._request(
                "PUT", "/contents/" + PREFIX + "/" + month + ".enc",
                json=self._put_payload(list(by_date.values()), month, sha))
            if response.status_code in (409, 422):
                continue
            if response.status_code not in (200, 201):
                raise StorageError(_UNCONFIRMED)
            try:
                result = self.vault._json(response)
                saved_content = result.get("content")
                if not isinstance(saved_content, dict) or not _valid_sha(saved_content.get("sha")):
                    raise ValueError
            except (StorageError, ValueError, TypeError):
                raise StorageError(_UNCONFIRMED) from None
            return "saved"
        raise ConflictError("The CAPD audit changed during saving. Refresh the audit before retrying.")
