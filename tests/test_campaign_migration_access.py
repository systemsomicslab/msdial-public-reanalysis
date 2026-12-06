"""Migration authorization is exercised on synthetic ledgers, never campaign data."""

from contextlib import closing, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import importlib.util
import io
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import campaign_fakes as fakes
from campaign import ledger


def legacy_ledger(world, version=6, path=None):
    """Copy a synthetic approved ledger into a fresh old-schema fixture."""
    path = path or world.directory / f"schema-{version}.sqlite"
    with closing(sqlite3.connect(world.ledger_path)) as source:
        statements = list(source.iterdump())
    statements = [
        s.replace("'resource', ", "") if s.startswith("CREATE TABLE runner") else s
        for s in statements
    ]
    with closing(sqlite3.connect(path)) as target:
        target.executescript("\n".join(statements))
        target.execute(
            "UPDATE meta SET value=? WHERE key='schema_version'", (str(version),)
        )
        target.commit()
    return path


def cli_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "campaign-runner.py"
    spec = importlib.util.spec_from_file_location("migration_runner_cli", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MigrationAccessTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.world = fakes.World(Path(self.directory.name), ["u1"])
        self.path = legacy_ledger(self.world)
        self.cli = cli_module()

    def matching_pin(self):
        return patch.object(
            ledger, "_running_code_identity", return_value=self.world.pins["gate"]
        )

    def update_runner(self, heartbeat):
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute(
                "UPDATE runner SET pid=?,host=?,heartbeat_at=? WHERE id=1",
                (os.getpid(), socket.gethostname(), heartbeat),
            )

    def unchanged_refusal(self, match, **kwargs):
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ledger.LedgerError, match):
            ledger.Ledger(self.path, **kwargs)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(ledger.schema_version(self.path), 6)

    def test_default_read_and_non_execution_actions_do_not_write_even_journal_settings(
        self,
    ):
        for action in (None, "status", "export", "verify-env", "approve"):
            with self.subTest(action=action):
                self.unchanged_refusal(
                    "Status/read opens never migrate", migration_action=action
                )
        self.assertFalse(Path(str(self.path) + "-wal").exists())
        # A checkpointed WAL-mode ledger may need coordination files on a read-only open,
        # but no frames, checkpoint, schema change or database-byte change is permitted.
        with closing(sqlite3.connect(self.path)) as c:
            c.execute("PRAGMA journal_mode=WAL")
        self.unchanged_refusal("Status/read opens never migrate")
        wal = Path(str(self.path) + "-wal")
        if wal.exists():
            self.assertEqual(wal.stat().st_size, 0)

    def test_status_export_and_verify_env_cli_leave_schema6_bytes_unchanged(self):
        for command in ("status", "export", "verify-env"):
            with self.subTest(command=command):
                before = self.path.read_bytes()
                args = [
                    "--workspace-root",
                    str(self.world.workspace_root),
                    command,
                    "--campaign",
                    "test-campaign",
                ]
                if command == "export":
                    args += ["--out", str(Path(self.directory.name) / "status.json")]
                stderr = io.StringIO()
                with (
                    patch.object(self.cli, "_approved_ledger", return_value=self.path),
                    redirect_stderr(stderr),
                    redirect_stdout(io.StringIO()),
                ):
                    result = self.cli.main(args)
                self.assertEqual(result, self.cli.EXIT_REFUSED)
                self.assertIn("Status/read opens never migrate", stderr.getvalue())
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(ledger.schema_version(self.path), 6)

    def test_read_and_active_holder_refusal_preserve_a_live_wal_ledger(self):
        with closing(sqlite3.connect(self.path)) as holder:
            holder.execute("PRAGMA journal_mode=WAL")
            holder.execute(
                "UPDATE runner SET pid=?,host=?,heartbeat_at=? WHERE id=1",
                (
                    os.getpid(),
                    socket.gethostname(),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            holder.commit()
            wal = Path(str(self.path) + "-wal")
            before = (self.path.read_bytes(), wal.read_bytes())
            self.unchanged_refusal("Status/read opens never migrate")
            with self.matching_pin():
                self.unchanged_refusal("another runner holds", migration_action="run")
            self.assertEqual((self.path.read_bytes(), wal.read_bytes()), before)

    def test_wrong_pin_dirty_pin_and_revoked_approval_refuse_without_changes(self):
        for code in (
            {"commit": "d" * 40, "dirty": False},
            {"commit": "c" * 40, "dirty": True},
            {},
        ):
            with patch.object(ledger, "_running_code_identity", return_value=code):
                self.unchanged_refusal("approved code pin", migration_action="run")
        with closing(sqlite3.connect(self.path)) as c, c:
            c.execute(
                "UPDATE approval SET revoked_at='2026-12-06',revoked_by='Test Person',revoke_reason='test'"
            )
        with self.matching_pin():
            self.unchanged_refusal("live approval", migration_action="resume")

    def test_fresh_heartbeat_blocks_even_if_the_holder_pid_is_dead(self):
        self.update_runner(datetime.now(timezone.utc).isoformat())
        with (
            self.matching_pin(),
            patch("msdial_app.process_liveness.process_is_alive", return_value=False),
        ):
            self.unchanged_refusal("another runner holds", migration_action="run")

    def test_live_or_unknown_pid_blocks_even_with_a_stale_heartbeat(self):
        self.update_runner("2000-01-01T00:00:00+00:00")
        for alive in (True, None):
            with (
                self.matching_pin(),
                patch(
                    "msdial_app.process_liveness.process_is_alive", return_value=alive
                ),
            ):
                self.unchanged_refusal(
                    "another runner holds", migration_action="resume"
                )

    def test_explicit_clean_approved_run_or_resume_migrates_and_preserves_rows(self):
        for action in ("run", "resume"):
            with self.subTest(action=action):
                target = legacy_ledger(
                    self.world, path=self.world.directory / f"{action}.sqlite"
                )
                with (
                    self.matching_pin(),
                    ledger.Ledger(target, migration_action=action) as book,
                ):
                    self.assertEqual(ledger.schema_version(target), 7)
                    self.assertEqual(book.unit("u1")["state"], "pending")
                    self.assertEqual(
                        book.connection.execute("PRAGMA foreign_key_check").fetchall(),
                        [],
                    )
                    book.pause("resource", "test", "2026-12-06T00:00:00+00:00")
                    self.assertEqual(book.runner()["pause_kind"], "resource")

    def test_run_and_resume_cli_are_the_only_routes_that_request_migration(self):
        for command in ("run", "resume"):
            with self.subTest(command=command):
                target = legacy_ledger(
                    self.world, path=self.world.directory / f"cli-{command}.sqlite"
                )
                args = [
                    "--workspace-root",
                    str(self.world.workspace_root),
                    command,
                    "--campaign",
                    "test-campaign",
                ]
                with (
                    self.matching_pin(),
                    patch.object(self.cli, "_approved_ledger", return_value=target),
                    patch.object(
                        self.cli, "_no_work_left", return_value=self.cli.EXIT_OK
                    ),
                    patch.object(self.cli, "Environment") as environment,
                    redirect_stdout(io.StringIO()),
                ):
                    self.assertEqual(self.cli.main(args), self.cli.EXIT_OK)
                    environment.assert_not_called()
                self.assertEqual(ledger.schema_version(target), 7)

    def test_authority_is_checked_inside_write_transaction_and_failure_rolls_back(self):
        before = self.path.read_bytes()
        original = ledger.Ledger._check_migration_authority
        checked = []

        def check(book):
            checked.append(book.connection.in_transaction)
            original(book)

        def crash(phase):
            if phase == "before":
                raise fakes.Crash()

        with (
            self.matching_pin(),
            patch.object(ledger.Ledger, "_check_migration_authority", check),
        ):
            with self.assertRaises(fakes.Crash):
                ledger.Ledger(self.path, migration_action="run", commit_hook=crash)
        self.assertEqual(checked, [True])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(ledger.schema_version(self.path), 6)
