"""TL-CONV accepts only conversion sources; the run still requires conversion provenance."""

import unittest

import test_validate_triage as base


class ConversionSourceTests(base.TriageCase):
    def test_plain_and_packed_mzxml_report_conversion_and_mzdata_still_errors(self):
        for extension, expected in ((".mzXML", "note"), (".mzXML.gz", "note"), (".mzXML.lzma", "note"),
                                    (".mzData", "error")):
            with self.subTest(extension=extension):
                docs = base.te.build_good("ST002747")
                row = next(r for r in docs["AN004457"]["rows"] if r["raw_file"] == "Inf1_infected_NA_1__025")
                row["member_path"] = row["member_path"][:-4] + extension
                report, _ = self.run_validator("ST002747", docs)
                findings = [f for f in report.findings if f.check == "T-FORMAT" and f.unit == "AN004457"]
                self.assertEqual([f.level for f in findings], [expected])
                self.assertTrue(base.vt.is_raw_like(row["member_path"]))
                self.assertEqual(base.vt.stem(row["member_path"]), row["raw_file"])

    def test_alternative_mzxml_copy_exclusion_remains_checked(self):
        docs = base.te.build_good("ST002747")
        report, _ = self.run_validator("ST002747", docs)
        self.assertEqual(report.verdict, "pass")
        copies = [item for item in docs["AN004454"]["excluded_members"] if item["reason"] == "requires_conversion"]
        self.assertTrue(copies)
        self.assertFalse(any(f.check == "T-EXCL" and f.level == "error" for f in report.findings))
