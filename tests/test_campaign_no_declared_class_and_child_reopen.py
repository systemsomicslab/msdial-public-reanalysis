"""Two gaps of a plan from triage files, found by the test plan of 2026-12-28.

A UNIT WHOSE SELECTION KEEPS NO DECLARED SAMPLE. ST001882's approved Class names 49 samples measured in MS1 only; its
selection keeps the pooled DDA runs no Catalog row names. Nothing is left to compare, so the unit is planned with every
file in the one Class All, the summary says so in words, and the approval's digest covers it. A contrast that loses one
side while another stays is still refused. The Catalog is not asked to save anything: the campaign's own handoff copy
carries the Class, ratified under the approval.

REOPENING ONE CHILD. A child of a triaged unit (<unit_id>-<child_key>) that ended done is planned again by its own key,
into a workspace of its own; its siblings are planned as they would be without it.

Synthetic names and the public accession names of the eval fixtures only. Nothing is downloaded and no Console runs.
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS))
import campaign_fakes  # noqa: E402  (puts scripts/ on the path)
import test_campaign_contract as contract  # noqa: E402  (puts Interactive and the Catalog on the path)
import test_campaign_curated_selection as base  # noqa: E402
import triage_eval as te  # noqa: E402
from campaign import curated, plan, policy, ports  # noqa: E402

ACCESSION, UNITS = base.ACCESSION, base.UNITS
PURPOSE = "annotation"
FIELD = "Factor Value[Treatment]"


def declared(unit_id: str, labels: dict[str, str]) -> dict:
    return {"kind": "proposal", "proposal_id": f"catalog-{unit_id}", "selected_fields": [FIELD],
            "assignment_count": len(labels), "reason": "declared", "assignments": [[key, value] for key, value in labels.items()]}


class _Plan(base._Root):
    def setUp(self) -> None:
        super().setUp()
        self.database = self.root / "catalog" / "catalog.sqlite"
        self.database.parent.mkdir()
        base.build_catalog(self.database)

    def manifest(self, triage_dir: Path, decisions: dict | None = None, **options: object) -> dict:
        catalog = ports.read_only_catalog(self.database)
        try:
            return plan.build_manifest(
                catalog, pool="declared", campaign_id=str(options.pop("campaign_id", "again")), analysis_purpose=PURPOSE,
                workspace_root=self.workspace_root, raw_retention_policy="keep",
                pins={"catalog": {"version": "0.6.1"}, "libraries": [], "interactive": {"version": "0.5.90"}},
                profile=None, campaign_policy=policy.CampaignPolicy(),
                class_decision=lambda unit: (decisions or {}).get(unit) or ports.decide_class(catalog, unit, PURPOSE),
                catalog_database=str(self.database), triage_dir=triage_dir, **options)
        finally:
            catalog.close()


@unittest.skipUnless(contract.AVAILABLE, "the Interactive and Catalog checkouts are not where this test looks")
class PlanWithoutADeclaredSampleTests(_Plan):
    def labels(self, unit: str, kept: str) -> dict[str, str]:
        """A Class naming two groups of samples the triage of `unit` leaves out, its kept samples all in `kept`."""
        return {**{str(row["sample_id"]): kept for row in te.build_good(ACCESSION)[unit]["rows"]},
                "left-out-1": "Treated", "left-out-2": "Control", "left-out-3": "Control"}

    def test_a_selection_that_keeps_no_declared_sample_is_planned_as_one_class_and_says_so(self) -> None:
        unit = UNITS[0]
        labels = self.labels(unit, "QC")
        manifest = self.manifest(base.write_triage(self.root), {unit: declared(unit, labels)})
        self.assertEqual([item for item in manifest["exclusions"] if item["unit_id"] == unit], [])
        planned = {item["unit_key"]: item for item in manifest["units"]}
        mine = planned[unit]
        block = mine["class_from_selection"]
        self.assertEqual((mine["class_kind"], mine["class_fields"]), ("abstention", []))
        self.assertEqual(mine["approved_class_digest"], block["proposal_id"])
        self.assertNotEqual(mine["approved_class_digest"], f"catalog-{unit}")
        self.assertEqual((block["class_label"], block["reason"]), ("All", "no_declared_class_in_selection"))
        self.assertEqual(block["catalog_class"]["proposal_id"], f"catalog-{unit}")
        self.assertEqual(block["selection_sha256"], mine["curated_selection"]["selection_sha256"])
        self.assertNotIn("class_from_selection", planned[UNITS[1]], "a unit whose Class is the Catalog's says nothing new")
        self.assertEqual(manifest["totals"]["class_kinds"], {"abstention": len(planned)})
        # The person who approves reads it in words, and the digest covers it.
        text = plan.summary_text(manifest, "sha256:" + "0" * 64)
        said = next(line for line in text.splitlines() if "NO DECLARED SAMPLE LEFT, NO CONTRAST" in line)
        for word in ("Control, Treated", "names 3 sample(s)", "keeps none of them", "every file is in the one Class All", FIELD):
            self.assertIn(word, said)
        self.assertNotIn("LOST CLASSES", text)
        digest = plan.digest_of(plan.canonical_bytes(manifest))
        changed = json.loads(json.dumps(manifest))
        next(item for item in changed["units"] if item["unit_key"] == unit)["class_from_selection"]["class_label"] = "Other"
        self.assertNotEqual(digest, plan.digest_of(plan.canonical_bytes(changed)))
        # What the runner acts on is in the approval's own events and rows.
        events = {(kind, key): detail for kind, detail, key in plan.decision_events(
            manifest, digest, {"approval_id": "A1", "approved_by": "P", "covers": ["1", "3"]})}
        self.assertEqual(events[("triage_validated", unit)]["class_from_selection"], block)
        self.assertNotIn("class_from_selection", events[("triage_validated", UNITS[1])])
        row = next(item for item in plan.ledger_rows(manifest)[0] if item["unit_key"] == unit)
        self.assertEqual((row["approved_class_digest"], row["class_kind"]), (block["proposal_id"], "abstention"))

    def test_a_contrast_that_loses_one_side_and_keeps_another_is_still_refused(self) -> None:
        unit = UNITS[0]
        manifest = self.manifest(base.write_triage(self.root), {unit: declared(unit, self.labels(unit, "Treated"))})
        reasons = {item["unit_id"]: item for item in manifest["exclusions"]}
        self.assertEqual(reasons[unit]["reason"], curated.CLASS_CONTRAST_LOST)
        self.assertIn("Control", reasons[unit]["detail"])

    def test_only_a_proposal_with_nothing_left_at_all_counts(self) -> None:
        def on_rows(kind: str, before: dict, after: dict) -> dict:
            return {"evaluated": True, "kind": kind, "counts_before": before, "counts_after": after}

        two = {"Treated": 3, "Control": 3, "QC": 2, "Blank": 1}
        for after in ({}, {"QC": 2}, {"Blank": 1}, {"QC": 2, "Blank": 1}):
            self.assertTrue(curated.keeps_no_declared_class(on_rows("proposal", two, after)), after)
        self.assertFalse(curated.keeps_no_declared_class(on_rows("proposal", two, {"Control": 1})))
        self.assertFalse(curated.keeps_no_declared_class(on_rows("abstention", {"All": 9}, {})), "the Catalog's own")
        self.assertFalse(curated.keeps_no_declared_class(on_rows("proposal", {"QC": 9}, {})), "named no sample")
        self.assertFalse(curated.keeps_no_declared_class({"evaluated": False}))

    def test_the_id_holds_what_the_decision_rests_on(self) -> None:
        values = {"unit_id": "u", "purpose": "p", "catalog_proposal_id": "c", "selection_sha256": "s"}
        first = curated.class_from_selection_id(**values)
        self.assertEqual(first, curated.class_from_selection_id(**values))
        self.assertEqual(len({first, *(curated.class_from_selection_id(**{**values, key: "other"}) for key in values)}), 5)


def without_a_class(unit: dict) -> dict:
    """What the plan adds to a manifest's unit whose selection keeps no declared sample (plan._curated_units)."""
    block = curated.class_from_selection(
        unit_id=unit["unit_id"], purpose="annotation of every experimental spectrum",
        decision={"proposal_id": campaign_fakes.World.class_digest(unit["unit_id"]), "selected_fields": [FIELD]},
        on_rows={"counts_before": {"Treated": 3, "Control": 3}, "counts_after": {}},
        selection={**unit["curated_selection"], "rows_kept": 0, "members_added": 2})
    return {"approved_class_digest": block["proposal_id"], "class_kind": "abstention", "class_from_selection": block}


