"""The gate's checks over runs whose accepted selection holds added members (Interactive 0.5.90): INP-1's comparison with
the accepted selection, CLS-2's names as R's make.names writes them, CLS-3's campaign abstention, ORD-1's half-declared
order.

The first classes read made-up manifests. RunsOfInteractiveTests builds the runs with Interactive's own functions
(tests/added_member_runs.py) where MSDIAL_INTERACTIVE_ROOT names 0.5.90 or later, and is skipped where it does not.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_verify_run_invariants import verifier

TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(TESTS.parent / "scripts"))
from campaign import curated  # noqa: E402

ARCHIVE = "made-up.zip"


def _member(path: str, role: str = "sample", **extra) -> dict:
    return {"member_path": path, "archive": ARCHIVE, "role": role, **extra}


class Selected:
    """A unit held to a selection: its triage, what Interactive admitted of it, and the CSV it ran from."""

    def __init__(self, folder: str, rows: list[str], added: dict[str, str], *, children: dict[str, list[str]] | None = None,
                 child: str = "", labels: dict[str, str] | None = None) -> None:
        self.root = Path(folder)
        self.triage = {
            "schema": "msdial-unit-triage.v2", "unit_id": "unit",
            "rows": [_member(path, row_index=index) for index, path in enumerate(rows)],
            "added_members": [_member(path, role) for path, role in added.items()],
            "children": [{"child_key": key, "member_paths": paths} for key, paths in (children or {}).items()],
        }
        self.triage_path = self.root / "triage.json"
        self.triage_path.write_text(json.dumps(self.triage), encoding="utf-8")
        own = set((children or {}).get(child) or [*rows, *added]) if child else {*rows, *added}
        self.block = {
            "path": str(self.triage_path), "triage_sha256": hashlib.sha256(self.triage_path.read_bytes()).hexdigest(),
            "analysis_unit_key": f"unit-{child}" if child else "unit", "catalog_analysis_unit_id": "unit",
            "child_key": child or None,
            "selection_sha256": curated.selection_sha256(self.triage, {}, child or None),
            "rows_kept": [_member(path) for path in rows if path in own],
            "added_members_admitted": [_member(path, role) for path, role in added.items() if path in own],
            "added_members_not_admitted": [_member(path, role) for path, role in added.items() if path not in own],
            "applied_by": {"msdial_interactive_version": "0.5.90"},
        }
        self.labels = labels or {}
        self.build()

    def leave_out(self, *paths: str, version: str = "0.5.87") -> "Selected":
        """What Interactive before 0.5.90 did with added members beside kept rows: recorded, never read."""
        gone = [item for item in self.block["added_members_admitted"] if item["member_path"] in paths]
        self.block["added_members_admitted"] = [i for i in self.block["added_members_admitted"] if i not in gone]
        self.block["added_members_not_admitted"] += gone
        self.block["applied_by"]["msdial_interactive_version"] = version
        self.build()
        return self

    def build(self) -> None:
        paths = [item["member_path"] for item in [*self.block["rows_kept"], *self.block["added_members_admitted"]]]
        inputs = [str(self.root / "raw" / path) for path in paths]
        stems = [Path(path).stem for path in paths]
        self.manifest = {
            "workspace": str(self.root / self.block["analysis_unit_key"]),
            "project": {
                "analysis_unit_id": self.block["analysis_unit_key"],
                "analysis_inputs": [{"path": path} for path in paths], "analysis_input_count": len(paths),
                "analysis_inputs_declared": True,
                "sample_metadata": [{"sample_id": stem, "raw_file": Path(path).name} for stem, path in zip(stems, paths)],
                "class_proposal": {"unit_id": self.block["analysis_unit_key"], "status": "accepted", "assignments": [
                    {"sample_id": stem, "class_label": self.labels.get(stem, "All")} for stem in stems]},
                "repository_metadata": {"curated_selection": self.block},
            },
            "input_candidates": inputs,
        }
        self.rows = [{"file_path": path, "file_name": stem, "class_id": self.labels.get(stem, "All"),
                      "analytical_order": str(index + 1)}
                     for index, (path, stem) in enumerate(zip(inputs, stems))]

    def lineage(self, *, converted: bool = False) -> "Selected":
        """The lease's record of each input, naming no sample; `converted`, an mzML made of the file declared."""
        root = self.root / "raw"
        rows = []
        for index, item in enumerate(self.manifest["input_candidates"]):
            path = Path(item)
            if converted:
                path = path.with_suffix(".mzML")
                self.manifest["input_candidates"][index] = self.rows[index]["file_path"] = str(path)
            rows.append({"path": str(path), "sample_id": "", "file_name": path.stem,
                         **({"source": {"conversion": {"source_path": item}}} if converted else {})})
        self.manifest.update(input_directory=str(root), input_lineage={"rows": rows, "excluded": []})
        return self

    def check(self, function, *arguments):
        report = verifier.Report(self.root)
        function(report, self.manifest, "", *arguments)
        assert len(report.checks) == 1, [check.check_id for check in report.checks]
        return report.checks[0]

    def inp1(self):
        return self.check(verifier.check_analysis_inputs_are_the_inputs, self.rows, "")

    def cls2(self):
        return self.check(verifier.check_executed_class_matches_approved, self.rows, "")

    def cls3(self):
        return self.check(verifier.check_class_proposal_was_accepted)


