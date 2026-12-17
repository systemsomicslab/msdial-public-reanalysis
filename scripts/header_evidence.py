"""Read-only bindings to header disagreements in a campaign ledger.

The fingerprint is SHA-256 of the complete campaign_event row, encoded as
UTF-8 JSON with sorted keys, compact separators and ensure_ascii=False.
No ledger location is part of the released binding.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import os
from contextlib import closing
from pathlib import Path
from typing import Any
from collections.abc import Iterable

QUESTION = "triage_header_disagreement"
DERIVATION_FIELD = "header_event_derivation"
_KEY_SEPARATORS = "-_.@+"


def key_of_unit(key: Any, unit: str | None) -> bool:
    key = str(key or "")
    return bool(unit) and (key == unit or (key.startswith(unit) and key[len(unit):len(unit) + 1] in tuple(_KEY_SEPARATORS)))


def binding_problem(value: Any) -> str | None:
    if (not isinstance(value, dict) or set(value) != {"campaign_id", "seq", "sha256"}
            or not isinstance(value.get("campaign_id"), str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value["campaign_id"])
            or type(value.get("seq")) is not int or value["seq"] < 1
            or not isinstance(value.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", value["sha256"])):
        return "header_event must be {campaign_id, seq, sha256} with a positive seq and a SHA-256"
    return None


def safe_relative_identity(value: Any) -> bool:
    return (isinstance(value, str) and bool(value) and not value.startswith(("/", "\\"))
            and ":" not in value and not any(ord(char) < 32 for char in value)
            and ".." not in value.replace("\\", "/").split("/"))


def read_event(ledger: Path, seq: int, unit: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Return (portable binding, full row, parsed detail); refuse unrelated events."""
    if type(seq) is not int or seq < 1:
        raise ValueError("--header-event must be a positive event seq")
    try:
        with closing(sqlite3.connect(Path(ledger).resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            campaigns = connection.execute("SELECT campaign_id FROM campaign").fetchall()
            row = connection.execute("SELECT * FROM campaign_event WHERE seq = ?", (seq,)).fetchone()
    except sqlite3.Error as error:
        raise ValueError(f"header ledger cannot be read ({error})") from error
    if len(campaigns) != 1:
        raise ValueError("header ledger must name exactly one campaign")
    if row is None:
        raise ValueError(f"header ledger has no event {seq}")
    event = dict(row)
    try:
        detail = json.loads(event["detail_json"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"header event {seq} has no readable detail") from error
    if (event.get("kind") != "header_reconciliation" or not isinstance(detail, dict)
            or detail.get("verdict") != "disagree" or detail.get("reason") != QUESTION):
        raise ValueError(f"event {seq} must be header_reconciliation, verdict disagree, reason {QUESTION}")
    if not key_of_unit(str(event.get("unit_key") or "").split("@", 1)[0], unit.split("@", 1)[0]):
        raise ValueError(f"header event {seq} is about another unit, not {unit}")
    fingerprint = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":"),
                                           ensure_ascii=False).encode("utf-8")).hexdigest()
    binding = {"campaign_id": campaigns[0]["campaign_id"], "seq": seq, "sha256": fingerprint}
    problem = binding_problem(binding)
    if problem:
        raise ValueError(problem)
    return binding, event, detail


def resolve_event_lineage(ledger: Path, event: dict[str, Any], detail: dict[str, Any],
                          unit: str, lineage: Iterable[str]) -> dict[str, str] | None:
    """Resolve direct ancestry or one hash-bound polarity split in this ledger's own handoffs."""
    ancestors = set(lineage)
    digest = detail.get("triage_sha256")
    if isinstance(digest, str) and digest in ancestors:
        return None
    reason = "header event triage_sha256 is not in the payload's lineage"
    key = detail.get("analysis_unit_key")
    base_unit = unit.split("@", 1)[0]
    if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@+-]*", key)
            or not key_of_unit(key.split("@", 1)[0], base_unit)
            or key.split("@", 1)[0] != str(event.get("unit_key") or "").split("@", 1)[0]):
        raise ValueError(reason + "; no matching derived analysis_unit_key")
    campaign = Path(ledger).resolve().parent
    folder = campaign / "handoffs" / key
    matches = []
    for path in sorted(folder.glob("*.polarity-split.json")):
        # Do not follow a handoff/file alias to another unit or campaign.
        if path.resolve() != path or not path.is_file():
            raise ValueError(reason + "; derived payload is outside its recorded campaign handoffs")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == digest:
            matches.append((path, data))
    if len(matches) != 1:
        raise ValueError(reason + "; expected exactly one matching polarity-split payload in this campaign's handoffs")
    path, data = matches[0]
    payload = json.loads(data.decode("utf-8-sig"))
    origin = payload.get("derived_from") if isinstance(payload, dict) else None
    if (not isinstance(origin, dict) or origin.get("kind") != "polarity_split"
            or payload.get("unit_id") != base_unit
            or not isinstance(origin.get("triage_sha256"), str) or origin["triage_sha256"] not in ancestors):
        raise ValueError(reason + "; polarity-split payload does not derive from this unit's lineage")
    return {"kind": "polarity_split", "sha256": digest,
            "relative_path": path.relative_to(campaign).as_posix(), "triage_sha256": origin["triage_sha256"]}


