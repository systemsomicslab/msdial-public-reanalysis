"""Append a named done unit's verdict without resuming its campaign or rewriting its history."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import subprocess
import tarfile
import tempfile
from typing import Iterator
import uuid

from .ledger import Ledger, LedgerError, schema_version
from . import policy
from .ports import GatePort


def _component(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]*", value):
        raise LedgerError(f"Not a single campaign/unit key: {value!r}.")
    return value


@contextmanager
def gate_snapshot(repository: Path, revision: str) -> Iterator[tuple[Path, str]]:
    """Execute committed bytes, never the working tree or a mutable revision after resolution."""
    with tempfile.TemporaryDirectory(prefix="regate-") as temporary:
        try:
            resolved = subprocess.run(
                ["git", "-C", str(repository), "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}"],
                check=True, capture_output=True, text=True,
            ).stdout.strip()
            if not re.fullmatch(r"[0-9a-f]{40,64}", resolved):
                raise LedgerError("The named gate commit did not resolve to a full commit id.")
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
        except (OSError, subprocess.CalledProcessError, tarfile.TarError) as error:
            raise LedgerError(f"Cannot export the named gate commit: {error}") from error
        yield script, resolved


class RegateLedger(Ledger):
    """Non-migrating schema 5/6/7 handle; not authority for general Ledger writes."""

    def __init__(self, path: Path, *, update_terminal_catalog: bool = False):
        if schema_version(path) not in (5, 6, 7):
            raise LedgerError("Re-gate supports existing schema 5, 6 or 7 only.")
        self.path = Path(path)
        self.commit_hook = None
        self.commits = 0
        self._writing = False
        self.update_terminal_catalog = update_terminal_catalog
        self.connection = sqlite3.connect(self.path.resolve().as_uri() + '?mode=rw',
                                          uri=True, isolation_level=None, timeout=30, cached_statements=0)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA foreign_keys=ON')
        self.connection.set_authorizer(self._authorize)

    def _authorize(self, action, table, column, database, source):
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                      sqlite3.SQLITE_TRANSACTION):
            return sqlite3.SQLITE_OK
        if self._writing and database == 'main' and source is None:
            if action == sqlite3.SQLITE_INSERT and table in ('gate_verdict', 'campaign_event'):
                return sqlite3.SQLITE_OK
            if (self.update_terminal_catalog and action == sqlite3.SQLITE_UPDATE and table == 'unit'
                    and column in ('terminal_reason', 'gate_exit_final', 'terminal_detail', 'updated_at')):
                return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    def append_regate(self, *args, **kwargs):
        self._writing = True
        try:
            return super().append_regate(*args, **kwargs)
        finally:
            self._writing = False

    def promote(self, unit, verdict, now, verdict_id, catalog):
        """Commit local terms plus intent before the non-atomic Catalog call; audit its outcome."""
        if not self.update_terminal_catalog or not _passing(verdict):
            raise LedgerError('Promotion requires explicit opt-in and a passing parsed strict gate.')
        self._writing = True
        try:
            with self.transaction() as db:
                row = db.execute('SELECT * FROM unit WHERE unit_key=?', (unit['unit_key'],)).fetchone()
                if (row is None or any(row[k] != unit[k] for k in
                                      ('state', 'workspace', 'run_job_id', 'terminal_reason', 'catalog_unit_id'))
                        or db.execute('SELECT pid FROM runner WHERE id=1').fetchone()[0]):
                    raise LedgerError('Re-gate promotion identity/runner changed.')
                _bound_catalog(catalog, unit, self.campaign())
                db.execute("UPDATE unit SET terminal_reason='completed', gate_exit_final=0, terminal_detail=?, "
                           "updated_at=? WHERE unit_key=?",
                           (json.dumps({'reason': 'regate', 'verdict_id': verdict_id,
                                        'report_path': verdict['report_path'],
                                        'report_sha256': verdict['report_sha256']}), now, unit['unit_key']))
                db.execute("INSERT INTO campaign_event(at,kind,unit_key,detail_json) VALUES (?,?,?,?)",
                           (now, 'regate_update_intent', unit['unit_key'], json.dumps({'verdict_id': verdict_id,
                            'run_id': f"{unit['unit_key']}:{unit['run_job_id']}",
                            'gate_commit': verdict['gate_commit'], 'report_sha256': verdict['report_sha256'],
                            'terminal_updated': True, 'catalog_status': 'unknown_pending'})))
            try:
                result = catalog.record_run(run_id=f"{unit['unit_key']}:{unit['run_job_id']}",
                    unit_id=unit['catalog_unit_id'], status='completed', gate_exit_code=0,
                    gate_verdict=policy.gate_verdict_token(0),
                    provenance={'regate': {'gate_commit': verdict['gate_commit'],
                                           'report_sha256': verdict['report_sha256']}})
                if result.get('ok') is True:
                    status = 'confirmed'
                elif result.get('reason') == 'exception':
                    status = 'unknown_exception'
                else:
                    status = 'unconfirmed'
            except Exception:
                status = 'unknown_exception'
            self.event('regate_update_result', now, {'verdict_id': verdict_id,
                       'terminal_updated': True, 'catalog_status': status}, unit['unit_key'])
            return status
        finally:
            self._writing = False


def _passing(verdict):
    return (verdict.get('exit_code') == 0 and verdict.get('strict') is True
            and not policy.gate_report_problem(verdict) and not verdict.get('fail_ids')
            and not verdict.get('strict_hold_ids'))


def _bound_catalog(catalog, unit, campaign):
    run_id = f"{unit['unit_key']}:{unit['run_job_id']}"
    existing = catalog.regate_run(run_id)
    provenance = existing.get('provenance') or {}
    if (existing.get('run_id') != run_id or existing.get('unit_id') != unit['catalog_unit_id']
            or existing.get('status') != 'outputs_produced'
            or provenance.get('campaign_id') != campaign['campaign_id']
            or provenance.get('manifest_digest') != campaign['manifest_digest']):
        raise LedgerError('Existing Catalog run identity/status does not match this campaign unit.')


def _within(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()) or resolved == root.resolve():
        raise LedgerError(f"Re-gate path is outside the campaign workspace root: {path}.")
    return resolved


def record(book: Ledger, unit_keys: list[str], *, workspace_root: Path, script: Path,
           gate_commit: str, now: str, timeout: float = 1200.0, libraries=None,
           update_terminal_catalog: bool = False, catalog=None) -> list[dict]:
    """Prevalidate the entire explicit selection; run only its gate; append immutable supplements.

    No backend, Console or raw-data operation is called. Terminal/Catalog updates are explicit opt-in only.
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
    if update_terminal_catalog and (not isinstance(book, RegateLedger)
                                    or not book.update_terminal_catalog or catalog is None):
        raise LedgerError('Terminal/Catalog updates require the explicit opt-in handle and Catalog port.')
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
        if update_terminal_catalog:
            if unit['terminal_reason'] != 'outputs_produced' or not unit.get('run_job_id'):
                raise LedgerError('Opt-in requires outputs_produced and an existing production job identity.')
            _bound_catalog(catalog, unit, campaign)
    gate = GatePort(script=script, gate_commit=gate_commit, timeout=timeout)
    results = []
    for unit, workspace in selected:
        token = uuid.uuid4().hex
        report_dir = _within(campaign_dir / "gate" / unit["unit_key"] / f"regate-{token}", campaign_dir)
        report_dir.mkdir(parents=True, exist_ok=False)
        verdict = policy.redactor(libraries or {})(gate.run(str(workspace), "final", report_dir / "report.json"))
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
        if update_terminal_catalog and _passing(verdict):
            status = book.promote(unit, verdict, now, verdict_id, catalog)
            results[-1].update(terminal_updated=True, catalog_updated=status == 'confirmed', catalog_status=status)
    return results