class _Folder(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def unit(self, *arguments, **options) -> Selected:
        return Selected(self.folder, *arguments, **options)


ROWS = ["data/S1.mzML", "data/S2.mzML"]
ADDED = {"ms2/Pool_1.mzML": "qc", "ms2/Solvent_1.mzML": "blank"}


class TheRunIsTheWholeSelectionTests(_Folder):
    def test_kept_rows_and_admitted_members_that_are_the_selection_pass(self) -> None:
        check = self.unit(ROWS, ADDED).inp1()

        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertEqual({"files_named": 4, "files_admitted": 4}, check.evidence["accepted_selection"])

    def test_members_recorded_and_never_read_are_named_in_a_warning(self) -> None:
        check = self.unit(ROWS, ADDED).leave_out(*ADDED).inp1()

        self.assertEqual(verifier.WARN, check.status, check.detail)
        self.assertIn("2 of the 4 file(s) the accepted selection names are no input of this run (1 blank, 1 qc: "
                      "Pool_1.mzML, Solvent_1.mzML)", check.detail)
        self.assertIn("Interactive 0.5.87", check.detail)
        self.assertEqual(sorted(ADDED), check.evidence["accepted_selection"]["left_out"])
        self.assertEqual(2, check.evidence["counts"]["analysis_inputs"], "every other count agrees")

    def test_a_childs_siblings_members_are_no_loss(self) -> None:
        children = {"pos": [*ROWS, "ms2/Pool_1.mzML"], "neg": ["ms2/Solvent_1.mzML"]}
        whole = self.unit(ROWS, ADDED, children=children, child="pos")
        self.assertEqual(["ms2/Solvent_1.mzML"], [i["member_path"] for i in whole.block["added_members_not_admitted"]])
        self.assertEqual(verifier.PASS, whole.inp1().status, whole.inp1().detail)

        check = whole.leave_out("ms2/Pool_1.mzML").inp1()
        self.assertEqual(verifier.WARN, check.status, check.detail)
        self.assertEqual(["ms2/Pool_1.mzML"], check.evidence["accepted_selection"]["left_out"])

    def test_a_named_file_that_is_no_input_fails_a_run_of_an_interactive_that_reads_added_members(self) -> None:
        # From 0.5.90 every kept row and added member is admitted or the whole unit is refused, so a run without one is
        # not the run that was approved; an earlier version left them out by design, and is warned about.
        for version, status in (("0.5.90", verifier.FAIL), ("0.6.0", verifier.FAIL), ("0.5.89", verifier.WARN), ("", verifier.WARN)):
            with self.subTest(version=version):
                check = self.unit(ROWS, ADDED).leave_out("ms2/Pool_1.mzML", version=version).inp1()
                self.assertEqual(status, check.status, check.detail)
                self.assertEqual(["ms2/Pool_1.mzML"], check.evidence["accepted_selection"]["left_out"])

    def test_without_its_triage_a_unit_is_told_from_its_own_record_and_says_so(self) -> None:
        lost = self.unit(ROWS, ADDED).leave_out(*ADDED)
        lost.triage_path.write_text("{}", encoding="utf-8")        # another file than the one the run names
        self.assertEqual(verifier.WARN, lost.inp1().status, lost.inp1().detail)
        whole = self.unit(ROWS, ADDED)
        whole.triage_path.write_text("{}", encoding="utf-8")
        self.assertIn("has another sha256 than the run names", whole.inp1().detail)
        whole.triage_path.unlink()
        check = whole.inp1()
        self.assertEqual(verifier.PASS, check.status, check.detail)
        for said in ("the triage the run names is not there", "compared with the run's own record of the selection",
                     "a Catalog row lost from that record would not show"):
            self.assertIn(said, check.detail)
        self.assertIn("not there", check.evidence["accepted_selection"]["not_compared"])

        child = self.unit(ROWS, ADDED, children={"pos": [*ROWS, *ADDED]}, child="pos").leave_out(*ADDED)
        child.triage_path.unlink()
        check = child.inp1()
        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertIn("the triage the run names is not there", check.detail)
        self.assertIn("a child's siblings' members are recorded beside its own", check.detail)
        self.assertIn("not_compared", check.evidence["accepted_selection"])

    def test_an_input_the_selection_does_not_name_fails(self) -> None:
        for version in ("0.5.90", "0.5.87"):
            unit = self.unit(ROWS, ADDED)
            unit.block["added_members_admitted"].append(_member("ms2/Other.mzML", "other"))
            unit.block["applied_by"]["msdial_interactive_version"] = version
            unit.build()
            check = unit.inp1()

            self.assertEqual(verifier.FAIL, check.status, check.detail)
            self.assertEqual(["ms2/Other.mzML"], check.evidence["accepted_selection"]["not_named"])

    def test_the_declared_inputs_are_compared_and_not_the_record_of_them_alone(self) -> None:
        # Pool_1 lost after the selection was recorded: every count agrees, and the record still says it was admitted.
        unit = self.unit(ROWS, ADDED)
        project = unit.manifest["project"]
        project["analysis_inputs"] = [item for item in project["analysis_inputs"] if "Pool_1" not in item["path"]]
        project["analysis_input_count"] = len(project["analysis_inputs"])
        unit.manifest["input_candidates"] = [item for item in unit.manifest["input_candidates"] if "Pool_1" not in item]
        unit.rows = [row for row in unit.rows if row["file_name"] != "Pool_1"]
        check = unit.inp1()

        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertEqual(["ms2/Pool_1.mzML"], check.evidence["accepted_selection"]["admitted_and_not_declared"])

    def test_a_leftover_of_the_archive_run_in_place_of_a_named_file_fails(self) -> None:
        unit = self.unit(ROWS, ADDED).lineage()
        self.assertEqual(verifier.PASS, unit.inp1().status, unit.inp1().detail)
        for item in (unit.manifest["input_lineage"]["rows"][2], unit.rows[2]):
            key = "path" if "path" in item else "file_path"
            item[key] = item[key].replace("Pool_1", "Other_1")
        unit.manifest["input_candidates"][2] = unit.manifest["input_lineage"]["rows"][2]["path"]
        check = unit.inp1()

        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertEqual(["ms2/Other_1.mzML"], check.evidence["accepted_selection"]["not_named"])
        self.assertEqual(["ms2/Pool_1.mzML"], check.evidence["accepted_selection"]["not_found"])

    def _short_names(self, *kept: str, deposited: str = "") -> "Selected":
        """A unit whose vendor folders lie too deep for the Console, unpacked as x1_<n>/<name> by their archive's map."""
        unit = self.unit(list(kept), {}).lineage()
        root = self.folder_path() / "raw"
        entries = []
        for number, path in enumerate(kept, start=1):
            short = f"x1_{number}/{path.rsplit('/', 1)[-1]}"
            entries.append({"archive": "study.zip", "member_path": deposited or path, "source_path": deposited or path,
                            "placed_path": short, "reason": "console_path_limit"})
            placed = str(root / short)
            unit.manifest["input_candidates"][number - 1] = placed
            unit.manifest["input_lineage"]["rows"][number - 1].update(path=placed, source={"archives": [{"sha256": "a" * 64}]})
            unit.rows[number - 1]["file_path"] = placed
        unit.manifest["archive_extractions"] = [{"archive_name": "study.zip", "archive_sha256": "a" * 64, "placement": "",
                                                 "placement_map": entries}]
        return unit

    def folder_path(self) -> Path:
        return Path(self.folder)

    def test_a_vendor_folder_unpacked_under_a_short_name_is_the_file_the_selection_names(self) -> None:
        # ST000343, 2027-01-01: four .d folders 40 characters too deep were read as x1_1/... and refused as four files
        # the selection does not name, and the unit's raw data were deleted after the third refusal.
        deep = "ST000343/Upload/Raw_Data/Negative_Mode/"
        unit = self._short_names(deep + "Inj68_neg.d", deep + "Inj69_neg.d")
        held = verifier._selection_against_inputs(unit.manifest)
        self.assertFalse(held.fails(), held.sentence())
        self.assertEqual(([], []), (held.beyond, held.not_found))

        unit.manifest["archive_extractions"][0]["placement_map"] = []
        held = verifier._selection_against_inputs(unit.manifest)
        self.assertEqual(["x1_1/Inj68_neg.d", "x1_2/Inj69_neg.d"], held.beyond, "without the map the two names stay two files")
        self.assertEqual(2, len(held.not_found))

    def test_a_short_name_of_another_file_is_still_refused(self) -> None:
        unit = self._short_names("deep/Negative/Inj68.d", deposited="deep/Positive/Inj68.d")
        held = verifier._selection_against_inputs(unit.manifest)
        self.assertTrue(held.fails())
        self.assertEqual(["deep/Negative/Inj68.d"], held.not_found)

        # Two archives whose maps claim one short path: neither is taken.
        unit = self._short_names("deep/Negative/Inj68.d")
        other = json.loads(json.dumps(unit.manifest["archive_extractions"][0]))
        other["archive_name"] = other["placement_map"][0]["archive"] = "other.zip"
        other["placement_map"][0].update(source_path="other/Inj68.d", member_path="other/Inj68.d")
        unit.manifest["archive_extractions"].append(other)
        self.assertTrue(verifier._selection_against_inputs(unit.manifest).fails())

    def test_a_converted_input_is_the_file_it_was_read_from(self) -> None:
        unit = self.unit(["data/S1.mzXML", "data/S2.mzXML"], {"ms2/Pool_1.mzXML": "qc"}).lineage(converted=True)
        self.assertEqual(verifier.PASS, unit.inp1().status, unit.inp1().detail)

    def test_an_input_the_lease_excluded_is_found(self) -> None:
        unit = self.unit(ROWS, ADDED).lineage()
        gone = unit.manifest["input_lineage"]["rows"].pop(2)
        unit.manifest["input_candidates"].remove(gone["path"])
        unit.rows = [row for row in unit.rows if row["file_name"] != "Pool_1"]
        unit.manifest["excluded_input_candidates"] = [{"path": gone["path"], "reason": "unsupported_mzml_encoding"}]
        check = unit.inp1()

        self.assertEqual(verifier.PASS, check.status, check.detail)

    def test_a_file_the_lease_excluded_is_not_called_an_input_the_selection_does_not_name(self) -> None:
        unit = self.unit(ROWS, ADDED).lineage()
        beside = str(Path(unit.manifest["input_directory"]) / "ms2" / "Other_1.mzML")
        unit.manifest["excluded_input_candidates"] = [{"path": beside, "reason": "unsupported_mzml_encoding"}]
        check = unit.inp1()

        # The count of the declared inputs still fails it: the lease met a file nobody declared. The run did not read it.
        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertIn("excluded 1 itself", check.detail)
        self.assertNotIn("THE RUN IS NOT THE WHOLE ACCEPTED SELECTION", check.detail)

    def test_a_failure_still_fails_and_says_both(self) -> None:
        unit = self.unit(ROWS, ADDED).leave_out(*ADDED)
        unit.rows.pop()
        check = unit.inp1()

        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertIn("NOT THE WHOLE ACCEPTED SELECTION", check.detail)

    def test_a_unit_held_to_no_selection_reads_as_before(self) -> None:
        unit = self.unit(ROWS, ADDED)
        del unit.manifest["project"]["repository_metadata"]
        check = unit.inp1()

        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertNotIn("accepted_selection", check.evidence)


class NamesMadeByRTests(_Folder):
    """A submitter's table read in R names 7-std.mzXML X7.std.mzXML."""

    def named(self, files: list[str], samples: dict[str, str]) -> Selected:
        """A unit of these files whose approved samples carry these ids for them."""
        unit = self.unit([f"data/{name}" for name in files], {}, labels={Path(name).stem: "QC" for name in files})
        project = unit.manifest["project"]
        for row, assignment, name in zip(project["sample_metadata"], project["class_proposal"]["assignments"], files):
            if name in samples:
                row.update(sample_id=samples[name], raw_file=samples[name].removeprefix("X").replace(".mzXML", ".raw"))
                assignment["sample_id"] = samples[name]
        return unit

    def test_the_rule_is_rs(self) -> None:
        for name, made in {"7-std": "X7.std", "a b": "a.b", "_x": "X_x", ".5a": "X.5a", ".a": ".a", "": "X",
                           "S 1 (2)": "S.1..2.", "A_1.b": "A_1.b", "-1": "X.1"}.items():
            with self.subTest(name):
                self.assertEqual(made, verifier._r_made_name(name))

    def test_a_pair_that_is_one_to_one_is_taken_and_the_detail_says_how(self) -> None:
        check = self.named(["7-std.mzXML", "7-std_2.mzXML", "S1.mzXML"],
                           {"7-std.mzXML": "X7.std.mzXML", "7-std_2.mzXML": "X7.std_2.mzXML"}).cls2()

        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertIn("2 sample(s) were joined to their file by its name as R's make.names writes it", check.detail)
        self.assertIn("X7.std.mzXML is 7-std", check.detail)
        self.assertEqual({"X7.std.mzXML": "7-std", "X7.std_2.mzXML": "7-std_2"},
                         check.evidence["joined_as_r_make_names"])

    def test_a_literal_match_is_never_reported_as_a_made_name(self) -> None:
        check = self.named(["S1.mzXML", "S2.mzXML"], {}).cls2()

        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertNotIn("make.names", check.detail)

    def test_another_class_is_still_caught(self) -> None:
        unit = self.named(["7-std.mzXML", "S1.mzXML"], {"7-std.mzXML": "X7.std.mzXML"})
        unit.rows[0]["class_id"] = "Treated"
        check = unit.cls2()

        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertIn("X7.std.mzXML (7-std): approved 'QC', executed 'Treated'", str(check.evidence))
        self.assertIn("make.names", check.detail)

    def test_two_files_written_as_one_name_are_nobodys(self) -> None:
        both = self.named(["7-std.mzXML", "7 std.mzXML"], {"7-std.mzXML": "X7.std.mzXML"})
        self.assertEqual(verifier.FAIL, both.cls2().status, both.cls2().detail)
        self.assertNotIn("make.names", both.cls2().detail)

    def test_a_file_the_run_left_out_makes_the_name_ambiguous_too(self) -> None:
        unit = self.named(["7-std.mzXML", "S1.mzXML"], {"7-std.mzXML": "X7.std.mzXML"})
        unit.manifest["excluded_input_candidates"] = [{"path": str(unit.root / "raw/data/7 std.mzXML"),
                                                      "reason": "unsupported_mzml_encoding"}]
        self.assertEqual(verifier.FAIL, unit.cls2().status, unit.cls2().detail)

    def test_two_samples_of_one_made_name_are_nobodys(self) -> None:
        unit = self.named(["7-std.mzXML", "S1.mzXML"], {"7-std.mzXML": "X7.std.mzXML"})
        unit.manifest["project"]["class_proposal"]["assignments"].append({"sample_id": "X7.std.raw", "class_label": "QC"})
        self.assertEqual(verifier.FAIL, unit.cls2().status, unit.cls2().detail)

    def test_a_name_make_names_leaves_as_it_is_is_no_pair_of_this_rule(self) -> None:
        rows = [{"file_path": "raw/S1.mzXML", "file_name": "S1", "class_id": "QC"},
                {"file_path": "raw/7-std.mzXML", "file_name": "7-std", "class_id": "QC"}]
        samples = {"S1.raw", "X7.std.raw"}
        self.assertEqual({"X7.std.raw": "7-std"},
                         verifier._joined_by_made_names({}, rows, samples, samples, {"S1", "7-std"}))

    def declared(self, unit: Selected, files: dict[str, str]) -> Selected:
        """The Catalog's declaration of each sample's file ({file name: sample id}), as the lease records it."""
        for item in unit.manifest["project"]["analysis_inputs"]:
            item.update(sample_id=files.get(Path(item["path"]).name, ""), kind="file", requires_conversion=True)
        return unit.lineage(converted=True)

    def test_a_file_the_declaration_does_not_name_for_the_sample_is_not_the_samples(self) -> None:
        # The sample X6.mix.mzXML is declared as data/6.mix.mzXML, and the run reads data/6-mix.mzXML of the same archive:
        # make.names writes both X6.mix.
        unit = self.named(["6.mix.mzXML", "S1.mzXML"], {"6.mix.mzXML": "X6.mix.mzXML"})
        self.declared(unit, {"6.mix.mzXML": "X6.mix.mzXML", "S1.mzXML": "S1"})
        self.assertEqual(verifier.PASS, unit.cls2().status, unit.cls2().detail)
        row = unit.manifest["input_lineage"]["rows"][0]
        wrong = json.loads(json.dumps(row).replace("6.mix", "6-mix"))
        unit.manifest["input_lineage"]["rows"][0] = wrong
        unit.manifest["input_candidates"][0] = wrong["path"]
        unit.rows[0].update(file_path=wrong["path"], file_name="6-mix")
        check = unit.cls2()

        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertNotIn("make.names", check.detail)

    def test_a_sample_is_joined_to_the_file_declared_for_it_whatever_its_name(self) -> None:
        unit = self.named(["7-std.mzXML", "S1.mzXML"], {"7-std.mzXML": "Patient A"})
        self.declared(unit, {"7-std.mzXML": "Patient A", "S1.mzXML": "S1"})
        check = unit.cls2()

        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertEqual({"Patient A": "7-std"}, check.evidence["joined_through_declared_file"])
        self.assertIn("1 sample(s) were joined to the file declared for them", check.detail)
        unit.rows[0]["class_id"] = "Treated"
        self.assertEqual(verifier.FAIL, unit.cls2().status, unit.cls2().detail)

    def test_a_raw_file_two_rows_name_is_the_one_samples_it_is_declared_for(self) -> None:
        # The submitter's table names B_1 for Control_3 and for Control_4, and the accepted selection declares B_2 for the
        # second (two finished runs): a name joins B_1 to both and leaves B_2 as a row nobody approved.
        unit = self.named(["B_1.mzXML", "B_2.mzXML"], {"B_1.mzXML": "Control_3", "B_2.mzXML": "Control_4"})
        self.declared(unit, {"B_1.mzXML": "Control_3", "B_2.mzXML": "Control_4"})
        for row in unit.manifest["project"]["sample_metadata"]:
            row["raw_file"] = "B_1.mzxml"
        check = unit.cls2()

        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertEqual({"Control_4": "B_2"}, check.evidence["joined_through_declared_file"])
        unit.rows[1]["class_id"] = "Treated"
        self.assertEqual(verifier.FAIL, unit.cls2().status, unit.cls2().detail)

    def test_one_file_declared_for_two_samples_joins_neither(self) -> None:
        unit = self.named(["7-std.mzXML", "S1.mzXML"], {"7-std.mzXML": "Patient A"})
        self.declared(unit, {"7-std.mzXML": "Patient A", "S1.mzXML": "S1"})
        project = unit.manifest["project"]
        project["analysis_inputs"].append({**project["analysis_inputs"][0], "sample_id": "Patient B"})
        project["class_proposal"]["assignments"].append({"sample_id": "Patient B", "class_label": "QC"})
        self.assertEqual(verifier.FAIL, unit.cls2().status, unit.cls2().detail)

    def test_a_name_r_would_not_make_is_no_pair(self) -> None:
        unit = self.named(["7-std.mzXML", "S1.mzXML"], {"7-std.mzXML": "X7_std.mzXML"})
        self.assertEqual(verifier.FAIL, unit.cls2().status, unit.cls2().detail)


class TheCampaignsOwnAbstentionTests(_Folder):
    """curated.class_from_selection: nothing declared is left to compare, so the plan decides the Class All."""

    def decided(self, before: dict, after: dict, *, rows: int | None = None, **change) -> Selected:
        rows = sum(after.values()) if rows is None else rows
        kept = [f"data/Q{index}.mzML" for index in range(rows)]
        unit = self.unit(kept, ADDED)
        block = curated.class_from_selection(
            unit_id="unit", purpose="annotation", decision={"proposal_id": "class-1", "selected_fields": ["Group"]},
            on_rows={"counts_before": before, "counts_after": after}, selection=unit.block,
            files={"rows_by_role": {"qc": rows}, "members_by_role": {"blank": 1, "qc": 1}, "rows_unknown_to_the_class": 0,
                   "members_of_declared_samples": 0})
        proposal = curated.selection_class_proposal(
            block, unit_id="unit", purpose="annotation", sample_ids=[*(Path(path).stem for path in kept), "Pool_1", "Solvent_1"],
            ratification={"approval_id": "a", "manifest_digest": "sha256:" + "0" * 64, "campaign_id": "made-up"},
            at="2026-12-29T00:00:00Z")
        unit.manifest["project"]["class_proposal"] = proposal
        proposal["contrast_definition"].update(change)
        return unit

    def test_a_record_that_bears_it_out_passes_and_names_the_class_set_aside(self) -> None:
        check = self.decided({"A": 2, "B": 2, "QC": 1}, {"QC": 1}).cls3()

        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertIn("keeps no sample of the Class Group", check.detail)
        self.assertEqual({"A": 2, "B": 2, "QC": 1}, check.evidence["class_set_aside"]["counts"])

    def test_a_declared_class_still_kept_fails(self) -> None:
        check = self.decided({"A": 2, "B": 2}, {"B": 1}).cls3()

        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertIn("the selection keeps sample(s) of the declared Class(es) B", check.detail)

    def test_kept_rows_the_class_set_aside_does_not_count_fail(self) -> None:
        # Four rows are kept and the record counts the Class of none: whose samples they are nobody compared.
        check = self.decided({"A": 2, "B": 2}, {}, rows=4).cls3()

        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertIn("the selection keeps 4 row(s) and the record gives a Class to 0 of them (kept: ", check.detail)
        said = self.decided({"A": 2, "B": 2, "QC": 1}, {"QC": 1})
        said.manifest["project"]["class_proposal"]["contrast_definition"]["catalog_class"]["unassigned_kept_rows"] = 1
        self.assertEqual(verifier.FAIL, said.cls3().status, said.cls3().detail)

    def test_a_class_set_aside_that_names_no_declared_class_fails(self) -> None:
        for before in ({}, {"QC": 3}):
            check = self.decided(before, {}).cls3()
            self.assertEqual(verifier.FAIL, check.status, check.detail)
            self.assertIn("names no declared Class", check.detail)

    def test_a_part_is_held_to_the_rows_of_the_unit_it_was_split_from(self) -> None:
        # A part's own record holds its share of the kept rows; the counts are the whole unit's.
        unit = self.decided({"A": 2, "B": 2, "QC": 3}, {"QC": 3})
        whole = unit.root / "whole-manifest.json"
        whole.write_text(json.dumps(unit.manifest), encoding="utf-8")
        unit.manifest.update(split_from={"analysis_unit_id": "unit", "manifest_path": str(whole)}, raw_owned_by=str(whole))
        block = copy.deepcopy(unit.block)
        block["rows_kept"] = block["rows_kept"][:1]
        unit.manifest["project"]["repository_metadata"]["curated_selection"] = block
        self.assertEqual(verifier.PASS, unit.cls3().status, unit.cls3().detail)

    def test_a_decision_made_for_another_selection_fails(self) -> None:
        check = self.decided({"A": 2, "B": 2}, {}, selection_sha256="ab" * 32).cls3()

        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertIn("made for the selection abababababab", check.detail)

    def test_a_unit_held_to_no_selection_has_no_such_decision(self) -> None:
        unit = self.decided({"A": 2, "B": 2}, {})
        del unit.manifest["project"]["repository_metadata"]
        self.assertEqual(verifier.FAIL, unit.cls3().status, unit.cls3().detail)

    def test_the_two_names_of_the_reason_are_one(self) -> None:
        self.assertEqual(curated.NO_DECLARED_CLASS_IN_SELECTION, verifier.NO_DECLARED_CLASS_IN_SELECTION)


class AnOrderDeclaredForSomeFilesTests(_Folder):
    def ord1(self, order: list[int], **record):
        unit = self.unit(ROWS, ADDED)
        for row, rank in zip(unit.rows, order):
            row["analytical_order"] = str(rank)
        unit.manifest["analytical_order"] = {
            "files": [{"file": Path(row["file_path"]).name, "analytical_order": int(row["analytical_order"])}
                      for row in unit.rows], **record}
        report = verifier.Report(unit.root)
        verifier.check_analytical_order_is_real(report, unit.rows, "", "before-production", unit.manifest)
        return report.checks[0]

    def test_an_order_nobody_declared_for_the_added_members_is_a_warning(self) -> None:
        check = self.ord1([2, 1, 3, 4], order_source="listing", declared_files=2)

        self.assertEqual(verifier.WARN, check.status, check.detail)
        self.assertIn("declares an order for 2 of the 4 files only", check.detail)

    def test_an_order_declared_for_every_file_passes(self) -> None:
        self.assertEqual(verifier.PASS, self.ord1([2, 1, 4, 3], order_source="declared").status)
        self.assertEqual(verifier.PASS, self.ord1([2, 1, 4, 3]).status, "a record that says nothing reads as before")


def _interactive_with_added_members() -> tuple[Path | None, str]:
    root = Path(os.environ.get("MSDIAL_INTERACTIVE_ROOT") or r"D:\0_SourceCode\msdial_interactive_app")
    if not (root / "tests" / "test_added_members_beside_rows.py").is_file():
        return None, (f"SKIPPED THE GATE OVER RUNS INTERACTIVE MADE: MSDIAL_INTERACTIVE_ROOT ({root}) holds no "
                      "tests/test_added_members_beside_rows.py; point it at Interactive 0.5.90 or later")
    return root, ""


class RunsOfInteractiveTests(unittest.TestCase):
    """The whole before-production gate over runs Interactive's own functions made of small made-up files."""

    @classmethod
    def setUpClass(cls) -> None:
        root, why = _interactive_with_added_members()
        if root is None:
            raise unittest.SkipTest(why)
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        # A process of its own: Interactive's tests and this repository's share module names.
        done = subprocess.run([sys.executable, "-X", "utf8", str(TESTS / "added_member_runs.py"), str(root), folder.name],
                              capture_output=True, text=True, encoding="utf-8", timeout=600)
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
        cls.runs = json.loads((Path(folder.name) / "verdicts.json").read_text(encoding="utf-8"))

    # What a made-up run cannot have: a Console diagnostic (PKH-1), a campaign approval (LIB-2), each input's own checksum.
    EXPECTED = {"PKH-1": "fail", "SUM-1": "warn", "LIB-2": "not_evaluable"}

    def held(self, name: str, **others: str) -> dict:
        """The run's verdicts: PASS but for EXPECTED and `others`."""
        verdicts = copy.deepcopy(self.runs[name])
        for check, item in verdicts.items():
            wanted = others.get(check.replace("-", "_")) or self.EXPECTED.get(check) or "pass"
            with self.subTest(run=name, check=check):
                self.assertEqual(wanted, item["status"], item["detail"])
        return verdicts

    def test_a_contrast_with_added_members_of_every_role_and_ms1_files(self) -> None:
        found = self.held("contrast_mixed", ACQ_1="warn", ORD_1="warn", SPL_1="not_evaluable")
        self.assertIn("The 8 declared analysis input(s) are the 8 input candidates", found["INP-1"]["detail"])
        self.assertEqual({"files_named": 8, "files_admitted": 8}, found["INP-1"]["evidence"]["accepted_selection"])

    def test_a_selection_that_keeps_no_declared_sample_runs_as_one_class(self) -> None:
        found = self.held("no_declared_sample", ORD_1="warn", SPL_1="not_evaluable")
        self.assertIn("no_declared_class_in_selection", found["CLS-3"]["detail"])

    def test_names_made_by_r(self) -> None:
        found = self.held("made_names", ORD_1="warn", SPL_1="not_evaluable")
        self.assertIn("X7.std.mzXML is 7-std", found["CLS-2"]["detail"])

    def test_an_order_declared_for_the_rows_alone(self) -> None:
        found = self.held("declared_order", ORD_1="warn", SPL_1="not_evaluable")
        self.assertIn("declares an order for 4 of the 6 files only", found["ORD-1"]["detail"])

    def test_each_part_of_a_run_split_by_acquisition(self) -> None:
        for part in ("split/DDA", "split/DIA"):
            self.held(part, ORD_1="warn")

    def test_an_added_member_dropped_from_the_csv_or_run_in_another_class_is_refused(self) -> None:
        self.assertEqual("fail", self.runs["row_dropped"]["INP-1"]["status"], self.runs["row_dropped"]["INP-1"]["detail"])
        self.assertEqual("fail", self.runs["row_dropped"]["CLS-2"]["status"])
        self.assertEqual("pass", self.runs["class_changed"]["INP-1"]["status"])
        self.assertEqual("fail", self.runs["class_changed"]["CLS-2"]["status"], self.runs["class_changed"]["CLS-2"]["detail"])


if __name__ == "__main__":
    unittest.main()
