"""Exceptional disk placement retains the deposited, checksum-bound archive identity."""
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


if __name__ == "__main__":
    unittest.main()
