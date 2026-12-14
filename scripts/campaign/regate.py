"""Append a named done unit's verdict without resuming its campaign or rewriting its history."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
from typing import Iterator
import uuid

from .ledger import Ledger, LedgerError
from .ports import GatePort


def _component(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]*", value):
        raise LedgerError(f"Not a single campaign/unit key: {value!r}.")
    return value


@contextmanager
def gate_snapshot(repository: Path, revision: str) -> Iterator[tuple[Path, str]]:
    """Execute committed bytes, never the working tree or a mutable revision after resolution."""
    try:
        resolved = subprocess.run(
            ["git", "-C", str(repository), "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{40,64}", resolved):
            raise LedgerError("The named gate commit did not resolve to a full commit id.")
        with tempfile.TemporaryDirectory(prefix="regate-") as temporary:
            root = Path(temporary)
            archive_path = root / "code.tar"
            subprocess.run(["git", "-C", str(repository), "archive", "--format=tar",
                            f"--output={archive_path}", resolved], check=True, capture_output=True)
            code = root / "code"
            code.mkdir()
            with tarfile.open(archive_path) as archive:
                archive.extractall(code, filter="data")
            script = code / "scripts" / "verify-run-invariants.py"
            if not script.is_file():
                raise LedgerError("The named commit has no scripts/verify-run-invariants.py.")
            yield script, resolved
    except (OSError, subprocess.CalledProcessError, tarfile.TarError) as error:
        raise LedgerError(f"Cannot export the named gate commit: {error}") from error


def _within(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()) or resolved == root.resolve():
        raise LedgerError(f"Re-gate path is outside the campaign workspace root: {path}.")
    return resolved


def record(book: Ledger, unit_keys: list[str], *, workspace_root: Path, script: Path,
           gate_commit: str, now: str, timeout: float = 1200.0) -> list[dict]:
    """Prevalidate the entire explicit selection; run only its gate; append immutable supplements.

    No backend, Console, raw-data operation, terminal transition or Catalog write is called here.
    Unreferenced reports/supplements after an interrupted transaction are not ledger verdicts.
    """
    if not unit_keys or len(set(unit_keys)) != len(unit_keys):
        raise LedgerError("Name each done unit exactly once (--unit KEY, repeatable); no implicit all-units selection.")
    if not re.fullmatch(r"[0-9a-f]{40,64}", gate_commit):
        raise LedgerError("Re-gate requires a resolved full gate commit id.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise LedgerError("Re-gate timeout must be positive.")
    campaign = book.campaign()
    if Path(campaign["workspace_root"]).resolve() != workspace_root.resolve():
        raise LedgerError("The selected ledger belongs to another workspace root.")
    campaign_dir = _within(workspace_root / "_campaigns" / _component(campaign["campaign_id"]), workspace_root)
    if book.path.resolve() != campaign_dir / "ledger.sqlite":
        raise LedgerError("The selected ledger is not this campaign's ledger.sqlite.")
    if book.runner().get("pid"):
        raise LedgerError("Re-gate requires no claimed campaign runner; it never starts or stops one.")
    selected = []
    for key in unit_keys:
        _component(key)
        unit = book.unit(key)
        if unit["state"] != "done":
            raise LedgerError(f"Re-gate refuses {key}: state is {unit['state']!r}, not 'done'.")
        workspace = _within(Path(unit.get("workspace") or ""), workspace_root)
        if not workspace.is_dir() or not (workspace / "provenance" / "run-manifest.json").is_file():
            raise LedgerError(f"Re-gate refuses {key}: its retained workspace/manifest is absent.")
        if workspace.is_relative_to(campaign_dir):
            raise LedgerError(f"Re-gate refuses {key}: workspace is inside campaign metadata.")
        selected.append((unit, workspace))
    gate = GatePort(script=script, gate_commit=gate_commit, timeout=timeout)
    results = []
    for unit, workspace in selected:
        token = uuid.uuid4().hex
        report_dir = _within(campaign_dir / "gate" / unit["unit_key"] / f"regate-{token}", campaign_dir)
        report_dir.mkdir(parents=True, exist_ok=False)
        verdict = gate.run(str(workspace), "final", report_dir / "report.json")
        verdict["detail"] = "regate" + (": " + verdict["detail"] if verdict.get("detail") else "")
        supplement = {
            "schema": "msdial-campaign-regate.v1", "reason": "regate", "at": now,
            "campaign_id": campaign["campaign_id"], "unit_key": unit["unit_key"],
            "gate_commit": gate_commit, "verdict": verdict,
            "terminal_reason_unchanged": unit["terminal_reason"],
            "terminal_updated": False, "catalog_updated": False,
        }
        # A new sidecar is the unit's campaign-record supplement; campaign-record.json is never rewritten.
        record_path = _within(workspace / "provenance" / "campaign-regate" / f"{token}.json", workspace)
        record_path.parent.mkdir(parents=True, exist_ok=True)
        data = (json.dumps(supplement, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode("utf-8")
        with record_path.open("xb") as stream:
            stream.write(data)
        verdict_id = book.append_regate(unit["unit_key"], verdict, now=now, workspace=unit["workspace"],
                                        record_path=str(record_path), record_sha256=hashlib.sha256(data).hexdigest())
        results.append({**supplement, "verdict_id": verdict_id, "record_path": str(record_path)})
    return results
