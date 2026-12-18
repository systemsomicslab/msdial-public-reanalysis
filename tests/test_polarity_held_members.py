"""TL-POL(b): described switching QC/blank members, without guessing absent metadata."""

import copy
import json
import tempfile
from pathlib import Path
import unittest

import test_campaign_polarity_split as split
import test_campaign_polarity_partner as partner
import test_expand_triage_spec as expansion
from campaign import curated


def held_member(path="QC_pool.raw", *, described=True):
    member = {"member_path": path, "archive": "synthetic.zip", "reason": "polarity_switching",
              "detail": "Synthetic switching method.", "confidence": "high", "rationale": "Synthetic QC metadata."}
    if described:
        member["file"] = {"role": "qc", "ion_mode": "switching", "chromatography": "RP", "acquisition_mode": "DDA",
                          "basis": "inferred", "evidence": [{"source": "archive_listing", "field": "path", "value": path}]}
    return member


def hxy_docs():
    docs = partner.partner_docs()
    for unit in (partner.POS, partner.NEG):
        payload = docs[unit]
        indices = [row["row_index"] for row in payload["excluded_rows"] if row["reason"] == "polarity_switching"]
        for row in payload["excluded_rows"]:
            if row["row_index"] in indices:
                row["reason"] = "ms1_only_no_msms"
        payload["flags"].append({"code": "ms1_only_excluded", "certainty": "confirmed", "detail": "Synthetic MS1 samples.",
                                 "row_indices": indices, "member_paths": []})
        payload["excluded_members"].extend([held_member("QC_pool_1.raw"), held_member("QC_pool_2.raw")])
        payload["needs_person"][0].update(row_indices=[], member_paths=["QC_pool_1.raw", "QC_pool_2.raw"])
    for unit, payload in docs.items():
        if unit in (partner.POS, partner.NEG):
            continue
        indices = []
        for row in payload["excluded_rows"]:
            if row.get("belongs_to_unit") in (partner.POS, partner.NEG):
                row.update(reason="ms1_only_no_msms", belongs_to_unit=None, detail="Synthetic MS1 samples are not run.")
                indices.append(row["row_index"])
        if indices:
            payload["flags"].append({"code": "ms1_only_excluded", "certainty": "confirmed", "detail": "Synthetic MS1 samples.",
                                     "row_indices": indices, "member_paths": []})
    return docs


class HeldMemberTests(unittest.TestCase):
    def setUp(self):
        self.module = curated.validator_module()
        self.parent = split.switching_docs()[split.SPLIT_UNIT]

    def child(self):
        return self.module.derive_polarity_split(self.parent, "positive", triage_relative_path="ST000001/unit.json",
            triage_sha256="a" * 64, triage_record_sha256=None)

    def test_described_member_is_derived_without_changing_rows(self):
        before = self.child()
        self.parent["excluded_members"].append(held_member())
        self.assertEqual(self.module.polarity_split_refusal(self.parent), "")
        after = self.child()
        self.assertEqual(after["rows"], before["rows"])
        qc = next(item for item in after["added_members"] if item["member_path"] == "QC_pool.raw")
        self.assertEqual((qc["role"], qc["ion_mode"], qc["acquisition_mode"]), ("qc", "switching", "DDA"))
        self.assertFalse(any(item["member_path"] == "QC_pool.raw" for item in after["excluded_members"]))
        schema = self.module.load_schema(self.module.SCHEMA_V2_ID)
        self.assertEqual(self.module.schema_errors(after, schema, schema), [])

    def test_undescribed_member_stays_excluded_and_is_recorded(self):
        self.parent["excluded_members"].append(held_member(described=False))
        self.assertEqual(self.module.polarity_split_refusal(self.parent), "")
        child = self.child()
        item = next(item for item in child["excluded_members"] if item["member_path"] == "QC_pool.raw")
        self.assertEqual(item["polarity_derivation"], "not_derived_missing_file_fields")
        self.assertFalse(any(item["member_path"] == "QC_pool.raw" for item in child["added_members"]))

    def test_other_person_question_and_incomplete_metadata_refuse(self):
        for cause in ("question", "file"):
            with self.subTest(cause=cause):
                parent = copy.deepcopy(self.parent)
                member = held_member()
                if cause == "question":
                    member["reason"] = "needs_person"
                else:
                    del member["file"]["role"]
                parent["excluded_members"].append(member)
                self.assertTrue(self.module.polarity_split_refusal(parent))

    def test_member_only_partner_pair_runs_once_each(self):
        docs = hxy_docs()
        for unit, mode, other in ((partner.POS, "positive", partner.NEG), (partner.NEG, "negative", partner.POS)):
            choices, refusal = self.module.polarity_derivations(docs[unit], docs)
            self.assertEqual((choices, refusal), ([(mode, {"partner_unit_id": other})], ""))
            child = self.module.derive_polarity_split(docs[unit], mode, triage_relative_path="ST000001/unit.json",
                triage_sha256="a" * 64, triage_record_sha256=None, **choices[0][1])
            self.assertEqual(child["rows"], [])
            self.assertEqual(len(child["added_members"]), 2)

    def test_expander_preserves_described_held_member_fields(self):
        document = expansion.spec()
        group = next(item for item in document["groups"] if item["id"] == "M1")
        group["disposition"] = {"exclude": "polarity_switching", "detail": "Synthetic switching QC."}
        group["file"]["ion_mode"] = "switching"
        result = expansion.run(document)
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        payload = json.loads(result.payloads[expansion.U1])
        member = next(item for item in payload["excluded_members"] if item["rule_id"] == "M1")
        self.assertEqual(member["file"]["role"], "qc")
        self.assertEqual(member["file"]["ion_mode"], "switching")
        self.assertTrue(member["file"]["evidence"])


