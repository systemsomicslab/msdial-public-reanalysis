"""Two gaps of a plan from triage files, found by the test plan of 2026-12-28.

A UNIT WHOSE SELECTION KEEPS NO DECLARED SAMPLE. ST001882's approved Class names 49 samples measured in MS1 only; its
selection keeps the pooled DDA runs no Catalog row names. Nothing is left to compare, so the unit is planned with every
file in the one Class All, the summary says so in words, and the approval's digest covers it. A contrast that loses one
side while another stays is still refused, and so is a selection that keeps files of samples under another name: a row
the Class does not know, a row or an added member of role sample, or an added member a declared sample's row names. The
Catalog is not asked to save anything: the campaign's own handoff copy carries the Class, ratified under the approval.

REOPENING ONE CHILD. A child of a triaged unit (<unit_id>-<child_key>) that ended done is planned again by its own key,
into a workspace of its own; its siblings are planned as they would be without it. A key that is not planned again is
named with the reason, and no run is planned, or split, into the workspace of another.

Synthetic names and the public accession names of the eval fixtures only. Nothing is downloaded and no Console runs.
"""

from __future__ import annotations

import json
import sqlite3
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
    LEFT_OUT = {"left-out-1": "Treated", "left-out-2": "Control", "left-out-3": "Control"}

    def labels(self, unit: str, kept: str) -> dict[str, str]:
        """A Class naming two groups of samples the triage of `unit` leaves out, its kept samples all in `kept`."""
        return {**{str(row["sample_id"]): kept for row in te.build_good(ACCESSION)[unit]["rows"]}, **self.LEFT_OUT}

    def kept_as(self, unit: str, role: str) -> dict:
        """The study's triage files, every row `unit` keeps in one role."""
        docs = te.build_good(ACCESSION)
        for row in docs[unit]["rows"]:
            row["role"] = role
        return docs

    def members_only(self, unit: str, roles: dict[str, str], *, rows: int = 0) -> Path:
        """A triage of `unit` that keeps `rows` of its rows and adds the archive members `roles` names, in their roles;
        a member of another name than the study's files is put into the archive listing."""
        docs = te.build_good(ACCESSION)
        triage = docs[unit]
        like = triage["rows"][0]
        folder, archive = like["member_path"].rsplit("/", 1)[0], like["archive"]
        listed = {f"{folder}/{name}": role for name, role in roles.items()}
        ms1 = {"reason": "other", "belongs_to_unit": None, "detail": "Measured in MS1 only."}
        left_out = {row["row_index"]: row["member_path"] for row in triage["rows"][rows:] if row["member_path"] not in listed}
        for row in triage["rows"][rows:]:
            triage["excluded_rows"].append({**{key: row[key] for key in ("row_index", "sample_id", "raw_file", "member_path")}, **ms1})
        for other in docs.values():
            for row in other["excluded_rows"]:
                if other is not triage and row["row_index"] in left_out:
                    row.update(ms1, member_path=left_out[row["row_index"]])
        triage["rows"] = triage["rows"][:rows]
        triage["added_members"] = [{**{key: value for key, value in like.items() if key not in ("row_index", "sample_id", "raw_file")},
                                    "member_path": path, "role": role} for path, role in listed.items()]
        triage["excluded_members"] = [item for item in triage.get("excluded_members") or [] if item["member_path"] not in listed]
        root = base.write_triage(self.root, docs)
        listing = root / ACCESSION / "inputs" / "archive-members.tsv"
        text = listing.read_text(encoding="utf-8")
        listing.write_text(text.rstrip("\n") + "\n" + "".join(f"{archive}\t{path}\t1000\t0000ABCD\n" for path in listed if path not in text),
                           encoding="utf-8")
        return root

    def left_out(self, manifest: dict, unit: str) -> dict:
        self.assertNotIn(unit, {item["unit_id"] for item in manifest["units"]})
        return next(item for item in manifest["exclusions"] if item["unit_id"] == unit)

    def test_a_selection_that_keeps_no_declared_sample_is_planned_as_one_class_and_says_so(self) -> None:
        unit = UNITS[0]
        labels = self.labels(unit, "QC")
        manifest = self.manifest(base.write_triage(self.root, self.kept_as(unit, "qc")), {unit: declared(unit, labels)})
        self.assertEqual([item for item in manifest["exclusions"] if item["unit_id"] == unit], [])
        planned = {item["unit_key"]: item for item in manifest["units"]}
        mine = planned[unit]
        block = mine["class_from_selection"]
        rows = mine["curated_selection"]["rows_kept"]
        self.assertEqual((mine["class_kind"], mine["class_fields"]), ("abstention", []))
        self.assertEqual(mine["approved_class_digest"], block["proposal_id"])
        self.assertNotEqual(mine["approved_class_digest"], f"catalog-{unit}")
        self.assertEqual((block["class_label"], block["reason"]), ("All", "no_declared_class_in_selection"))
        self.assertEqual(block["catalog_class"]["proposal_id"], f"catalog-{unit}")
        self.assertEqual(block["catalog_class"]["unassigned_kept_rows"], 0)
        self.assertEqual(block["files"], {"rows_by_role": {"qc": rows}, "members_by_role": {}, "rows_unknown_to_the_class": 0,
                                          "members_of_declared_samples": 0})
        self.assertEqual(block["selection_sha256"], mine["curated_selection"]["selection_sha256"])
        self.assertNotIn("class_from_selection", planned[UNITS[1]], "a unit whose Class is the Catalog's says nothing new")
        self.assertEqual(manifest["totals"]["class_kinds"], {"abstention": len(planned)})
        # The person who approves reads it in words, and the digest covers it.
        text = plan.summary_text(manifest, "sha256:" + "0" * 64)
        said = next(line for line in text.splitlines() if "NO DECLARED SAMPLE LEFT, NO CONTRAST" in line)
        for word in ("Control, Treated", "names 3 sample(s)", "keeps none of them", "every file is in the one Class All", FIELD,
                     f"{rows} Catalog row(s) of no such Class (qc {rows})"):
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

    def test_added_pools_alone_are_planned_and_their_roles_are_said(self) -> None:
        unit = UNITS[0]
        manifest = self.manifest(self.members_only(unit, {"Pool_DDA_01.raw": "qc", "Pool_DDA_02.raw": "qc", "Solvent_1.raw": "blank"}),
                                 {unit: declared(unit, self.labels(unit, "Treated"))})
        mine = next(item for item in manifest["units"] if item["unit_id"] == unit)
        self.assertEqual(mine["class_from_selection"]["files"]["members_by_role"], {"blank": 1, "qc": 2})
        text = plan.summary_text(manifest, "sha256:" + "0" * 64)
        self.assertIn("3 archive member(s) the triage added (blank 1, qc 2)", text)

    def test_added_members_of_role_sample_are_refused_with_their_number(self) -> None:
        # ST002772's negative child: no row, 25 added members of role sample, the same samples' files of the other polarity.
        unit = UNITS[0]
        for role in ("sample", "unknown"):
            with self.subTest(role=role):
                manifest = self.manifest(self.members_only(unit, {"Run_01.raw": role, "Run_02.raw": role, "Pool_DDA_01.raw": "qc"}),
                                         {unit: declared(unit, self.labels(unit, "Treated"))})
                left = self.left_out(manifest, unit)
                self.assertEqual(left["reason"], curated.CLASS_CONTRAST_LOST)
                self.assertIn(f"2 added member(s) of role {role}", left["detail"])

    def test_added_members_a_declared_samples_row_names_are_refused(self) -> None:
        # Whatever role the triage gives them: the Catalog's own row says whose file it is.
        unit = UNITS[0]
        kept = te.build_good(ACCESSION)[unit]["rows"]
        names = {row["member_path"].rsplit("/", 1)[-1]: "qc" for row in kept[:2]}
        manifest = self.manifest(self.members_only(unit, {**names, "Pool_DDA_01.raw": "qc"}),
                                 {unit: declared(unit, self.labels(unit, "Treated"))})
        left = self.left_out(manifest, unit)
        self.assertEqual(left["reason"], curated.CLASS_CONTRAST_LOST)
        self.assertIn("2 added member(s) named by the raw_file of a declared sample's row", left["detail"])

    def test_kept_rows_the_class_does_not_know_are_refused(self) -> None:
        # The Catalog changed after the triage: the samples have other ids now, and the Class says nothing of these rows.
        unit = UNITS[0]
        rows = te.build_good(ACCESSION)[unit]["rows"]
        groups = ["Treated" if index % 2 else "Control" for index in range(len(rows))]
        renamed = {f"new-{row['sample_id']}": label for row, label in zip(rows, groups)}
        some = {**{str(row["sample_id"]): "QC" for row in rows[:2]}, **{f"new-{row['sample_id']}": label for row, label in zip(rows[2:], groups)}}
        triage = base.write_triage(self.root, self.kept_as(unit, "qc"))
        for labels, unknown in ((renamed, len(rows)), (some, len(rows) - 2)):
            with self.subTest(unknown=unknown):
                left = self.left_out(self.manifest(triage, {unit: declared(unit, labels)}), unit)
                self.assertEqual(left["reason"], curated.CLASS_CONTRAST_LOST)
                self.assertIn(f"{unknown} kept row(s) the approved Class does not name", left["detail"])

    def test_a_group_named_solvent_whose_rows_are_samples_keeps_the_catalogs_class(self) -> None:
        # Solvent and Pool are names of a control group too: what the rows are is their role, not their label alone.
        unit = UNITS[0]
        rows = te.build_good(ACCESSION)[unit]["rows"]
        triage = base.write_triage(self.root, self.kept_as(unit, "sample"))
        one = {**{str(row["sample_id"]): "Solvent" for row in rows}, "x1": "Drug", "x2": "Drug"}
        manifest = self.manifest(triage, {unit: declared(unit, one)})
        mine = next(item for item in manifest["units"] if item["unit_id"] == unit)
        self.assertNotIn("class_from_selection", mine)
        self.assertEqual(mine["approved_class_digest"], f"catalog-{unit}", "planned with the Catalog's Class, as before the rule")
        text = plan.summary_text(manifest, "sha256:" + "0" * 64)
        self.assertNotIn("NO DECLARED SAMPLE LEFT", text)
        self.assertIn("LOST CLASSES Drug", text)
        left = self.left_out(self.manifest(triage, {unit: declared(unit, {**one, "x3": "Drug2"})}), unit)
        self.assertEqual(left["reason"], curated.CLASS_CONTRAST_LOST)
        self.assertIn(f"{len(rows)} kept row(s) of role sample", left["detail"])

    def test_members_alone_that_keep_no_contrast_are_never_planned_with_a_class_of_several_labels(self) -> None:
        # Interactive refuses such a run (curated_selection_class_contrast_lost) once everything is downloaded.
        unit = UNITS[0]
        labels = {str(row["sample_id"]): "Treated" for row in te.build_good(ACCESSION)[unit]["rows"]} | {"q1": "QC"}
        manifest = self.manifest(self.members_only(unit, {"Run_01.raw": "sample"}), {unit: declared(unit, labels)})
        self.assertEqual(self.left_out(manifest, unit)["reason"], curated.CLASS_CONTRAST_LOST)

    def test_an_interactive_that_does_not_read_added_members_cannot_be_approved_for_them(self) -> None:
        unit = UNITS[0]
        beside = self.manifest(self.members_only(unit, {"Pool_DDA_01.raw": "qc"}, rows=3))
        alone = self.manifest(self.members_only(unit, {"Pool_DDA_01.raw": "qc"}), {unit: declared(unit, self.labels(unit, "Treated"))})
        rows = self.manifest(base.write_triage(self.root))
        for name, manifest, version, refused in (
                ("beside kept rows", beside, "0.5.82", True), ("beside kept rows", beside, "0.5.90", False),
                ("a Class of the selection", alone, "0.5.89", True), ("a Class of the selection", alone, "0.5.90", False),
                ("rows alone", rows, "0.5.69", False)):
            with self.subTest(name=name, version=version):
                manifest["pins"]["interactive"] = {"version": version}
                said = [item for item in plan.approval_problems(manifest, ["1", "3", "4"]) if "0.5.90" in item]
                self.assertEqual(bool(said), refused, said)
                if refused:
                    self.assertIn(unit, said[0])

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

    def test_a_rows_raw_file_names_a_member_by_its_whole_name(self) -> None:
        listed = "220317-NEG-034-CS36967.raw RAW_FILE_NAME=220317-NEG-034-CS36967.mzML RAW_FILE_NAME=220317-POS-034-CS36967.raw"
        for raw_file, member, named in (
                (listed, "a/220317-NEG-034-CS36967.raw", True), (listed, "a/220317-POS-034-CS36967.mzML", True),
                (listed, "a/034-CS36967.raw", False), (listed, "a/220317-NEG-034-CS3696.raw", False),
                ("S1", "a/S1.d/", True), ("a/S1.raw", "b/S1.raw", True), ("S10.raw", "S1.raw", False), ("QC_01", "QC.raw", False),
                ("S1.d.zip", "S1.d", True), ("", "S1.raw", False), (None, "S1.raw", False)):
            with self.subTest(raw_file=raw_file, member=member):
                self.assertEqual(curated._names_the_file(raw_file, member), named)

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
        on_rows={"counts_before": {"Treated": 3, "Control": 3}, "counts_after": {}}, selection=unit["curated_selection"],
        files={"rows_by_role": {}, "members_by_role": {"qc": 2}, "rows_unknown_to_the_class": 0, "members_of_declared_samples": 0})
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

    def folder(self, name: str, campaign: str | None) -> Path:
        """A workspace of ACCESSION as `campaign` leaves it, or without its authorization copy."""
        folder = self.workspace_root / "metabolomics_workbench" / ACCESSION / name / "provenance"
        folder.mkdir(parents=True, exist_ok=True)
        if campaign is not None:
            (folder / "campaign-authorization.json").write_text(json.dumps(
                {"schema": plan.AUTHORIZATION_SCHEMA, "campaign_id": campaign}), encoding="utf-8")
        return folder.parent

    def left(self, manifest: dict, key: str) -> dict:
        self.assertNotIn(key, {item["unit_key"] for item in manifest["units"]})
        return next(item for item in manifest["exclusions"] if (item.get("unit_key") or item["unit_id"]) == key)

    def test_what_another_live_campaign_planned_again_is_not_planned_a_second_time(self) -> None:
        # stageB reopened the child into <key>@stageB and runs it now. Its approval is not revoked, so --replan-from cannot
        # name it, and the child's first workspace still says the earlier campaign.
        a = f"{UNITS[0]}-a"
        triage = self.children({"a": "done", "b": "done"})
        replan = plan.replan_states(self.workspace_root, ["test-campaign"])
        for campaign in ("stageB", None):  # with the authorization copy, and before the runner wrote it
            with self.subTest(campaign=campaign):
                self.folder(f"{a}@stageB", campaign)
                left = self.left(self.manifest(triage, replan=replan, reopen=self.reopen(a)), a)
                self.assertEqual((left["reason"], left["campaign_id"]), ("campaign_workspace", "stageB"))
                self.assertIn(f"{a}@stageB", left["detail"])
        # The same key once stageB is revoked and named: running there is left out, done there is planned again.
        for state, planned in (("running", False), ("done", True), ("failed", True)):
            manifest = self.manifest(triage, replan={**replan, "stageB": {a: state}}, reopen=self.reopen(a))
            self.assertEqual(a in {item["unit_key"] for item in manifest["units"]}, planned, state)
        # Without --reopen a child that ended done there stays done, though its first run failed.
        manifest = self.manifest(triage, replan={"test-campaign": {a: "failed"}, "stageB": {a: "done"}})
        self.assertIn("stageB", self.left(manifest, a)["detail"])

    def test_a_whole_unit_another_live_campaign_planned_again_is_left_out_too(self) -> None:
        unit = UNITS[1]
        triage = base.write_triage(self.root)
        self.folder(unit, "test-campaign")
        self.folder(f"{unit}@stageB", "stageB")
        done = {"test-campaign": {unit: "done"}}
        left = self.left(self.manifest(triage, replan=done, reopen=self.reopen(unit)), unit)
        self.assertEqual((left["reason"], left["detail"].count("stageB")), ("campaign_workspace", 2), left["detail"])
        manifest = self.manifest(triage, replan={**done, "stageB": {unit: "done"}}, reopen=self.reopen(unit))
        self.assertEqual(next(item for item in manifest["units"] if item["unit_id"] == unit)["workspace_name"], f"{unit}@again")
        # Not reopened: planned again after a failure, never beside the run that replaced it.
        failed = {"test-campaign": {unit: "failed"}}
        self.assertIn("stageB", self.left(self.manifest(triage, replan=failed), unit)["detail"])
        self.assertIn("stageB", self.left(self.manifest(triage, replan={**failed, "stageB": {unit: "done"}}), unit)["detail"])

    def test_a_key_that_is_not_planned_again_is_named_with_the_reason(self) -> None:
        a, b = f"{UNITS[0]}-a", f"{UNITS[0]}-b"
        triage = self.children({"a": "done", "b": "done"})
        replan = plan.replan_states(self.workspace_root, ["test-campaign"])
        manifest = self.manifest(triage, replan={**replan, "later": {a: "running"}}, reopen=self.reopen(a, b))
        self.assertEqual([item["unit_key"] for item in manifest["reopened"]], [b])
        self.assertEqual([(item["unit_key"], item["reason"]) for item in manifest["reopen_not_planned"]], [(a, "campaign_workspace")])
        text = plan.summary_text(manifest, "sha256:" + "0" * 64)
        said = next(line for line in text.splitlines() if f"REOPEN NOT PLANNED {a}" in line)
        self.assertIn("campaign later, where the unit is running", said)
        self.assertNotIn(f"REOPENED {a}", text)
        # Left out with its whole unit, for the other child's Class: the key asked for is named all the same.
        docs = json.loads((triage / ACCESSION / f"{UNITS[0]}.json").read_text(encoding="utf-8"))
        half = set(docs["children"][0]["member_paths"])
        labels = {str(row["sample_id"]): "Treated" if row["member_path"] in half else "Control" for row in docs["rows"]}
        manifest = self.manifest(triage, {UNITS[0]: declared(UNITS[0], labels)}, replan=replan, reopen=self.reopen(a))
        self.assertEqual([(item["unit_key"], item["reason"]) for item in manifest["reopen_not_planned"]], [(a, curated.CLASS_CONTRAST_LOST)])
        self.assertIn(f"REOPEN NOT PLANNED {a}: {curated.CLASS_CONTRAST_LOST}", plan.summary_text(manifest, "sha256:" + "0" * 64))
        self.assertNotIn("reopen_not_planned", self.manifest(triage, replan=replan, reopen=self.reopen(b)))

    def test_every_earlier_run_is_on_record_and_the_latest_done_one_is_replaced(self) -> None:
        a = f"{UNITS[0]}-a"
        triage = self.children({"a": "done", "b": "done"})
        self.folder(f"{a}@stageB", "stageB")
        self.folder(f"{a}@stageC", "stageC")
        replan = {**plan.replan_states(self.workspace_root, ["test-campaign"]), "stageB": {a: "done"}, "stageC": {a: "failed"}}
        manifest = self.manifest(triage, replan=replan, reopen=self.reopen(a))
        origin = next(item for item in manifest["units"] if item["unit_key"] == a)["reopened_from"]
        self.assertEqual((origin["campaign_id"], origin["state"], origin["workspace"]), ("stageB", "done", f"{a}@stageB"))
        self.assertEqual(origin["earlier_runs"], [
            {"campaign_id": "test-campaign", "state": "done", "unit_key": a, "workspace": a},
            {"campaign_id": "stageB", "state": "done", "unit_key": a, "workspace": f"{a}@stageB"},
            {"campaign_id": "stageC", "state": "failed", "unit_key": a, "workspace": f"{a}@stageC"}])
        said = next(line for line in plan.summary_text(manifest, "sha256:" + "0" * 64).splitlines() if f"REOPENED {a}" in line)
        self.assertIn(f"replaces the run of campaign stageB ({a}@stageB)", said)

    def test_the_order_of_the_earlier_runs_is_that_of_their_approvals(self) -> None:
        for index, name in enumerate(("late", "early")):
            folder = self.workspace_root / "_campaigns" / name
            folder.mkdir(parents=True)
            book = sqlite3.connect(folder / "ledger.sqlite")
            with book:
                book.execute("CREATE TABLE approval(approved_at TEXT)")
                book.execute("INSERT INTO approval VALUES (?)", (f"2026-12-{20 - index:02d}T00:00:00+00:00",))
            book.close()
        self.assertEqual(plan.campaign_order(self.workspace_root, ["late", "early"]), ["early", "late"])
        self.assertEqual(plan.campaign_order(self.workspace_root, ["late", "no-ledger", "early"]), ["late", "no-ledger", "early"],
                         "the order given, where one approval's time is not known")

    def test_a_child_its_headers_split_before_is_not_planned_again(self) -> None:
        # Interactive names a part's workspace <unit>-<mode> beside the unit's: a second split would write into the first's.
        a = f"{UNITS[0]}-a"
        triage = self.children({"a": "split_done", "b": "done"})
        replan = plan.replan_states(self.workspace_root, ["test-campaign"])
        left = self.left(self.manifest(triage, replan=replan, reopen=self.reopen(a)), a)
        self.assertIn("split", left["detail"])
        done = {"test-campaign": {**replan["test-campaign"], a: "done"}}
        self.folder(f"{a}-ddax", "test-campaign")
        self.assertIn(a, {item["unit_key"] for item in self.manifest(triage, replan=done, reopen=self.reopen(a))["units"]}, "no part")
        self.folder(f"{a}-dda-neg", "test-campaign")
        manifest = self.manifest(triage, replan=done, reopen=self.reopen(a))
        self.assertIn(f"{a}-dda-neg", self.left(manifest, a)["detail"])
        self.assertEqual([item["unit_key"] for item in manifest["reopen_not_planned"]], [a])

    def test_a_whole_unit_whose_earlier_run_was_split_is_planned_and_says_so(self) -> None:
        # Stage 4 planned 29 such units again from their triage, which gives each one polarity; the runner holds one whose
        # headers split it a second time (SplitIntoAnEarlierRunTests).
        unit = UNITS[1]
        triage = base.write_triage(self.root)
        self.folder(unit, "test-campaign")
        self.folder(f"{unit}-dda-neg", "test-campaign")
        manifest = self.manifest(triage, replan={"test-campaign": {unit: "split_done"}}, reopen=self.reopen(unit))
        self.assertEqual(next(item for item in manifest["units"] if item["unit_id"] == unit)["reopened_from"]["earlier_parts"],
                         [f"{unit}-dda-neg"])
        self.assertIn(f"split into {unit}-dda-neg", plan.summary_text(manifest, "sha256:" + "0" * 64))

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


