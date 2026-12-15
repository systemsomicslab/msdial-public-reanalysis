"""Exceptional disk placement retains the deposited, checksum-bound archive identity."""
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from test_verify_input_lineage import LineageUnit, verifier


class ArchivePlacementGateTests(unittest.TestCase):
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
