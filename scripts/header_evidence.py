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
from contextlib import closing
from pathlib import Path
from typing import Any

QUESTION = "triage_header_disagreement"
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
