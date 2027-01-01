"""SUM-1 and SUM-2 for files whose repository page stated no checksum (the user's decision of 2026-12-22).

The Metabolomics Workbench download page states a checksum for most archives and none for others. A file for
which it stated none is analysed with a recorded warning, as MetaboLights files are. The Catalog handoff has to
say so of that very file: an empty checksum alone is also what a declaration lost on the way in leaves, and
SUM-1 still refuses that. Every accession and file name here is invented.
"""

from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS), str(TESTS.parent / "scripts")]
import test_verify_input_lineage as lineage  # noqa: E402
from campaign import policy  # noqa: E402

verifier = lineage.verifier
WORDING = lineage.ARCHIVE_WORDING
NO_CHECKSUM = "extracted from an archive for which no checksum was published, identified only by its SHA-256"


class HandoffUnit(lineage.LineageUnit):
    """A unit whose manifest carries the Catalog handoff its downloads were planned from."""

    def __init__(self, temporary: str, repository: str = "metabolomics_workbench") -> None:
        super().__init__(temporary, repository)
        self.manifest["project"]["accession"] = "ST900001"
        self.handoff = {
            "schema": "msdial-repository-reanalysis-handoff.v1", "repository": repository, "accession": "ST900001",
            "analysis_unit_id": "unit", "files": [], "download_scope": {"objects": []},
        }
        self.manifest["project"]["repository_metadata"] = {"catalog_handoff": self.handoff}

    def download(self, name: str, data: bytes, *, md5: str = lineage.MD5, verified: bool = True,
                 archive: bool = False) -> dict:
        download = super().download(name, data, md5=md5, verified=verified, archive=archive)
        url = download["source_url"]
        self.manifest["project"]["files"][-1]["url"] = url
        listed = {"path": name, "download_url": url, "checksum": md5, "role": "raw_archive" if archive else "raw"}
        if not md5:
            listed["checksum_status"] = "not_declared"
        self.handoff["files"].append(listed)
        self.handoff["download_scope"]["objects"].append(
            {"url": url, "name": name, "checksum": md5, "checksum_scope": "object" if md5 else "none"})
        return download

    def sample_archive(self, name: str, *samples: str, md5: str = lineage.MD5, **options) -> dict:
        members = {f"{name[:-4]}/{sample}.mzML": sample.encode() for sample in samples}
        download = self.archive(name, members, md5=md5, **options)
        for member in members:
            self.extracted_input(member, download)
        return download


def undeclared(temporary: str, **options) -> HandoffUnit:
    unit = HandoffUnit(temporary, **options)
    unit.sample_archive("ST900001_a.zip", "S1", "S2", md5="")
    return unit


def mixed(temporary: str) -> HandoffUnit:
    """Three inputs from an archive whose MD5 matched, two from one the page states no checksum for."""
    unit = HandoffUnit(temporary)
    unit.sample_archive("ST900001_a.zip", "S1", "S2", "S3")
    unit.sample_archive("ST900001_b.zip", "S4", "S5", md5="")
    return unit


