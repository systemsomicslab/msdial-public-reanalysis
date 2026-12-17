"""CLS-3 curated ancestry settles Class, not ownership of raw data."""

import copy
import unittest
from pathlib import Path

from test_verify_run_invariants import verifier


class CuratedClassLineageTests(unittest.TestCase):
    def manifest(self, *, child="pos-DDA", mode=None):
        selection = {"catalog_analysis_unit_id": "catalog", "child_key": child}
        if mode is not None:
            selection["polarity_split"] = {"parent_unit_id": "catalog", "ion_mode": mode}
        suffix = child if child is not None else {"positive": "pos", "negative": "neg"}[mode]
        return {"project": {
            "analysis_unit_id": f"catalog-{suffix}",
            "repository_metadata": {
                "catalog_handoff": {"analysis_unit_id": "catalog"},
                "curated_selection": selection,
            },
            "class_proposal": {"unit_id": "catalog", "status": "accepted"},
        }}

    def check(self, manifest):
        original = copy.deepcopy(manifest)
        report = verifier.Report(Path("catalog-pos-DDA@reopened-campaign"))
        verifier.check_class_proposal_was_accepted(report, manifest, "")
        self.assertEqual(original, manifest)
        self.assertEqual(1, len(report.checks))
        self.assertEqual(verifier.RECORD_ONLY, report.checks[0].run_policy)
        return report.checks[0]

    def assert_curated(self, manifest):
        check = self.check(manifest)
        self.assertEqual(verifier.PASS, check.status, check.detail)
        self.assertEqual("catalog", check.evidence["parent_unit"])
        self.assertEqual("curated_selection", check.evidence["parent_basis"])
        self.assertNotIn("split_from", manifest)

    def test_triage_child_including_reopened_workspace(self):
        self.assert_curated(self.manifest())

    def test_polarity_children_with_null_child_key(self):
        for mode in ("positive", "negative"):
            with self.subTest(mode=mode):
                self.assert_curated(self.manifest(child=None, mode=mode))

    def test_own_polarity_with_partner(self):
        manifest = self.manifest(child=None, mode="positive")
        manifest["project"]["repository_metadata"]["curated_selection"]["polarity_split"]["partner_unit_id"] = "other"
        self.assert_curated(manifest)

    def test_third_units_record_fails(self):
        manifest = self.manifest()
        manifest["project"]["class_proposal"]["unit_id"] = "third"
        self.assertEqual(verifier.FAIL, self.check(manifest).status)

    def test_wrong_suffix_fails(self):
        manifest = self.manifest()
        manifest["project"]["analysis_unit_id"] = "catalog-neg-DDA"
        self.assertEqual(verifier.FAIL, self.check(manifest).status)

    def test_conflicting_catalog_ids_fail(self):
        for field in ("catalog_handoff", "curated_selection"):
            with self.subTest(field=field):
                manifest = self.manifest()
                metadata = manifest["project"]["repository_metadata"]
                key = "analysis_unit_id" if field == "catalog_handoff" else "catalog_analysis_unit_id"
                metadata[field][key] = "third"
                self.assertEqual(verifier.FAIL, self.check(manifest).status)

    def test_missing_lineage_fails(self):
        for field in ("catalog_handoff", "curated_selection"):
            with self.subTest(field=field):
                manifest = self.manifest()
                del manifest["project"]["repository_metadata"][field]
                self.assertEqual(verifier.FAIL, self.check(manifest).status)

    def test_polarity_must_match_key_and_parent(self):
        for field, value in (("ion_mode", "negative"), ("ion_mode", "unknown"), ("parent_unit_id", "third")):
            with self.subTest(field=field, value=value):
                manifest = self.manifest(child=None, mode="positive")
                manifest["project"]["repository_metadata"]["curated_selection"]["polarity_split"][field] = value
                self.assertEqual(verifier.FAIL, self.check(manifest).status)

    def test_parent_prefix_alone_does_not_settle_identity(self):
        manifest = self.manifest()
        manifest["project"]["repository_metadata"]["curated_selection"]["child_key"] = None
        self.assertEqual(verifier.FAIL, self.check(manifest).status)

    def test_mixed_split_part_is_unchanged(self):
        manifest = self.manifest()
        del manifest["project"]["repository_metadata"]
        manifest["split_from"] = {"analysis_unit_id": "catalog"}
        check = self.check(manifest)
        self.assertEqual(verifier.PASS, check.status)
        self.assertNotIn("parent_basis", check.evidence)

    def test_direct_identity_is_unchanged(self):
        manifest = self.manifest()
        manifest["project"]["analysis_unit_id"] = "catalog"
        self.assertEqual(verifier.PASS, self.check(manifest).status)

    def test_child_still_requires_ratification(self):
        manifest = self.manifest()
        manifest["project"]["class_proposal"]["status"] = "proposed"
        check = self.check(manifest)
        self.assertEqual(verifier.FAIL, check.status)
        self.assertIn("not an accepted one", check.detail)

    def test_child_abstention_still_must_assign_samples(self):
        manifest = self.manifest()
        manifest["project"]["class_proposal"]["contrast_definition"] = {"kind": "abstention"}
        check = self.check(manifest)
        self.assertEqual(verifier.FAIL, check.status)
        self.assertIn("assigns no sample", check.detail)

    def test_unattributed_warning_is_preserved(self):
        manifest = self.manifest()
        manifest["unattributed_members"] = {"count": 1, "paths": ["unpaired.mzML"]}
        manifest["input_lineage"] = {"rows": [{
            "path": "unpaired.mzML", "name_pairing": {
                "paired_by": "unattributed_member", "member_name": "unpaired.mzML"},
        }]}
        check = self.check(manifest)
        self.assertEqual(verifier.WARN, check.status)
        self.assertIn("no assignment of the ratified record covers", check.detail)


if __name__ == "__main__":
    unittest.main()