def header_facts(ledger: Path, binding: dict[str, Any], unit: str,
                 expected_preflight: str | None = None, *,
                 redact_terms: Iterable[str] = ()) -> tuple[bytes, Path, str]:
    """Build portable facts; retain the private source location only in memory for rechecking."""
    problem = binding_problem(binding)
    if problem:
        raise ValueError(problem)
    actual, event, detail = read_event(ledger, binding["seq"], unit)
    if actual != binding:
        raise ValueError("header event changed since the person's answer")
    with closing(sqlite3.connect(Path(ledger).resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute("SELECT workspace FROM unit WHERE unit_key = ?", (event["unit_key"],)).fetchone()
    if row is None or not row[0]:
        raise ValueError("header event has no recorded unit workspace")
    preflight = Path(row[0]) / "provenance" / "raw-metadata-preflight.json"
    data = preflight.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if expected_preflight is not None and digest != expected_preflight:
        raise ValueError("preflight changed since the header facts were bound")
    records = json.loads(data)
    if not isinstance(records, list):
        raise ValueError("preflight must contain a list of raw metadata records")
    raw = Path(row[0]) / "raw" / "data"
    names = set(redact_terms)
    for name in (os.environ.get("USERNAME"), os.environ.get("USER"), Path.home().name):
        if name:
            names.add(name)
            names.update(part for part in re.split(r"[\s._-]+", name) if len(part) >= 3)
    by_member: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        source = Path(record.get("source", {}).get("filePath", ""))
        try:
            member = source.relative_to(raw).as_posix()
        except ValueError:
            continue
        by_member.setdefault(member, []).append(record)

    def portable(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: portable(v) for k, v in value.items()}
        if isinstance(value, list):
            return [portable(v) for v in value]
        if not isinstance(value, str):
            return value
        # A Windows profile path can contain spaces: never leave the surname and tail behind.
        value = re.sub(r'(?:[A-Za-z]:[\\/]|file:/+|\\\\)[^\r\n,;"<>]+', "<path>", value)
        value = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "<email>", value)
        value = re.sub(r"(?<!\S)/(?!/)[^\s,;]+", "<path>", value)
        for name in sorted(names, key=len, reverse=True):
            if name:
                value = re.sub(r"(?<![A-Za-z])" + re.escape(name) + r"(?![A-Za-z])", "<operator>", value, flags=re.I)
        return value

    files = []
    for item in detail.get("files", []):
        member = item.get("member_path") or item.get("file")
        if not safe_relative_identity(member) or any(
                not safe_relative_identity(item[key]) for key in ("file", "member_path") if key in item):
            raise ValueError("header event has no safe relative member path")
        matches = by_member.get(member.replace("\\", "/"), [])
        if len(matches) != 1:
            raise ValueError(f"preflight must identify exactly one record for {member}")
        acquisition = matches[0].get("acquisition", {})
        facts = {}
        for key in ("method", "polarity", "hasMs1", "hasMs2"):
            field = acquisition.get(key)
            if not isinstance(field, dict) or "value" not in field:
                raise ValueError(f"preflight lacks {key} for {member}")
            facts[key] = {k: field[k] for k in ("value", "source", "confidence", "evidence") if k in field}
        for key, event_key in (("method", "acquisition_mode"), ("polarity", "ion_mode")):
            old = item.get(event_key, {}).get("header")
            if old is not None and str(old).casefold() != str(facts[key]["value"]).casefold():
                raise ValueError(f"preflight {key} differs from the bound header event for {member}")
        allowed = ("file", "member_path", "row_index", "basis", "outcome", "result", "reasons",
                   "ion_mode", "acquisition_mode")
        files.append({"event": {k: item[k] if k in ("file", "member_path") else portable(item[k])
                                 for k in allowed if k in item},
                      "acquisition": portable(facts)})
    if not files:
        raise ValueError("header event contains no file facts")
    result = {"schema": "msdial-raw-header-facts.v1", "unit_id": unit, "header_event": binding,
              "preflight_sha256": digest, "files": files}
    return (json.dumps(result, indent=1, ensure_ascii=False) + "\n").encode("utf-8"), preflight, digest