class RunWithoutADeclaredSampleTests(base._Root):
    def world(self) -> campaign_fakes.World:
        triaged = {unit: campaign_fakes.catalog_shaped_handoff(
            self.root / "catalog-data" / "handoffs", unit, None,
            [{"sample_id": f"{unit}-{name}", "raw_file": name} for name in ("S1", "S2")], None) for unit in ("u1", "u2")}
        world = base.curated_world(self.root, {"u1": {"triaged_handoff": triaged["u1"], "planned": without_a_class},
                                               "u2": {"triaged_handoff": triaged["u2"]}})
        world.catalog.catalog_shaped = True
        return world

    def test_the_copy_carries_the_approved_class_and_the_catalog_saves_none(self) -> None:
        world = self.world()
        world.run()
        unit = base.unit_row(world, "u1")
        self.assertEqual(unit["state"], "done", unit["terminal_detail"])
        approved = unit["approved_class_digest"]
        self.assertTrue(approved.startswith("selection-"))
        self.assertEqual((unit["class_kind"], unit["class_proposal_id"]), ("abstention", None))
        self.assertEqual([item["unit_id"] for item in world.catalog.saved], ["u2"], "the Catalog is asked to save nothing")
        folder = world.directory / "handoffs" / "u1"
        kept, copy = (json.loads((folder / name).read_text(encoding="utf-8")) for name in ("handoff.original.json", "handoff.json"))
        self.assertIsNone(kept["class_proposal"])
        self.assertEqual(kept["blocking_reasons"], ["class_proposal:missing"])
        proposal = copy["class_proposal"]
        self.assertEqual((proposal["proposal_id"], proposal["status"], proposal["unit_id"]), (approved, "accepted", "u1"))
        self.assertEqual({item["class_label"] for item in proposal["assignments"]}, {"All"})
        self.assertEqual([item["sample_id"] for item in proposal["assignments"]], ["u1-S1", "u1-S2"])
        self.assertEqual(proposal["contrast_definition"]["reason"], "no_declared_class_in_selection")
        self.assertEqual(proposal["ratified_by"], world.approval["approval_id"])
        self.assertEqual(proposal["ratification"]["proposal_id"], approved)
        # The readiness the Catalog gives a handoff with a saved Class, and every other value as the Catalog wrote it.
        self.assertEqual((copy["blocking_reasons"], copy["ready_for_download_planning"], copy["next_action"]),
                         ([], True, campaign_fakes.CATALOG_NEXT_ACTIONS["ready"]))
        self.assertEqual(curated.handoff_differing_keys(kept, copy)[0], [])
        checked = [item["detail"] for item in base.events(world, "triage_checked") if item["unit_key"] == "u1"][0]
        self.assertEqual((checked["verdict"], checked["class_binding"]["bound"]), ("pass", True))
        # The Catalog's run names no Class proposal it does not hold, and says why.
        run = next(item for item in world.catalog.runs.values() if item["unit_id"] == "u1")
        self.assertEqual(run["class_proposal_id"], "")
        self.assertEqual(run["provenance"]["class_from_selection"]["reason"], "no_declared_class_in_selection")
        other = next(item for item in world.catalog.runs.values() if item["unit_id"] == "u2")
        self.assertNotIn("class_from_selection", other["provenance"])

    def test_a_catalog_class_other_than_the_one_the_plan_read_stops_the_unit(self) -> None:
        world = self.world()
        world.catalog.drift.add("u1")
        world.run()
        unit = base.unit_row(world, "u1")
        self.assertEqual((unit["state"], unit["terminal_reason"]), ("stopped_policy_drift", "class_digest_changed"))
        self.assertNotIn("u1", world.interactive.download_starts)

    def test_a_technical_blocker_stays_and_a_class_is_never_replaced(self) -> None:
        proposal = {"proposal_id": "selection-x"}
        copy = curated.handoff_with_class({"class_proposal": None, "next_action": "resolve", "blocking_reasons": [
            "technical_metadata:acquisition_mode", "class_proposal:missing"], "ready_for_download_planning": False}, proposal)
        self.assertEqual((copy["blocking_reasons"], copy["ready_for_download_planning"], copy["next_action"]),
                         (["technical_metadata:acquisition_mode"], False, "resolve"))
        with self.assertRaises(ValueError):
            curated.handoff_with_class({"class_proposal": {"proposal_id": "saved"}}, proposal)


