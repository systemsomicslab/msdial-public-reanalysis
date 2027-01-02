"""SUM-1 for a file a repository lists without a checksum although it publishes one for others.

Metabolomics Workbench states an MD5 for most archives and none for many of its newer ones. SUM-1 read
every such archive as a declaration lost on the way in and refused the run. The files its own page lists
without one are now in scripts/undeclared-checksums.tsv, written by record-undeclared-checksums.py.
"""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

_ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


lineage = _load("undeclared_lineage_fixtures", _ROOT / "tests" / "test_verify_input_lineage.py")
recorder = _load("record_undeclared_checksums", _ROOT / "scripts" / "record-undeclared-checksums.py")
verifier = lineage.verifier

BASE = "https://www.metabolomicsworkbench.org/studydownload/"


def _row(name: str, size: str, **values: str) -> dict:
    return {"repository": "metabolomics_workbench", "accession": "ST000001", "file_name": name,
            "url": f"https://example.org/{name}", "stated_size": size, "read_on": "2027-01-02", **values}


class GateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.folder = Path(self._temporary.name)
        self.register = self.folder / "register.tsv"
        patcher = mock.patch.object(verifier, "UNDECLARED_CHECKSUMS_PATH", self.register)
        patcher.start()
        self.addCleanup(patcher.stop)

    def record(self, *rows: dict) -> None:
        recorder.write_register(self.register, {row["url"]: row for row in rows})

    def unit(self, **options):
        """ST000001.zip with two samples. The fixture's archive is 16 bytes long."""
        return lineage._workbench_archive_unit(self.folder / "unit", **{"md5": "", **options})

    def test_a_file_the_page_lists_without_a_checksum_rests_on_its_sha256(self) -> None:
        self.record(_row("ST000001.zip", "16B"))
        unit = self.unit()
        self.assertEqual(16, unit.manifest["downloads"][0]["size_bytes"])
        check = unit.sum1()
        self.assertEqual(verifier.WARN, check.status)
        self.assertEqual("download_sha256", check.evidence["basis"])
        self.assertEqual(["ST000001.zip"],
                         [item["file_name"] for item in check.evidence["files_listed_without_checksum"]])
        self.assertIn("lists 1 of the files these inputs came out of without a checksum on its own page", check.detail)
        self.assertIn("every member of these archives matched its CRC at extraction", check.detail)
        self.assertIn("No artifact may describe these inputs as checksum-verified", check.detail)
        self.assertNotIn("publishes no checksum for any file", check.detail)

    def test_without_its_row_the_declaration_was_lost(self) -> None:
        for rows in ((), (_row("ST000002.zip", "16B"),), (_row("ST000001.zip", "16B", repository="metabobank"),)):
            with self.subTest(rows=rows):
                self.folder = Path(tempfile.mkdtemp(dir=self._temporary.name))
                self.record(*rows)
                check = self.unit().sum1()
                self.assertEqual(verifier.FAIL, check.status)
                self.assertEqual({"declaration_lost": 2}, check.evidence["uncovered_reasons"])

    def test_a_missing_or_foreign_register_vouches_for_nothing(self) -> None:
        for text in (None, "", "url\tsize\nhttps://example.org/ST000001.zip\t16B\n"):
            with self.subTest(text=text):
                self.folder = Path(tempfile.mkdtemp(dir=self._temporary.name))
                if text is not None:
                    self.register.write_text(text, encoding="utf-8")
                self.assertEqual(verifier.FAIL, self.unit().sum1().status)

    def test_a_download_of_another_size_is_refused(self) -> None:
        self.record(_row("ST000001.zip", "17B"))
        check = self.unit().sum1()
        self.assertEqual(verifier.FAIL, check.status)
        self.assertEqual({"stated_size_disagrees": 2}, check.evidence["uncovered_reasons"])

    def test_a_member_crc_that_was_not_checked_is_not_claimed(self) -> None:
        self.record(_row("ST000001.zip", "16B"))
        unit = self.unit()
        unit.manifest["archive_extractions"][0]["crc_verified"] = None
        check = unit.sum1()
        self.assertEqual(verifier.WARN, check.status)
        self.assertNotIn("CRC", check.detail)

    def test_an_archive_inside_it_without_a_crc_is_not_claimed(self) -> None:
        self.record(_row("ST000001.zip", "16B"))
        unit = self.unit()
        record = unit.manifest["archive_extractions"][0]
        for inner, claimed in ((None, False), (False, False), (True, True)):
            with self.subTest(inner=inner):
                record["nested"] = [{"crc_verified": True, "rejected_members": [], "nested": [
                    {"crc_verified": inner, "rejected_members": [], "nested": []}]}]
                check = unit.sum1()
                self.assertEqual(verifier.WARN, check.status)
                self.assertEqual(claimed, "matched its CRC" in check.detail)

    def test_a_checksum_the_unit_declares_for_it_is_still_a_lost_one(self) -> None:
        self.record(_row("ST000001.zip", "16B"))
        unit = self.unit()
        unit.manifest["project"]["files"][0].update(
            checksum=lineage.MD5, url=unit.manifest["downloads"][0]["source_url"])
        for name in ("ST000001.zip", "ST000001.zip ", "another name.zip"):
            with self.subTest(name=name):   # the address is the same, however the name is written
                unit.manifest["project"]["files"][0]["name"] = name
                check = unit.sum1()
                self.assertEqual(verifier.FAIL, check.status)
                self.assertEqual({"declaration_lost": 2}, check.evidence["uncovered_reasons"])

    def test_a_declared_checksum_that_was_not_compared_is_refused(self) -> None:
        self.record(_row("ST000001.zip", "16B"))
        check = self.unit(md5=lineage.MD5, verified=False).sum1()
        self.assertEqual(verifier.FAIL, check.status)
        self.assertEqual({"archive_md5_unverified": 2}, check.evidence["uncovered_reasons"])

    def test_its_members_must_still_be_in_the_listing(self) -> None:
        self.record(_row("ST000001.zip", "16B"))
        check = self.unit(listed={"ST000001/S1.mzML": b"one"}).sum1()
        self.assertEqual(verifier.FAIL, check.status)
        self.assertEqual({"missing_from_listing": 1}, check.evidence["uncovered_reasons"])

    def mixed(self):
        """Two inputs out of the undeclared archive, and one out of an archive whose published MD5 matched."""
        self.record(_row("ST000001.zip", "16B"))
        unit = self.unit()
        other = unit.archive("ST000001_more.zip", {"more/S3.mzML": b"three"})
        unit.extracted_input("more/S3.mzML", other)
        return unit

    def test_beside_an_archive_with_a_matching_md5_the_weaker_basis_is_named(self) -> None:
        check = self.mixed().sum1()
        self.assertEqual(verifier.WARN, check.status)
        self.assertEqual({"download_sha256": 2, "archive_verified": 1}, check.evidence["inputs_by_basis"])
        self.assertIn("for 2 of the 3 inputs", check.detail)
        self.assertIn("the other 1 rest on a published checksum", check.detail)

    def test_no_artifact_may_call_such_inputs_verified(self) -> None:
        self.record(_row("ST000001.zip", "16B"))
        check = self.unit().publish("All raw files were checksum-verified.")
        self.assertEqual(verifier.FAIL, check.status)
        self.assertIn("published no checksum and none was compared", check.detail)

    def test_a_mixed_unit_may_say_what_is_true_of_each_kind(self) -> None:
        """Interactive's own sentence passes; the same wording without the other kind, or a plain claim, does not."""
        undeclared = "extracted from an archive for which no checksum was published, identified only by its SHA-256"
        matched = "extracted from an archive whose published MD5 matched"
        check = self.mixed().publish(f"Of the 3 analysis inputs, 2 were {undeclared} and 1 was {matched}.")
        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertEqual(1, check.evidence["permitted_wording_count"])
        for text in (f"The raw files were {matched}.", "All raw files were checksum-verified."):
            with self.subTest(text=text):
                self.folder = Path(tempfile.mkdtemp(dir=self._temporary.name))
                check = self.mixed().publish(text)
                self.assertEqual(verifier.FAIL, check.status)
                self.assertIn("no checksum was published for 2 of the 3 inputs", check.detail)

    def test_the_stated_size_is_read_as_the_page_rounds_it(self) -> None:
        agrees = verifier._agrees_with_stated_size
        self.assertTrue(agrees(23_863_753_714, "22.2G"))
        self.assertTrue(agrees(14_311_794_952, "13.3G"))
        self.assertFalse(agrees(23_863_753_714, "22.3G"))
        self.assertFalse(agrees(23_863_753_714, "22.2M"))
        gib = 1024 ** 3   # the page drops a zero: "16G" says 16.0
        for size, expected in ((15.5, False), (15.94, False), (15.96, True), (16.04, True), (16.06, False)):
            self.assertEqual(expected, agrees(int(size * gib), "16G"), size)
        for size, stated in ((None, "22.2G"), (True, "1"), (16, ""), (16, "about 16"), ("16", "16")):
            self.assertFalse(agrees(size, stated), (size, stated))


