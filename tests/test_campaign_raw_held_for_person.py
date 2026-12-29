"""Raw data kept for a person after a curated_selection_content_mismatch (Interactive 0.5.88).

Interactive refuses a unit where a kept member of the download is not the file its listing was approved with. The
deposit changed after the triage, so the remedy is a new triage from the very files that were just downloaded. A
campaign that deletes the raw data of failed units must keep these until an operator releases them: in the unit's
raw tree, and in the accession's download store, which holds them where the lease stops before it links them. Every
unit, archive and byte count here is invented; nothing downloads a byte or starts a Console.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import campaign_fakes as fakes  # noqa: E402
import test_campaign_curated_selection as cs  # noqa: E402
from campaign import ledger, machine, policy  # noqa: E402

GROUP = "group-shared"
URL = f"https://repository.example/download/{GROUP}.tar"
CODE = "curated_selection_content_mismatch"
MISMATCH = ["content_mismatch"]


class PolicyTests(unittest.TestCase):
    def test_the_refusal_is_final(self) -> None:
        self.assertIn(CODE, policy.NOT_RETRYABLE_REFUSALS)
        self.assertEqual(policy.not_retryable({"failure": {"reason_code": CODE, "retryable": False}}),
                         {"reason_code": CODE, "retryable": False, "source": "lease"})

    def test_only_this_refusal_keeps_the_raw_data(self) -> None:
        self.assertEqual(set(policy.RAW_HELD_REFUSALS), {CODE})
        self.assertTrue(set(policy.RAW_HELD_REFUSALS) <= policy.NOT_RETRYABLE_REFUSALS)

    def test_the_hold_is_read_from_the_raw_data_record(self) -> None:
        said = policy.raw_held_detail(CODE)
        self.assertEqual(policy.raw_held_for_person({"raw_disposition": "held", "raw_detail": said}), CODE)
        # Once released or downloaded anew the record says something else, and raw data held for any other cause never did.
        self.assertEqual(policy.raw_held_for_person({"raw_disposition": "discarded", "raw_detail": f"held, then {said}"}), "")
        self.assertEqual(policy.raw_held_for_person({"raw_disposition": "present", "raw_detail": said}), "")
        self.assertEqual(policy.raw_held_for_person({"raw_disposition": "held", "raw_detail": "not deleted (mztab_output_exists)"}), "")
        self.assertEqual(policy.raw_held_for_person({"raw_disposition": "held", "raw_detail": None}), "")


class RawHeldForPersonTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def world(self, units=("u1", "u2"), shared=(), **options) -> fakes.World:
        groups = {GROUP: list(shared)} if shared else {}
        world = fakes.World(Path(self.directory.name), list(units), download_groups=groups, **options)
        world.scripts["u1"] = fakes.UnitScript(downloads=list(MISMATCH))
        return world

    def finish(self, world: fakes.World) -> ledger.Ledger:
        world.run()
        book = world.open()
        self.addCleanup(book.close)
        return book

    @staticmethod
    def called(world: fakes.World, name: str, unit: str = "u1") -> list[dict]:
        return [arguments for called, arguments in world.interactive.calls
                if called == name and arguments.get("unit_id") == unit]

    @staticmethod
    def raw_file(book: ledger.Ledger, unit: str = "u1") -> Path:
        return Path(book.unit(unit)["workspace"]) / "raw" / "data" / "S1.mzML.part"

    @staticmethod
    def request(world: fakes.World, book: ledger.Ledger, action: str, unit: str = "u1") -> str:
        """What a runner did with an operator's request."""
        runner = world.runner(book)
        book.add_request(action, unit, "triaged again from the held files", "Test Person", runner.stamp())
        runner.iterate()
        return book.connection.execute("SELECT handled_detail FROM request ORDER BY request_id DESC").fetchone()[0]

    def test_the_raw_data_are_held_and_not_deleted(self) -> None:
        world = self.world()
        book = self.finish(world)
        unit = book.unit("u1")
        self.assertEqual((unit["state"], unit["terminal_reason"], unit["failures"]), ("failed", policy.ATTRIBUTION_REFUSED, 0))
        self.assertEqual(json.loads(unit["terminal_detail"])["reason_code"], CODE)
        self.assertEqual(unit["raw_disposition"], "held")
        self.assertIn(CODE, unit["raw_detail"])
        self.assertTrue(self.raw_file(book).is_file())
        self.assertEqual(self.called(world, "discard"), [])
        self.assertNotIn("5", [row["boundary"] for row in book.transitions("u1")])
        self.assertEqual(world.interactive.download_starts.count("u1"), 1)
        self.assertEqual(book.unit("u2")["state"], "done", "the other units go on")
        record = json.loads((Path(unit["workspace"]) / "campaign-record.json").read_text(encoding="utf-8"))
        self.assertEqual((record["raw_disposition"], record["raw_detail"]), ("held", unit["raw_detail"]))

    def test_status_says_why_they_are_held(self) -> None:
        book = self.finish(self.world())
        held = machine.summary(book)["raw_held"]
        self.assertEqual((held["units"], held["unit_keys"], held["downloaded_bytes"]), (1, ["u1"], 1000))
        person = held["for_a_person"]
        self.assertEqual((person["units"], person["unit_keys"], person["reasons"]), (1, ["u1"], {CODE: 1}))
        self.assertIn("triage", person["warning"])
        self.assertIn("release-held", person["warning"])
        row = machine.unit_status(book.unit("u1"))
        warning = [item for item in row["warnings"] if CODE in item]
        self.assertEqual(len(warning), 1)
        self.assertIn("release-held", warning[0])
        document, tsv = machine.export_status(book)
        self.assertIn(warning[0], next(item for item in document["units"] if item["unit_key"] == "u1")["warnings"])
        self.assertIn(CODE, next(line for line in tsv.splitlines() if "u1" in line.split("\t")))
        self.assertEqual(machine.unit_status(book.unit("u2"))["warnings"], [])

    def test_raw_data_held_for_another_cause_say_nothing_of_a_person(self) -> None:
        world = self.world(("u1",))
        world.scripts["u1"] = fakes.UnitScript(runs=["invalid"] * 3)
        book = self.finish(world)
        self.assertEqual(book.unit("u1")["raw_disposition"], "held")
        held = machine.summary(book)["raw_held"]
        self.assertEqual((held["units"], held["for_a_person"]), (1, {"units": 0, "unit_keys": [], "reasons": {}, "warning": None}))
        self.assertEqual(machine.unit_status(book.unit("u1"))["warnings"], [])

    def test_no_runner_start_and_no_periodic_recheck_deletes_them(self) -> None:
        world = self.world(policy_values={"held_recheck_seconds": 3600.0})
        self.finish(world)
        world.clock.sleep(30 * 86400)
        world.run()
        with world.open() as book:
            world.runner(book).run(max_iterations=200)
            self.assertEqual(book.unit("u1")["raw_disposition"], "held")
            self.assertTrue(self.raw_file(book).is_file())
            # Nothing is left to do, so the hourly task starts no backend for it until somebody asks.
            self.assertEqual(machine.remaining_work(book), [])
            book.add_request("release_held", "u1", "why", "Test Person", world.runner(book).stamp())
            self.assertEqual(len(machine.remaining_work(book)), 1)
        self.assertEqual(self.called(world, "discard"), [])

    def test_the_operator_releases_them(self) -> None:
        world = self.world()
        book = self.finish(world)
        self.assertTrue(self.request(world, book, "release_held").startswith("released (discarded)"))
        unit = book.unit("u1")
        self.assertEqual((unit["state"], unit["terminal_reason"], unit["raw_disposition"]),
                         ("failed", policy.ATTRIBUTION_REFUSED, "discarded"))
        self.assertFalse(self.raw_file(book).exists())
        self.assertEqual([row["boundary"] for row in book.transitions("u1")][-1], "5")
        self.assertEqual(machine.unit_status(unit)["warnings"], [])
        self.assertEqual(machine.summary(book)["raw_held"]["for_a_person"]["units"], 0)

    def test_a_release_interactive_refuses_leaves_them_held_for_the_person(self) -> None:
        world = self.world()
        book = self.finish(world)
        with mock.patch.object(world.interactive, "discard_blockers", lambda manifest: ["finalisation_held"]):
            self.assertTrue(self.request(world, book, "release_held").startswith("still held"))
        self.assertEqual(policy.raw_held_for_person(book.unit("u1")), CODE)
        self.assertTrue(self.raw_file(book).is_file())

    def test_the_download_store_keeps_the_object_until_the_release(self) -> None:
        """The lease stops before it links the store's files into the unit: the archive is in the store alone, and the
        unit's own claim is all that keeps it there."""
        world = self.world(shared=("u1", "u2"))
        book = self.finish(world)
        self.assertEqual(book.unit("u2")["state"], "done", "its cleanup released its own claim")
        self.assertEqual((sorted(world.interactive.objects), world.interactive.collected), ([URL], []))
        self.assertEqual(world.interactive.claims[(URL, "u1")]["state"], "pending")
        self.assertEqual(self.called(world, "release_claims"), [])
        self.assertTrue(self.request(world, book, "release_held").startswith("released (discarded)"))
        self.assertEqual((sorted(world.interactive.objects), world.interactive.collected), ([], [URL]))
        self.assertEqual([(item["reason"], bool(item["authorization_path"])) for item in self.called(world, "release_claims")],
                         [("failed_terminal", True)])

    def test_a_retry_that_stops_before_its_download_keeps_them(self) -> None:
        """The person triages the unit again in place, and the approval still names the old triage: the retried unit stops
        before any byte. Neither that end nor the next recheck may take the files the new triage was made from."""
        world = self.world(shared=("u1", "u2"))
        book = self.finish(world)
        world.catalog.drift = {"u1"}
        self.request(world, book, "retry")
        world.runner(book).run(until_idle=True, max_iterations=300)
        unit = book.unit("u1")
        self.assertEqual((unit["state"], unit["terminal_reason"]), ("stopped_policy_drift", "class_digest_changed"))
        world.run()
        self.assertEqual(policy.raw_held_for_person(book.unit("u1")), CODE)
        self.assertTrue(self.raw_file(book).is_file())
        self.assertEqual(sorted(world.interactive.objects), [URL])
        self.assertEqual(self.called(world, "discard"), [])

    def test_a_retry_whose_download_agrees_runs_the_unit(self) -> None:
        world = self.world()
        world.scripts["u1"] = fakes.UnitScript(downloads=["content_mismatch", "ok"])
        book = self.finish(world)
        self.request(world, book, "retry")
        world.run()
        unit = book.unit("u1")
        self.assertEqual((unit["state"], unit["raw_disposition"]), ("done", "released"))
        self.assertEqual(machine.summary(book)["raw_held"]["units"], 0)

    def test_an_operators_skip_of_the_retried_unit_deletes_them(self) -> None:
        world = self.world(("u1",))
        world.scripts["u1"] = fakes.UnitScript(downloads=["content_mismatch", "fail", "fail"])
        book = self.finish(world)
        runner = world.runner(book)
        book.add_request("retry", "u1", "again", "Test Person", runner.stamp())
        for _ in range(200):
            runner.iterate()
            if book.unit("u1")["state"] == "waiting_retry":
                break
            world.clock.sleep(30)
        self.assertEqual(self.request(world, book, "skip"), "skipped")
        world.run()
        unit = book.unit("u1")
        self.assertEqual((unit["state"], unit["raw_disposition"]), ("skipped", "discarded"))

    def test_a_campaign_that_keeps_raw_data_keeps_them_and_their_claim(self) -> None:
        world = self.world(shared=("u1", "u2"), retention="keep", covers=("1", "3", "4", "split"))
        book = self.finish(world)
        self.assertEqual(book.unit("u1")["raw_disposition"], "kept")
        self.assertEqual(sorted(world.interactive.objects), [URL])
        self.assertEqual(world.interactive.claims[(URL, "u1")]["state"], "pending")

    def test_every_other_refusal_after_the_fetch_still_deletes(self) -> None:
        world = self.world(shared=("u1", "u2"))
        world.scripts["u1"] = fakes.UnitScript(downloads=["coverage_refused"])
        book = self.finish(world)
        unit = book.unit("u1")
        self.assertEqual((unit["state"], unit["raw_disposition"]), ("failed", "discarded"))
        self.assertEqual(world.interactive.collected, [URL])

    def test_a_curated_unit_is_held_the_same_way(self) -> None:
        world = cs.curated_world(Path(self.directory.name), {"u1": {}})
        world.scripts["u1"] = fakes.UnitScript(downloads=list(MISMATCH))
        book = self.finish(world)
        self.assertEqual(policy.raw_held_for_person(book.unit("u1")), CODE)
        refusal = [json.loads(row["detail_json"]) for row in book.events("terminal_refusal")]
        self.assertEqual([item["reason_code"] for item in refusal], [CODE])


if __name__ == "__main__":
    unittest.main()
