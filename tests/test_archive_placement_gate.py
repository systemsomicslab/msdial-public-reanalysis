"""Exceptional disk placement retains the deposited, checksum-bound archive identity."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from test_verify_input_lineage import LineageUnit, verifier


class ArchivePlacementGateTests(unittest.TestCase):
    def assert_both_refuse(self, unit, detail):
        report = verifier.Report(unit.root)
        verifier.check_analysis_inputs_are_the_inputs(report, unit.manifest, "", [], "")
        for name, check in (("INP-1", report.checks[0]), ("SUM-1", unit.sum1())):
            with self.subTest(check=name):
                self.assertEqual(verifier.FAIL, check.status)
                self.assertIn(detail, check.detail)

    def test_omissions_independently_refuse_without_any_placement_map(self):
        for location in ("record", "metadata"):
            for relation in ("equal", "parent", "child"):
                with self.subTest(location=location, relation=relation), tempfile.TemporaryDirectory() as root:
                    unit = LineageUnit(root)
                    container = "deep/sample.d"
                    omitted = container if relation == "equal" else (
                        "deep" if relation == "parent" else container + "/AcqData/method.m")
                    a = unit.archive("a.zip", {}, listed={container + "/AcqData/method.m/data": b"method"})
                    b = unit.archive("b.zip", {container + "/AcqData/MSScan.bin": b"scan"})
                    unit.container_input(container, b)
                    entry = {"archive": "a.zip", "source_path": omitted, "member_path": omitted,
                             "reason": "not_kept_overlong", "files": 1}
                    if location == "record":
                        unit.manifest["archive_extractions"][0]["omitted_members"] = [entry]
                        self.assertEqual({}, verifier._listed_inputs(
                            {**unit.manifest, "downloads": [], "archive_extractions": [unit.manifest["archive_extractions"][0]]},
                            str(unit.data)))
                    else:
                        unit.manifest["project"]["repository_metadata"] = {"archive_placements": {"omitted": [entry]}}
                    self.assert_both_refuse(unit, "omitted archive")

    def test_omission_intersects_other_delivery_even_without_lineage_input(self):
        with tempfile.TemporaryDirectory() as root:
            unit = LineageUnit(root)
            unit.archive("a.zip", {}, listed={"deep/sample.d/method.m/data": b"method"})
            unit.archive("b.zip", {"deep/sample.d/MSScan.bin": b"scan"})
            unit.manifest["archive_extractions"][0]["omitted_members"] = [
                {"archive": "a.zip", "source_path": "deep/sample.d"}]
            self.assertIn("omitted archive", " ".join(verifier._archive_declaration_problems(unit.manifest)))

    def test_same_basename_does_not_hide_another_records_delivery(self):
        with tempfile.TemporaryDirectory() as root:
            unit = LineageUnit(root)
            unit.archive("a.zip", {}, listed={"deep/sample.d/method.m/data": b"method"})
            unit.archive("b.zip", {"deep/sample.d/MSScan.bin": b"scan"})
            first, second = unit.manifest["archive_extractions"]
            second["archive_name"] = first["archive_name"]
            first["omitted_members"] = [{"archive": "a.zip", "source_path": "deep/sample.d"}]
            self.assertIn("omitted archive", " ".join(verifier._archive_declaration_problems(unit.manifest)))

    def test_unrelated_omission_does_not_refuse_whole_kept_method(self):
        with tempfile.TemporaryDirectory() as root:
            unit, record, original, placed = self.fixture(root)
            record["omitted_members"] = [{"archive": "bundle.zip", "source_path": "other.d"}]
            self.assertEqual([], verifier._archive_declaration_problems(unit.manifest))
            self.assertNotEqual(verifier.FAIL, unit.sum1().status)

    def test_short_namespace_cannot_be_delivered_naturally_by_another_archive(self):
        with tempfile.TemporaryDirectory() as root:
            unit, record, original, placed = self.fixture(root)
            unit.archive("other.zip", {placed + "/extra": b"intruder"})
            self.assert_both_refuse(unit, "namespace collision")

    def test_omitted_reverse_mapped_input_is_independently_refused(self):
        with tempfile.TemporaryDirectory() as root:
            unit, record, original, placed = self.fixture(root)
            unit.manifest["project"]["repository_metadata"] = {"archive_placements": {"omitted": [
                {"archive": "other.zip", "source_path": original}]}}
            self.assert_both_refuse(unit, "omitted archive")

    def fixture(self, root):
        unit = LineageUnit(root)
        original = "deposited/deep/sample.d"
        placed = "x1_1/sample.d"
        download = unit.archive("bundle.zip", {placed + "/AcqData/method.m/data": b"whole"},
                                listed={original + "/AcqData/method.m/data": b"whole"})
        unit.container_input(placed, download)
        record = unit.manifest["archive_extractions"][0]
        record["download_path"] = download["path"]
        record["placement_map"] = [{"archive": "bundle.zip", "member_path": original,
                                     "source_path": original, "placed_path": placed,
                                     "reason": "console_path_limit"}]
        return unit, record, original, placed

    def test_listing_delivery_and_checksum_follow_the_map(self):
        with tempfile.TemporaryDirectory() as root:
            unit, record, original, placed = self.fixture(root)
            self.assertEqual({placed: True}, verifier._listed_inputs(unit.manifest, str(unit.data)))
            self.assertEqual(original, verifier._archive_placed_member(record, placed, reverse=True))
            self.assertEqual("archive_verified", unit.sum1().evidence["basis"])
            self.assertEqual(0, unit.sum1().evidence["inputs_uncovered"])

    def test_cross_record_casefolded_source_is_independently_refused(self):
        with tempfile.TemporaryDirectory() as root:
            unit, record, original, placed = self.fixture(root)
            other = deepcopy(record)
            other["archive_name"] = "other.zip"
            other["placement_map"][0].update(archive="other.zip", source_path=original.upper(),
                                             member_path=original.upper(), placed_path="x2/SAMPLE.D")
            unit.manifest["archive_extractions"].append(other)
            self.assertEqual(verifier.FAIL, unit.sum1().status)
            report = verifier.Report(unit.root)
            verifier.check_analysis_inputs_are_the_inputs(report, unit.manifest, "", [], "")
            self.assertEqual(verifier.FAIL, report.checks[0].status)
            self.assertIn("cross-record", report.checks[0].detail)

    def test_declared_archive_must_equal_resolved_map_and_lineage_archive(self):
        with tempfile.TemporaryDirectory() as root:
            unit, record, original, placed = self.fixture(root)
            unit.manifest["project"]["analysis_inputs"] = [
                {"path": original, "kind": "vendor_folder", "archive": "a.zip"}]
            report = verifier.Report(unit.root)
            verifier.check_analysis_inputs_are_the_inputs(report, unit.manifest, "", [], "")
            self.assertEqual(verifier.FAIL, report.checks[0].status)
            self.assertIn("declared archive", report.checks[0].detail)

    def test_thermo_file_is_not_a_directory_container(self):
        with tempfile.TemporaryDirectory() as root:
            unit = LineageUnit(root)
            download = unit.archive("bundle.zip", {"x/sample.raw": b"raw"}, listed={"deep/sample.raw": b"raw"})
            unit.extracted_input("x/sample.raw", download)
            record = unit.manifest["archive_extractions"][0]
            record["download_path"] = download["path"]
            record["placement_map"] = [{"archive": "bundle.zip", "source_path": "deep/sample.raw",
                "member_path": "deep/sample.raw", "placed_path": "x/sample.raw", "reason": "console_path_limit"}]
            self.assertEqual(verifier.FAIL, unit.sum1().status)

    def test_missing_or_wrong_map_cannot_vouch_for_a_short_input(self):
        for mutation in ("missing", "wrong", "traversal", "renamed"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as root:
                unit, record, original, placed = self.fixture(root)
                entry = record["placement_map"][0]
                if mutation == "missing":
                    record.pop("placement_map")
                elif mutation == "wrong":
                    entry["placed_path"] = "x2/sample.d"
                elif mutation == "traversal":
                    entry["placed_path"] = "../sample.d"
                else:
                    entry["placed_path"] = "x1_1/other.d"
                self.assertEqual(verifier.FAIL, unit.sum1().status)

    def test_changed_listing_still_fails_its_hash(self):
        with tempfile.TemporaryDirectory() as root:
            unit, record, original, placed = self.fixture(root)
            listing = Path(record["members_tsv"]["path"])
            listing.write_bytes(listing.read_bytes() + b"changed")
            self.assertEqual(verifier.FAIL, unit.sum1().status)

    def test_component_boundaries_and_ordinary_layout_are_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            unit, record, original, placed = self.fixture(root)
            self.assertEqual("x1_1/sample.dx", verifier._archive_placed_member(record, "x1_1/sample.dx", reverse=True))
            self.assertEqual("ordinary/sample.d", verifier._archive_placed_member({}, "ordinary/sample.d"))

    def test_ambiguous_noninjective_and_overlapping_maps_are_refused(self):
        for mutation in ("duplicate", "two_sources", "two_targets", "source_overlap", "target_overlap"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as root:
                unit, record, original, placed = self.fixture(root)
                extra = deepcopy(record["placement_map"][0])
                if mutation == "two_sources":
                    extra["source_path"] = extra["member_path"] = "another/sample.d"
                elif mutation == "two_targets":
                    extra["placed_path"] = "x2/sample.d"
                elif mutation == "source_overlap":
                    extra["source_path"] = extra["member_path"] = original + "/nested.d"
                    extra["placed_path"] = "x2/nested.d"
                elif mutation == "target_overlap":
                    extra["source_path"] = extra["member_path"] = "another/nested.d"
                    extra["placed_path"] = placed + "/nested.d"
                record["placement_map"].append(extra)
                for reverse in (False, True):
                    self.assertEqual("", verifier._archive_placed_member(record, placed if reverse else original,
                                                                          reverse=reverse))
                self.assertEqual(verifier.FAIL, unit.sum1().status)

    def test_map_is_not_authority_for_archive_member_or_destination(self):
        for mutation in ("archive", "member", "hash", "download", "root", "outside_input"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as root:
                unit, record, original, placed = self.fixture(root)
                entry = record["placement_map"][0]
                if mutation == "archive":
                    entry["archive"] = "other.zip"
                elif mutation == "member":
                    entry["member_path"] = entry["source_path"] = "unlisted/sample.d"
                elif mutation == "hash":
                    record["archive_sha256"] = "a" * 64
                elif mutation == "download":
                    record["download_path"] = str(unit.root / "other.zip")
                elif mutation == "root":
                    record["destination"] = str(unit.root / "elsewhere")
                else:
                    row = unit.manifest["input_lineage"]["rows"][0]
                    row["path"] = unit.manifest["input_candidates"][0] = str(unit.root / placed)
                self.assertEqual(verifier.FAIL, unit.sum1().status)


class OneNameInSeveralArchivesTests(unittest.TestCase):
    """Interactive 0.5.86: archives that hold different files at one path lie each in a folder of its own."""

    def unit(self, root, *, running=(("cells.zip", "C1"), ("medium.zip", "M1")), declared=None, left_out=(),
             names=("cells.zip", "medium.zip"), member="S1.mzML"):
        unit = LineageUnit(root)
        folders = {name: f"a{number}" for number, name in enumerate(names, start=1)}
        downloads = {}
        for name, folder in folders.items():
            downloads[name] = unit.archive(name, {f"{folder}/{member}": name.encode()}, listed={member: name.encode()})
            unit.manifest["archive_extractions"][-1].update(placement=folder, destination=str(unit.data / folder))
        for name, sample in running:
            if member.endswith(".mzXML"):  # Interactive converts data/a1/S1.mzXML to converted/a1/S1.mzML
                row, _record = unit.converted_input(unit.data / folders[name] / member, folder=folders[name])
            else:
                row = unit.extracted_input(f"{folders[name]}/{member}", downloads[name])
            row["sample_id"] = sample
        project = unit.manifest["project"]
        project["analysis_inputs"] = [{"path": member, "kind": "file", "archive": name, "sample_id": sample}
                                      for name, sample in (running if declared is None else declared)]
        project["sample_metadata"] = [{"sample_id": sample, "raw_file": f"{sample}.raw"}
                                      for _name, sample in (running if declared is None else declared)]
        project["repository_metadata"] = {"archive_placements": {"entries": [
            {"archive": name, "member_path": "", "source_path": "", "placed_path": folder,
             "reason": "same_name_in_several_archives"} for name, folder in folders.items()], "omitted": []}}
        if left_out:
            unit.manifest["unattributed_members"] = {"left_out": [
                {"path": path, "member_name": path.rsplit("/", 1)[-1], "reason": "not_named_by_the_catalog_declaration"}
                for path in left_out], "left_out_count": len(left_out)}
        return unit

    def inp1(self, unit):
        rows = [{"file_path": row["path"], "file_name": f"F{number}", "sample_id": row["sample_id"], "Class": "A"}
                for number, row in enumerate(unit.manifest["input_lineage"]["rows"], start=1)]
        report = verifier.Report(unit.root)
        verifier.check_analysis_inputs_are_the_inputs(report, unit.manifest, "", rows, "")
        return report.checks[0]

    def test_each_archives_file_runs_as_its_own_sample(self):
        with tempfile.TemporaryDirectory() as root:
            unit = self.unit(root)
            self.assertEqual((verifier.PASS, "archive_verified"), (self.inp1(unit).status, unit.sum1().evidence["basis"]),
                             self.inp1(unit).detail)

    def test_one_sample_in_both_archives_is_still_one_sample_twice(self):
        for declared in ((("cells.zip", "C1"), ("medium.zip", "C1")), (("cells.zip", "C1"), ("medium.zip", ""))):
            with self.subTest(declared=declared), tempfile.TemporaryDirectory() as root:
                running = [(name, sample or "M1") for name, sample in declared]  # as the lease takes it from the declaration
                check = self.inp1(self.unit(root, declared=declared, running=running))
                self.assertEqual(verifier.FAIL, check.status)
                self.assertIn("a1/S1.mzML and a2/S1.mzML", check.detail)

    def test_the_other_archives_file_stays_out_by_the_declaration(self):
        with tempfile.TemporaryDirectory() as root:
            check = self.inp1(self.unit(root, running=(("medium.zip", "M1"),), left_out=("a1/S1.mzML",)))
            self.assertEqual(verifier.PASS, check.status, check.detail)
        # Declared of both and only one runs: the reason does not remove the other, as before.
        with tempfile.TemporaryDirectory() as root:
            check = self.inp1(self.unit(root, running=(("medium.zip", "M1"),), left_out=("a1/S1.mzML",),
                                        declared=(("cells.zip", "M1"), ("medium.zip", "M1"))))
            self.assertEqual(verifier.FAIL, check.status)

    def test_the_wrong_archives_copy_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            check = self.inp1(self.unit(root, running=(("cells.zip", "M1"),), declared=(("medium.zip", "M1"),)))
            self.assertEqual(verifier.FAIL, check.status)
            self.assertIn("names S1.mzML of another archive, not of cells.zip", check.detail)

    def test_a_folder_the_extraction_record_does_not_confirm_is_refused(self):
        def swapped(unit):
            first, second = unit.manifest["archive_extractions"]
            first["placement"], second["placement"] = second["placement"], first["placement"]

        def one_name(unit):
            for entry in unit.manifest["project"]["repository_metadata"]["archive_placements"]["entries"]:
                entry["archive"] = "cells.zip"

        def no_record(unit):
            unit.manifest["archive_extractions"].pop()

        for change in (swapped, one_name, no_record):
            with self.subTest(change=change.__name__), tempfile.TemporaryDirectory() as root:
                unit = self.unit(root)
                change(unit)
                check = self.inp1(unit)
                self.assertEqual(verifier.FAIL, check.status)
                self.assertIn("does not agree with its extraction record", check.detail)

    def test_a_container_moved_out_of_its_archives_folder_is_still_that_archives(self):
        # A path too long for the Console is placed outside the folder; the placement map leads back to it.
        for declared, status in (("cells.zip", verifier.PASS), ("medium.zip", verifier.FAIL)):
            with self.subTest(declared=declared), tempfile.TemporaryDirectory() as root:
                unit = LineageUnit(root)
                member, entries = "deep/S1.d", []
                for number, name in enumerate(("cells.zip", "medium.zip"), start=1):
                    download = unit.archive(name, {f"x{number}_1/S1.d/data": name.encode()},
                                            listed={member + "/data": name.encode()})
                    unit.manifest["archive_extractions"][-1].update(
                        placement=f"a{number}", destination=str(unit.data / f"a{number}"), download_path=download["path"],
                        placement_map=[{"archive": name, "member_path": member, "source_path": f"a{number}/{member}",
                                        "placed_path": f"x{number}_1/S1.d", "reason": "console_path_limit"}])
                    entries.append({"archive": name, "member_path": "", "source_path": "", "placed_path": f"a{number}",
                                    "reason": "same_name_in_several_archives"})
                    if number == 1:
                        unit.container_input("x1_1/S1.d", download)["sample_id"] = "C1"
                project = unit.manifest["project"]
                project["analysis_inputs"] = [{"path": member, "kind": "vendor_folder", "archive": declared, "sample_id": "C1"}]
                project["repository_metadata"] = {"archive_placements": {"entries": entries, "omitted": []}}
                unit.manifest["unattributed_members"] = {"left_out": [{"path": "x2_1/S1.d", "member_name": "S1.d", "reason":
                    "not_named_by_the_catalog_declaration"}], "left_out_count": 1}
                self.assertEqual(status, self.inp1(unit).status, self.inp1(unit).detail)

    def test_the_units_own_name_of_an_archive_is_read(self):
        with tempfile.TemporaryDirectory() as root:
            unit = self.unit(root)
            unit.manifest["archive_extractions"][1].update(archive_name="first_seen_as.zip", unit_archive_name="medium.zip")
            self.assertEqual(verifier.PASS, self.inp1(unit).status, self.inp1(unit).detail)

    def test_a_row_without_its_sample_is_read_by_its_archive(self):
        with tempfile.TemporaryDirectory() as root:
            unit = self.unit(root)
            for row in unit.manifest["input_lineage"]["rows"]:
                row["sample_id"] = ""
            self.assertEqual({"C1", "M1"}, set(verifier._input_samples(unit.manifest).values()))

    def assert_both_refuse(self, unit, detail):
        for name, check in (("INP-1", self.inp1(unit)), ("SUM-1", unit.sum1())):
            with self.subTest(check=name):
                self.assertEqual(verifier.FAIL, check.status)
                self.assertIn(detail, check.detail)

    def test_a_sample_the_lineage_and_the_csv_share_against_the_declaration_is_refused(self):
        # The CSV is written from the lineage, so the two agree on a wrong sample; the declaration names the archive.
        declared = (("cells.zip", "C1"), ("medium.zip", "M1"))
        for member in ("S1.mzML", "S1.mzXML"):
            with self.subTest(member=member), tempfile.TemporaryDirectory() as root:
                unit = self.unit(root, member=member, declared=declared, running=(("cells.zip", "M1"), ("medium.zip", "C1")))
                self.assert_both_refuse(unit, f"the input lineage gives a1/{member} to sample M1, and the declaration "
                                              f"names {member} of cells.zip for C1")
                self.assertIn(f"a2/{member} to sample C1", self.inp1(unit).detail)

    def test_a_file_the_lease_excluded_is_held_to_its_archives_sample_too(self):
        # An excluded input excuses its sample's missing CSV row, so its sample counts as well.
        for sample, status in (("M1", verifier.PASS), ("C1", verifier.FAIL)):
            with self.subTest(sample=sample), tempfile.TemporaryDirectory() as root:
                unit = self.unit(root)
                lineage = unit.manifest["input_lineage"]
                lineage["excluded"] = [{**lineage["rows"].pop(), "sample_id": sample}]
                unit.manifest["input_candidates"].pop()
                self.assertEqual(status == verifier.FAIL, any("to sample C1, and the declaration names S1.mzML of medium.zip "
                                 "for M1" in problem for problem in verifier._archive_declaration_problems(unit.manifest)))

    def test_a_declaration_that_names_no_other_sample_contradicts_nothing(self):
        # No sample of its own, the sample among several of one file, and case-insensitive names of the archive.
        for declared in ((("cells.zip", "C1"), ("medium.zip", "")), (("cells.zip", "C1"), ("medium.zip", "M1"), ("medium.zip", "M2")),
                         (("Cells.ZIP", "C1"), ("MEDIUM.zip", "M1"))):
            with self.subTest(declared=declared), tempfile.TemporaryDirectory() as root:
                self.assertEqual([], verifier._archive_declaration_problems(self.unit(root, declared=declared).manifest))

    def test_the_most_specific_declared_path_gives_the_sample(self):
        # medium.zip holds deep/S1.mzML and S1.mzML; the shorter path names the other file of the same archive.
        for sample, refused in (("D1", False), ("M1", True)):
            with self.subTest(sample=sample), tempfile.TemporaryDirectory() as root:
                unit = self.unit(root, member="deep/S1.mzML", running=(("medium.zip", sample),), declared=(("medium.zip", "D1"),))
                unit.manifest["project"]["analysis_inputs"].insert(0, {"path": "S1.mzML", "kind": "file",
                                                                       "archive": "medium.zip", "sample_id": "M1"})
                self.assertEqual(refused, bool(verifier._archive_declaration_problems(unit.manifest)))

    def test_a_converted_input_is_held_to_the_archive_of_its_mzxml(self):
        with tempfile.TemporaryDirectory() as root:
            unit = self.unit(root, member="S1.mzXML")
            self.assertEqual((verifier.PASS, "archive_verified"), (self.inp1(unit).status, unit.sum1().evidence["basis"]),
                             self.inp1(unit).detail)
            for row in unit.manifest["input_lineage"]["rows"]:
                row["sample_id"] = ""
            self.assertEqual(["C1", "M1"], list(verifier._input_samples(unit.manifest).values()))
        with tempfile.TemporaryDirectory() as root:
            unit = self.unit(root, member="S1.mzXML", running=(("cells.zip", "M1"),), declared=(("medium.zip", "M1"),))
            self.assert_both_refuse(unit, "names S1.mzXML of another archive, not of cells.zip: a1/S1.mzXML")

    def test_a_split_part_reads_its_raw_owners_folders(self):
        # A part has the owner's declaration and rows, and no extraction record of its own.
        with tempfile.TemporaryDirectory() as root:
            unit = self.unit(root)
            for row in unit.manifest["input_lineage"]["rows"]:
                row["sample_id"] = ""
            owner = unit.write() / "provenance" / "run-manifest.json"
            part = {key: unit.manifest[key] for key in ("project", "input_directory", "input_lineage", "input_candidates")}
            part["split_from"] = {"manifest_path": str(owner), "analysis_unit_id": "unit"}
            self.assertEqual(["C1", "M1"], list(verifier._input_samples(part).values()))

    def test_a_split_parts_own_rows_are_held_by_sum_1(self):
        # INP-1 reads the raw owner's record for a part; SUM-1 reads the part's own rows with the owner's evidence.
        for samples, status in ((("C1", "M1"), verifier.PASS), (("M1", "C1"), verifier.FAIL)):
            with self.subTest(samples=samples), tempfile.TemporaryDirectory() as root:
                unit = self.unit(root)
                owner = Path(root) / "owner.json"
                owner.write_bytes((unit.write() / "provenance" / "run-manifest.json").read_bytes())
                part = {key: json.loads(json.dumps(unit.manifest[key]))
                        for key in ("project", "input_directory", "input_lineage", "input_candidates")}
                for row, sample in zip(part["input_lineage"]["rows"], samples):
                    row["sample_id"] = sample
                unit.manifest = {**part, "split_from": {"manifest_path": str(owner), "analysis_unit_id": "unit"}}
                self.assertEqual(verifier.PASS, self.inp1(unit).status)
                check = unit.sum1()
                self.assertEqual(status == verifier.FAIL, check.status == verifier.FAIL, check.detail)
                self.assertEqual(status == verifier.FAIL, "a1/S1.mzML to sample M1" in check.detail)

    def test_an_ordinary_unit_is_not_held_to_it(self):
        # The same contradiction where no archive has a folder of its own: the verdict is what it was.
        with tempfile.TemporaryDirectory() as root:
            unit = LineageUnit(root)
            download = unit.archive("cells.zip", {"S1.mzML": b"one"})
            unit.extracted_input("S1.mzML", download)["sample_id"] = "M1"
            unit.manifest["project"].update(
                analysis_inputs=[{"path": "S1.mzML", "kind": "file", "archive": "cells.zip", "sample_id": "C1"}],
                sample_metadata=[{"sample_id": sample, "raw_file": f"{sample}.raw"} for sample in ("C1", "M1")])
            self.assertEqual((verifier.PASS, "archive_verified"), (self.inp1(unit).status, unit.sum1().evidence["basis"]))

    def test_an_ordinary_unit_has_no_such_folder(self):
        with tempfile.TemporaryDirectory() as root:
            unit = self.unit(root)
            unit.manifest["project"]["repository_metadata"]["archive_placements"]["entries"] = []
            self.assertEqual(({}, []), verifier._archive_folders(unit.manifest))
            self.assertIn("in more than one file", self.inp1(unit).detail)


if __name__ == "__main__":
    unittest.main()