class RegisterTests(unittest.TestCase):
    PAGE = (
        f'<a href="/studydownload/ST000001_A.zip">ST000001_A.zip</a> <b>(13.3G)</b><br>'
        f'<a href="/studydownload/ST000001_B.zip">ST000001_B.zip</a> <b>(2M)</b> (Checksum: {lineage.MD5})<br>'
        '<a href="/studydownload/ST000001_AN000001_Results.txt">ST000001_AN000001_Results.txt</a> <b>(3.1M)</b><br>'
        '<a href="/studydownload/ST000001_C.zip">ST000001_C.zip</a><br>'
        '<a href="/studydownload/ST000002_A.zip">ST000002_A.zip</a> <b>(1G)</b><br>'
        '<a href="DRCCMetadata.php?Mode=Study&amp;StudyID=ST000001">ST000001</a>'
    )

    def test_a_page_gives_the_raw_files_without_a_checksum(self) -> None:
        files = recorder.listed_files(self.PAGE, "ST000001")
        self.assertEqual([BASE + name for name in ("ST000001_A.zip", "ST000001_B.zip", "ST000001_C.zip")],
                         [item["url"] for item in files])
        rows, added, removed = recorder.updated({}, "ST000001", files, "2027-01-02")
        self.assertEqual(([BASE + "ST000001_A.zip"], []), (added, removed))
        self.assertEqual("13.3G", rows[BASE + "ST000001_A.zip"]["stated_size"])

    def test_a_file_that_got_a_checksum_leaves_the_register(self) -> None:
        old = {BASE + "ST000001_B.zip": _row("ST000001_B.zip", "2M", url=BASE + "ST000001_B.zip")}
        rows, _added, removed = recorder.updated(old, "ST000001", recorder.listed_files(self.PAGE, "ST000001"), "x")
        self.assertEqual([BASE + "ST000001_B.zip"], removed)
        self.assertNotIn(BASE + "ST000001_B.zip", rows)

    def test_an_unread_page_changes_nothing_and_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            register = Path(temporary) / "register.tsv"
            out = io.StringIO()
            with mock.patch.object(recorder, "fetch", lambda accession: (accession, "", "timed out")), \
                    redirect_stdout(out):
                code = recorder.main(["ST000001", "--register", str(register)])
            self.assertEqual(3, code)
            self.assertFalse(register.exists())
            self.assertIn("ST000001: timed out", out.getvalue())
            with mock.patch.object(recorder, "fetch", lambda accession: (accession, "", "timed out")), \
                    redirect_stdout(out):
                self.assertEqual(3, recorder.main(["ST000001", "--check", "--register", str(register)]))

    def test_a_file_without_a_size_is_named(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            out = io.StringIO()
            with mock.patch.object(recorder, "fetch", lambda accession: (accession, self.PAGE, "")), \
                    redirect_stdout(out):
                self.assertEqual(0, recorder.main(["ST000001", "--register", str(Path(temporary) / "register.tsv")]))
            self.assertIn(f"not recorded: {BASE}ST000001_C.zip", out.getvalue())

    def test_the_register_in_the_repository_is_read_by_the_gate(self) -> None:
        rows = verifier._undeclared_checksums(_ROOT / "scripts" / "undeclared-checksums.tsv")
        written = recorder.read_register(_ROOT / "scripts" / "undeclared-checksums.tsv")
        self.assertEqual({url for _repository, url in rows}, set(written))
        self.assertIn(("metabolomics_workbench", BASE + "ST004892_Rawfiles.zip"), rows)
        for row in rows.values():
            self.assertIn(row["accession"], row["url"])
            self.assertIsNotNone(verifier._STATED_SIZE.fullmatch(row["stated_size"]), row)


if __name__ == "__main__":
    unittest.main()