@unittest.skipUnless(contract.AVAILABLE, "the Interactive and Catalog checkouts are not where this test looks")
class ReopenOneChildTests(_Plan):
    def children(self, states: dict[str, str], *, made_by: str = "test-campaign") -> Path:
        """A triage whose first unit has children a and b, which a revoked campaign left in `states`."""
        docs = te.build_good(ACCESSION)
        triage = docs[UNITS[0]]
        members = [row["member_path"] for row in triage["rows"] if row.get("member_path")]
        middle, technical = len(members) // 2, triage["unit_technical"]
        triage["children"] = [{"child_key": key, "ion_mode": technical["ion_mode"], "acquisition_mode": technical["acquisition_mode"],
                               "member_paths": paths} for key, paths in (("a", members[:middle]), ("b", members[middle:]))]
        world = campaign_fakes.World(self.root, [f"{UNITS[0]}-{key}" for key in states])
        with world.open() as book:
            for key, state in states.items():
                book.connection.execute("UPDATE unit SET state=?, terminal_reason='outputs_produced' WHERE unit_key=?", (state, f"{UNITS[0]}-{key}"))
            book.revoke("approval-1", "Synthetic Tester", "synthetic replan", "2026-12-15T00:00:00+00:00")
        for key in states:
            folder = self.workspace_root / "metabolomics_workbench" / ACCESSION / f"{UNITS[0]}-{key}" / "provenance"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "campaign-authorization.json").write_text(json.dumps(
                {"schema": plan.AUTHORIZATION_SCHEMA, "campaign_id": made_by}), encoding="utf-8")
        return base.write_triage(self.root, docs)

    def reopen(self, *keys: str) -> dict:
        (self.root / "why.md").write_text("The run left the added members out.", encoding="utf-8")
        listing = self.root / "reopen.tsv"
        listing.write_text("unit_key\treason_code\tevidence_path\n" + "".join(f"{key}\tadded_members_not_run\twhy.md\n" for key in keys),
                           encoding="utf-8")
        return curated.read_reopen(listing)

    def test_a_done_child_is_planned_again_alone_beside_its_first_run(self) -> None:
        a, b = f"{UNITS[0]}-a", f"{UNITS[0]}-b"
        triage = self.children({"a": "done", "b": "excluded"})
        replan = plan.replan_states(self.workspace_root, ["test-campaign"])
        plain = self.manifest(triage, replan=replan)
        manifest = self.manifest(triage, replan=replan, reopen=self.reopen(a))
        units = {item["unit_key"]: item for item in manifest["units"]}
        self.assertEqual(units[a]["workspace_name"], f"{a}@again")
        self.assertEqual({key: units[a]["reopened_from"][key] for key in ("campaign_id", "state", "reason_code")},
                         {"campaign_id": "test-campaign", "state": "done", "reason_code": "added_members_not_run"})
        # The sibling is planned as it is without the reopen: in its own workspace, and reopened by nobody.
        before = {item["unit_key"]: item for item in plain["units"]}
        self.assertNotIn(a, before)
        self.assertEqual({key: value for key, value in units[b].items() if key != "order_index"},
                         {key: value for key, value in before[b].items() if key != "order_index"})
        self.assertNotIn("reopened_from", units[b])
        self.assertEqual([item["unit_key"] for item in manifest["reopened"]], [a])
        self.assertFalse([item for item in manifest["exclusions"] if item.get("unit_key") == a])
        self.assertIn(f"REOPENED {a}", plan.summary_text(manifest, "sha256:" + "0" * 64))
        events = {key: detail for kind, detail, key in plan.decision_events(
            manifest, "sha256:" + "1" * 64, {"approval_id": "A1", "approved_by": "P", "covers": ["1"]}) if kind == "unit_reopened"}
        self.assertEqual(events[a]["workspaces"], [f"{a}@again"])

    def test_the_other_done_child_stays_done(self) -> None:
        a, b = f"{UNITS[0]}-a", f"{UNITS[0]}-b"
        triage = self.children({"a": "done", "b": "done"})
        replan = plan.replan_states(self.workspace_root, ["test-campaign"])
        manifest = self.manifest(triage, replan=replan, reopen=self.reopen(a))
        self.assertIn(a, {item["unit_key"] for item in manifest["units"]})
        self.assertEqual([item["reason"] for item in manifest["exclusions"] if item.get("unit_key") == b], ["campaign_workspace"])
        # The unit's own key reopens nothing here: no campaign ended the unit itself done, only its children.
        with self.assertRaises(plan.PlanError):
            self.manifest(triage, replan=replan, reopen=self.reopen(UNITS[0]))

    def test_a_child_with_a_job_running_or_made_by_another_campaign_is_left_out(self) -> None:
        a = f"{UNITS[0]}-a"
        triage = self.children({"a": "done", "b": "excluded"})
        replan = plan.replan_states(self.workspace_root, ["test-campaign"])
        manifest = self.manifest(triage, replan={**replan, "later": {a: "running"}}, reopen=self.reopen(a))
        self.assertNotIn(a, {item["unit_key"] for item in manifest["units"]})
        left = next(item for item in manifest["exclusions"] if item.get("unit_key") == a)
        self.assertIn("campaign later, where the unit is running", left["detail"])
        self.assertEqual(manifest["reopened"], [], "what is not planned is not said to be reopened")
        folder = self.workspace_root / "metabolomics_workbench" / ACCESSION / a / "provenance" / "campaign-authorization.json"
        folder.write_text(json.dumps({"schema": plan.AUTHORIZATION_SCHEMA, "campaign_id": "not-named"}), encoding="utf-8")
        manifest = self.manifest(triage, replan=replan, reopen=self.reopen(a))
        self.assertNotIn(a, {item["unit_key"] for item in manifest["units"]})
        self.assertIn("not-named", next(item for item in manifest["exclusions"] if item.get("unit_key") == a)["detail"])

    def test_a_child_the_triage_does_not_make_is_refused(self) -> None:
        triage = self.children({"a": "done", "c": "done"})
        replan = plan.replan_states(self.workspace_root, ["test-campaign"])
        with self.assertRaisesRegex(plan.PlanError, "children the triage of their unit does not make"):
            self.manifest(triage, replan=replan, reopen=self.reopen(f"{UNITS[0]}-c"))
        with self.assertRaisesRegex(plan.PlanError, "units this plan does not select"):
            self.manifest(triage, replan={"test-campaign": {"elsewhere-a": "done"}}, reopen=self.reopen("elsewhere-a"))

    def test_the_longest_unit_id_that_fits_is_the_childs_unit(self) -> None:
        self.assertEqual(plan.reopened_children({"u-1-a": {}, "u-1": {}, "u-": {}, "x": {}}, ["u", "u-1"]),
                         ({"u-1-a": "u-1"}, ["u-", "x"]))


if __name__ == "__main__":
    unittest.main()