class PublishedNoneTests(unittest.TestCase):
    def test_a_unit_of_an_archive_without_a_published_checksum_runs_with_a_warning(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            unit = undeclared(temporary)
            report = unit.gate()
            check = lineage._check(report, "SUM-1")

        self.assertEqual(verifier.WARN, check.status, check.detail)
        self.assertEqual("download_sha256", check.evidence["basis"])
        self.assertEqual(2, check.evidence["inputs_without_published_checksum"])
        self.assertEqual(["ST900001_a.zip"], check.evidence["files_without_published_checksum"])
        self.assertIn("2 of the 2 inputs come from 1 file(s) for which metabolomics_workbench published no "
                      "checksum (ST900001_a.zip)", check.detail)
        self.assertIn("No artifact may describe these inputs as checksum-verified", check.detail)
        self.assertNotIn("SUM-1", report.run_blocked_by)
        self.assertNotIn("SUM-1", policy.run_blocking_failures(report.as_dict())[0])

    def test_each_input_of_a_mixed_unit_is_judged_by_its_own_archive(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            check = mixed(temporary).sum1()

        self.assertEqual(verifier.WARN, check.status, check.detail)
        self.assertEqual({"archive_verified": 3, "download_sha256": 2}, check.evidence["inputs_by_basis"])
        self.assertEqual(2, check.evidence["inputs_without_published_checksum"])
        self.assertEqual(["ST900001_b.zip"], check.evidence["files_without_published_checksum"])
        self.assertIn(f"Of the other inputs, 3 were {WORDING}.", check.detail)

    def test_a_file_downloaded_as_itself_and_a_folder_of_them_are_judged_alike(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            unit = HandoffUnit(temporary)
            unit.file_input(unit.download("S1.mzML", b"one", md5=""))
            unit.folder_input("S2.raw", [unit.download("S2.raw/_FUNC001.DAT", b"dat", md5=""),
                                         unit.download("S2.raw/_HEADER.TXT", b"txt")])
            check = unit.sum1()

        self.assertEqual(verifier.WARN, check.status, check.detail)
        self.assertEqual({"download_sha256": 2}, check.evidence["inputs_by_basis"])
        self.assertEqual(["S1.mzML", "_FUNC001.DAT"], check.evidence["files_without_published_checksum"])

    def test_an_mzxml_conversion_and_a_container_of_two_archives_name_the_file_without_one(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            unit = HandoffUnit(temporary)
            source = unit.archive("ST900001_a.zip", {"S1.mzXML": b"one"}, md5="")
            unit.manifest["extracted_files"].append(str(unit.data / "S1.mzXML"))
            unit.converted_input(unit.data / "S1.mzXML", source_row=None)
            parts = [unit.archive("ST900001_b.zip", {"S2.raw/_FUNC001.DAT": b"dat"}),
                     unit.archive("ST900001_c.zip", {"S2.raw/_FUNC002.DAT": b"dat"}, md5="")]
            unit.container_input("S2.raw", *parts)
            check = unit.sum1()

        self.assertEqual("", source["declared_checksum"])
        self.assertEqual(verifier.WARN, check.status, check.detail)
        self.assertEqual({"download_sha256": 2}, check.evidence["inputs_by_basis"])
        self.assertEqual(["ST900001_a.zip", "ST900001_c.zip"], check.evidence["files_without_published_checksum"])

    def test_a_split_part_is_judged_by_its_owners_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            unit = undeclared(temporary)
            part = {**copy.deepcopy(unit.manifest), "downloads": [], "archive_extractions": []}
            subject = {**unit.manifest, "input_candidates": part["input_candidates"][:1],
                       "input_lineage": {**part["input_lineage"], "rows": part["input_lineage"]["rows"][:1]}}
            unit.write()
            kind, _detail, evidence = verifier._checksum_basis(subject)

        self.assertEqual("download_sha256", kind)
        self.assertEqual(1, evidence["inputs_without_published_checksum"])


class StillRefusedTests(unittest.TestCase):
    def refused(self, unit: HandoffUnit, reason: str, said: str = "") -> None:
        report = unit.gate()
        check = lineage._check(report, "SUM-1")
        self.assertEqual(verifier.FAIL, check.status, check.detail)
        self.assertEqual([reason], list(check.evidence["uncovered_reasons"]))
        self.assertIn(said, check.detail)
        self.assertIn("SUM-1", report.run_blocked_by)
        self.assertIn("SUM-1", policy.run_blocking_failures(report.as_dict())[0])

    def test_an_empty_checksum_the_catalog_does_not_explain_is_a_lost_declaration(self) -> None:
        def no_mark(unit): del unit.handoff["files"][0]["checksum_status"]
        def other_mark(unit): unit.handoff["files"][0]["checksum_status"] = "unknown"
        def row_declares(unit): unit.handoff["files"][0]["checksum"] = lineage.MD5
        def another_unit_declares(unit):
            unit.handoff["download_scope"]["objects"][0].update(checksum=lineage.MD5, checksum_scope="object")
        def units_disagree(unit): unit.handoff["download_scope"]["objects"][0]["checksum_scope"] = "conflicting"
        def project_declares(unit): unit.manifest["project"]["files"][0]["checksum"] = lineage.MD5
        def one_of_two_rows(unit):
            unit.handoff["files"].append({**unit.handoff["files"][0], "path": "other"})
            del unit.handoff["files"][1]["checksum_status"]
        def no_object(unit): unit.handoff["download_scope"]["objects"] = []
        def other_url(unit): unit.manifest["downloads"][0]["source_url"] += "?v=2"
        def no_url(unit): unit.manifest["downloads"][0]["source_url"] = ""
        def no_handoff(unit): unit.manifest["project"]["repository_metadata"] = {}
        def other_study(unit): unit.handoff["accession"] = "ST900002"
        def other_schema(unit): unit.handoff["schema"] = "something-else.v1"

        for change in (no_mark, other_mark, row_declares, another_unit_declares, units_disagree, project_declares,
                       one_of_two_rows, no_object, other_url, no_url, no_handoff, other_study, other_schema):
            with self.subTest(change=change.__name__), tempfile.TemporaryDirectory() as temporary:
                unit = undeclared(temporary)
                change(unit)
                self.refused(unit, "declaration_lost", "the declaration was lost on the way in")

    def test_a_declared_archive_that_was_not_compared_or_did_not_match_is_refused(self) -> None:
        """The other archive's silence excuses nothing for the one the page states a checksum for."""
        with tempfile.TemporaryDirectory() as temporary:
            unit = HandoffUnit(temporary)
            unit.sample_archive("ST900001_a.zip", "S1", verified=False)
            unit.sample_archive("ST900001_b.zip", "S2", md5="")
            self.refused(unit, "archive_md5_unverified", "was not verified at download")

    def test_a_declared_archive_whose_download_lost_its_checksum_is_refused_beside_an_undeclared_one(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            unit = mixed(temporary)
            for key in ("declared_checksum_verified", "declared_checksum"):
                unit.manifest["downloads"][0].pop(key)
            self.refused(unit, "declaration_lost", "the Catalog holds a checksum for its URL")

    def test_the_download_sha256_and_the_member_listing_are_still_required(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            unit = undeclared(temporary)
            unit.manifest["downloads"][0]["sha256"] = ""
            self.refused(unit, "no_download_sha256")
        with tempfile.TemporaryDirectory() as temporary:
            unit = undeclared(temporary)
            del unit.manifest["archive_extractions"]
            self.refused(unit, "no_extraction_record")
        with tempfile.TemporaryDirectory() as temporary:
            unit = HandoffUnit(temporary)
            unit.sample_archive("ST900001_a.zip", "S1", md5="", listed={})
            self.refused(unit, "missing_from_listing")

    def test_the_mark_counts_for_the_repository_the_decision_names_only(self) -> None:
        for repository in ("metabobank", "mb_post"):
            with self.subTest(repository=repository), tempfile.TemporaryDirectory() as temporary:
                self.refused(undeclared(temporary, repository=repository), "declaration_lost",
                             f"{repository} is not recorded as publishing none")

    def test_metabolights_keeps_its_own_rule(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            check = undeclared(temporary, repository="metabolights").sum1()
        self.assertEqual(verifier.WARN, check.status)
        self.assertIn("metabolights publishes no checksum for any file", check.detail)
        self.assertNotIn("inputs_without_published_checksum", check.evidence)


class WordingTests(unittest.TestCase):
    """SUM-2: what the artifacts of such a unit may say."""

    def published(self, build, sentence: str):
        with tempfile.TemporaryDirectory() as temporary:
            return build(temporary).publish(sentence)

    def test_interactives_own_sentences_pass(self) -> None:
        for build, sentence, permitted in (
            (undeclared, f"Of the 2 analysis inputs, 2 were {NO_CHECKSUM}.", None),
            (mixed, f"Of the 5 analysis inputs, 3 were {WORDING} and 2 were {NO_CHECKSUM}.", 1),
        ):
            with self.subTest(sentence=sentence):
                check = self.published(build, sentence)
                self.assertEqual(verifier.PASS, check.status, check.detail)
                self.assertEqual(permitted, check.evidence.get("permitted_wording_count"))
                self.assertEqual(0, check.evidence["to_read_count"])

    def test_a_number_within_what_the_lineage_lists_is_no_overclaim(self) -> None:
        """Interactive counts the lineage rows that carry the statement: an input a disposition excluded has one,
        and an mzML converted from an mzXML has none."""
        with tempfile.TemporaryDirectory() as temporary:
            unit = mixed(temporary)
            unit.archive("ST900001_c.zip", {"S6.mzXML": b"six"})
            unit.manifest["extracted_files"].append(str(unit.data / "S6.mzXML"))
            unit.converted_input(unit.data / "S6.mzXML")
            self.assertEqual({"archive_verified": 4, "download_sha256": 2}, unit.sum1().evidence["inputs_by_basis"])
            sentence = f"Of the 6 analysis inputs, 3 were {WORDING} and 2 were {NO_CHECKSUM}."
            converted = unit.publish(sentence)
            excluded = {verifier._path_key(item): (item, "excluded") for item in unit.manifest["input_candidates"][:2]}
            with mock.patch.object(verifier, "_not_analysed", return_value=excluded):
                self.assertEqual({"archive_verified": 2, "download_sha256": 2},
                                 unit.sum1().evidence["inputs_by_basis"])
                with_excluded = unit.publish(sentence)
        self.assertEqual(verifier.PASS, converted.status, converted.detail)
        self.assertEqual(verifier.PASS, with_excluded.status, with_excluded.detail)

    def test_no_text_may_call_the_inputs_checksum_verified(self) -> None:
        for build in (undeclared, mixed):
            for sentence in ("All raw files were checksum-verified.",
                             "The integrity of the inputs was verified against their published MD5 checksums."):
                with self.subTest(build=build.__name__, sentence=sentence):
                    self.assertEqual(verifier.FAIL, self.published(build, sentence).status)

    def test_the_archive_wording_is_refused_unless_it_says_how_many_inputs_it_is_true_of(self) -> None:
        for sentence in (f"Raw files were {WORDING}.", f"Of the 5 analysis inputs, 5 were {WORDING}.",
                         f"All 5 inputs were {WORDING}.", f"Of the 3 batches, all files were {WORDING}."):
            with self.subTest(sentence=sentence):
                check = self.published(mixed, sentence)
                self.assertEqual(verifier.FAIL, check.status, check.detail)
                self.assertIn("only 3 of the inputs", check.evidence["claims"][0])
                self.assertIn("published no checksum for the file(s) 2 of them came from", check.detail)
        check = self.published(undeclared, f"Of the 2 analysis inputs, 2 were {WORDING}.")
        self.assertEqual(verifier.FAIL, check.status)
        self.assertIn("no archive's published MD5 was compared", check.evidence["claims"][0])


if __name__ == "__main__":
    unittest.main()