class SplitIntoAnEarlierRunTests(base._Root):
    """A reopened unit whose raw headers split it: Interactive puts the parts beside its workspace under the unit's name."""

    def world(self, workspace: str) -> campaign_fakes.World:
        world = base.curated_world(self.root, {"u1": {"workspace": workspace}})
        world.scripts["u1"] = campaign_fakes.UnitScript(disposition="split", split_modes=("DDA", "AIF"))
        return world

    def earlier_part(self, world: campaign_fakes.World, campaign: str) -> Path:
        first = world.workspace_root / "metabolights" / world.units[0]["accession"] / "u1-DDA" / "provenance"
        first.mkdir(parents=True)
        (first / "run-manifest.json").write_text('{"status": "mztab_validated"}', encoding="utf-8")
        (first / "campaign-authorization.json").write_text(json.dumps(
            {"schema": plan.AUTHORIZATION_SCHEMA, "campaign_id": campaign}), encoding="utf-8")
        return first

    def test_a_part_of_an_earlier_run_is_never_written_into(self) -> None:
        world = self.world("u1@c2")
        first = self.earlier_part(world, "earlier")
        before = {path.name: path.read_bytes() for path in first.iterdir()}
        world.run()
        unit = base.unit_row(world, "u1")
        self.assertNotIn("split", [name for name, _arguments in world.interactive.calls])
        self.assertEqual({path.name: path.read_bytes() for path in first.iterdir()}, before)
        self.assertEqual((unit["state"], unit["raw_disposition"], unit["failures"]), ("contract_held", "present", 0))
        self.assertIn("u1-DDA (campaign earlier)", base.events(world, "contract_held")[0]["detail"]["detail"])

    def test_a_reopened_unit_with_no_earlier_part_is_split_as_before(self) -> None:
        world = self.world("u1@c2")
        world.run()
        self.assertEqual(base.unit_row(world, "u1")["state"], "split_done")
        self.assertEqual(base.unit_row(world, "u1-DDA")["state"], "done")


if __name__ == "__main__":
    unittest.main()