class HxyValidatorTests(split._WithCode, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def write(self, docs):
        triage = partner.write_partner_triage(self.root, docs, self.code)
        folder = triage / split.cs.ACCESSION
        listing = folder / "inputs/archive-members.tsv"
        with listing.open("a", encoding="utf-8") as handle:
            handle.write("synthetic.zip\tQC_pool_1.raw\t100\t00000001\nsynthetic.zip\tQC_pool_2.raw\t101\t00000002\n")
        # Bind the augmented synthetic listing; no existing record is edited outside this fixture.
        for unit in docs:
            split.decision_records.write_record(folder / f"{unit}.json", self.code,
                inputs=[{"role": "archive_listing", "path": "inputs/archive-members.tsv"}])
        return folder

    def test_switching_qc_only_partner_children_pass_full_validation(self):
        docs = hxy_docs()
        folder = self.write(docs)
        module = curated.validator_module()
        children = []
        for unit in (partner.POS, partner.NEG):
            parent = folder / f"{unit}.json"
            choices, refusal = module.polarity_derivations(docs[unit], docs)
            self.assertEqual(refusal, "")
            mode, options = choices[0]
            child = module.derive_polarity_split(docs[unit], mode,
                triage_relative_path=f"{split.cs.ACCESSION}/{unit}.json", triage_sha256=curated.sha256_file(parent),
                triage_record_sha256=curated.sha256_file(curated.record_path(parent)), **options)
            path = self.root / f"{unit}-{mode}.polarity-split.json"
            path.write_text(json.dumps(child), encoding="utf-8")
            children.append(path)
        result = curated.run_validator(folder, polarity_split=children)
        self.assertEqual(result["verdict"], "pass", result)

    def test_single_polarity_qc_only_units_need_no_derivation(self):
        docs = hxy_docs()
        for unit, mode, number, other in ((partner.POS, "positive", 1, partner.NEG),
                                           (partner.NEG, "negative", 2, partner.POS)):
            payload = docs[unit]
            payload["status"] = "ready"
            payload["needs_person"] = []
            payload["flags"] = [flag for flag in payload["flags"] if flag["code"] != "polarity_switching"]
            payload["excluded_members"] = [item for item in payload["excluded_members"] if item["reason"] != "polarity_switching"]
            held = held_member(f"QC_pool_{number}.raw")
            member = {key: held[key] for key in ("member_path", "archive", "confidence", "rationale")}
            member.update(held["file"], ion_mode=mode)
            payload["added_members"] = [member]
            excluded = held_member(f"QC_pool_{3 - number}.raw", described=False)
            excluded.update(reason="belongs_to_other_unit", belongs_to_unit=other, detail="Synthetic other-polarity QC.")
            payload["excluded_members"].append(excluded)
            choices, refusal = curated.validator_module().polarity_derivations(payload, docs)
            self.assertEqual(choices, [])
            self.assertTrue(refusal)
        result = curated.run_validator(self.write(docs))
        self.assertEqual(result["verdict"], "pass", result)
