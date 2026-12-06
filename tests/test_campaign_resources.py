import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import campaign_fakes as fakes
from campaign import ledger, policy
from campaign.resource_guard import transient_resource_error, retry_resource_read


class ResourceTests(unittest.TestCase):
    def world(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return fakes.World(Path(directory.name), ["u1"])

    def test_ledger_nomem_pauses_and_recovers_without_counting_a_unit_failure(self):
        world = self.world()
        with world.open() as book:
            runner = world.runner(book)
            original = book.units
            fail = [True]

            def units(states=None):
                if states is None and fail[0]:
                    fail[0] = False
                    raise MemoryError("SQLite NOMEM simulation")
                return original(states)

            with patch.object(book, "units", side_effect=units):
                runner.run(until_idle=True, max_iterations=2000)
            self.assertEqual(book.unit("u1")["state"], "done")
            self.assertEqual(book.unit("u1")["failures"], 0)
            self.assertTrue(
                any(
                    json.loads(e["detail_json"])["pause_kind"] == "resource"
                    for e in book.events("paused")
                )
            )
            self.assertTrue(
                any(
                    json.loads(e["detail_json"]).get("resource_recovered")
                    for e in book.events("resumed")
                )
            )

    def test_low_commit_holds_both_console_starts_until_capacity_recovers(self):
        world = self.world()
        start = world.clock.now()
        with world.open() as book:
            runner = world.runner(book)
            runner.ports.available_commit = lambda: (
                (10 if (world.clock.now() - start).total_seconds() < 120 else 50)
                * 1024**3
            )
            runner.run(until_idle=True, max_iterations=2000)
            self.assertEqual(book.unit("u1")["state"], "done")
            self.assertGreaterEqual(world.clock.slept, 120)
            waits = book.events("resource_wait")
            self.assertTrue(waits)
            self.assertEqual(
                json.loads(waits[0]["detail_json"])["minimum_available_commit_gib"], 40
            )
            self.assertEqual(world.interactive.console_starts.count(("u1", "run")), 1)

    def test_inflight_job_is_polled_during_a_ledger_memory_pause(self):
        world = self.world()
        with world.open() as book:
            runner = world.runner(book)
            original = book.units
            triggered = [False]
            observed_during_pause = []
            original_job = world.interactive.job

            def job(job_id):
                if runner._resource_retry_at is not None:
                    observed_during_pause.append(job_id)
                return original_job(job_id)

            def units(states=None):
                if (
                    not triggered[0]
                    and states is None
                    and book.unit("u1")["state"] == "running"
                ):
                    triggered[0] = True
                    raise MemoryError("pressure while Console runs")
                return original(states)

            with (
                patch.object(book, "units", side_effect=units),
                patch.object(world.interactive, "job", side_effect=job),
            ):
                runner.run(until_idle=True, max_iterations=2000)
            self.assertTrue(triggered[0])
            self.assertTrue(observed_during_pause)
            self.assertEqual(book.unit("u1")["state"], "done")
            self.assertEqual(world.interactive.console_starts.count(("u1", "run")), 1)
            self.assertEqual(book.unit("u1")["failures"], 0)

    def test_sqlite_lock_is_transient_but_a_schema_error_is_not(self):
        self.assertTrue(
            transient_resource_error(sqlite3.OperationalError("database is locked"))
        )
        self.assertTrue(
            transient_resource_error(sqlite3.OperationalError("out of memory"))
        )
        self.assertFalse(
            transient_resource_error(sqlite3.OperationalError("no such table: unit"))
        )
        for value in (-1, float("nan"), True):
            with self.assertRaises(ValueError):
                policy.CampaignPolicy.from_dict({"minimum_available_commit_gib": value})

    def test_schema5_and6_runners_migrate_transactionally_to_resource_pause_support(
        self,
    ):
        for version in (5, 6):
            with self.subTest(version=version):
                self.check_old_runner(version)

    def test_startup_reads_back_off_and_never_hide_schema_errors(self):
        read = unittest.mock.Mock(
            side_effect=[
                MemoryError(),
                sqlite3.OperationalError("database is locked"),
                MemoryError(),
                MemoryError(),
                "ready",
            ]
        )
        sleeps = []
        self.assertEqual(retry_resource_read(read, sleep=sleeps.append), "ready")
        self.assertEqual(sleeps, [60, 120, 300, 600])
        with self.assertRaises(sqlite3.OperationalError):
            retry_resource_read(
                unittest.mock.Mock(
                    side_effect=sqlite3.OperationalError("no such table: unit")
                ),
                sleep=sleeps.append,
            )

    def test_console_is_observed_if_its_start_succeeds_but_ledger_recording_cannot_allocate(
        self,
    ):
        world = self.world()
        with world.open() as book:
            runner = world.runner(book)
            original_move = runner._move
            original_job = world.interactive.job
            failed = []
            observed = []

            def move(unit, target, **kwargs):
                if target == "running" and not failed:
                    failed.append(True)
                    raise MemoryError("after Console start, before ledger transition")
                return original_move(unit, target, **kwargs)

            def job(job_id):
                if runner._resource_retry_at is not None:
                    observed.append(job_id)
                return original_job(job_id)

            with (
                patch.object(runner, "_move", side_effect=move),
                patch.object(world.interactive, "job", side_effect=job),
            ):
                runner.run(until_idle=True, max_iterations=2000)
            self.assertTrue(failed)
            self.assertTrue(observed)
            self.assertEqual(book.unit("u1")["state"], "done")
            self.assertEqual(book.unit("u1")["failures"], 0)
            self.assertEqual(world.interactive.console_starts.count(("u1", "run")), 1)

    def check_old_runner(self, version):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.sqlite"
            old = sqlite3.connect(path)
            old.executescript(ledger.SCHEMA.replace("'resource', ", ""))
            old.execute("INSERT INTO meta VALUES('schema_version',?)", (str(version),))
            old.execute("UPDATE runner SET pid=1234 WHERE id=1")
            old.commit()
            old.close()
            with ledger.Ledger(path, durable=False) as book:
                self.assertEqual(book.runner()["pid"], 1234)
                book.pause("resource", "test", "2026-12-06T00:00:00+00:00")
                self.assertEqual(book.runner()["pause_kind"], "resource")
                self.assertEqual(
                    book.connection.execute("PRAGMA foreign_key_check").fetchall(), []
                )
