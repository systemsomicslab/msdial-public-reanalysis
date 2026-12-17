"""TL-POL(a): only an otherwise eligible polarity-only out_of_scope parent can derive."""

import copy
import unittest

import test_campaign_polarity_split as split
import test_campaign_polarity_partner as partner
from campaign import curated


class OutOfScopePolarityTests(unittest.TestCase):
    def setUp(self):
        self.module = curated.validator_module()
        self.docs = split.switching_docs()
        self.parent = self.docs[split.SPLIT_UNIT]
        self.parent["status"] = "out_of_scope"

    def derive(self, parent=None, docs=None):
        return self.module.polarity_derivations(parent or self.parent, docs or self.docs)

    def test_polarity_only_parent_derives_and_records_its_original_status(self):
        choices, refusal = self.derive()
        self.assertEqual(refusal, "")
        self.assertEqual([mode for mode, _ in choices], ["positive", "negative"])
        for mode, options in choices:
            child = self.module.derive_polarity_split(self.parent, mode, triage_relative_path="ST000001/unit.json",
                triage_sha256="a" * 64, triage_record_sha256=None, **options)
            self.assertEqual(child["status"], "ready")
            self.assertEqual(child["derived_from"]["parent_status"], "out_of_scope")
            self.assertEqual(self.module.polarity_split_shape_problems(child), [])

    def test_other_out_of_scope_evidence_and_questions_still_refuse(self):
        for cause in ("row", "member", "question", "gc", "srm", "prm", "sim", "di_ms", "imaging"):
            with self.subTest(cause=cause):
                parent = copy.deepcopy(self.parent)
                if cause == "row":
                    parent["excluded_rows"][0]["reason"] = "out_of_scope_ms1_only"
                elif cause == "member":
                    parent["excluded_members"].append({"member_path": "targeted.raw", "reason": "out_of_scope"})
                elif cause == "question":
                    parent["needs_person"].append({"code": "other", "question": "Unresolved?"})
                else:
                    parent["flags"].append({"code": cause, "certainty": "confirmed", "detail": "Out of scope."})
                choices, refusal = self.derive(parent=parent)
                self.assertEqual(choices, [])
                self.assertTrue(refusal)

    def test_own_polarity_pair_derives_once_each(self):
        docs = partner.partner_docs()
        for unit in (partner.POS, partner.NEG):
            docs[unit]["status"] = "out_of_scope"
        for unit, mode, other in ((partner.POS, "positive", partner.NEG), (partner.NEG, "negative", partner.POS)):
            choices, refusal = self.derive(parent=docs[unit], docs=docs)
            self.assertEqual(refusal, "")
            self.assertEqual(choices, [(mode, {"partner_unit_id": other})])

    def test_needs_person_derivation_keeps_existing_shape(self):
        parent = copy.deepcopy(self.parent)
        parent["status"] = "needs_person"
        child = self.module.derive_polarity_split(parent, "positive", triage_relative_path="ST000001/unit.json",
            triage_sha256="a" * 64, triage_record_sha256=None)
        self.assertNotIn("parent_status", child["derived_from"])
        self.assertEqual(set(child["derived_from"]), set(self.module.DERIVED_FROM_KEYS))


@unittest.skipUnless(split.contract.AVAILABLE, "Interactive and Catalog test modules unavailable")
class OutOfScopePlanTests(unittest.TestCase):
    def test_polarity_only_out_of_scope_parent_plans_two_children(self):
        fixture = split.PlanTests("test_a_unit_held_on_polarity_switching_alone_becomes_two_run_units")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        docs = split.switching_docs()
        docs[split.SPLIT_UNIT]["status"] = "out_of_scope"
        triage = split.write_triage(fixture.root, docs, fixture.code)
        manifest = fixture.manifest(triage)
        keys = {item.get("unit_key", item["unit_id"]) for item in manifest["units"]}
        self.assertTrue({f"{split.SPLIT_UNIT}-pos", f"{split.SPLIT_UNIT}-neg"} <= keys, manifest["exclusions"])
