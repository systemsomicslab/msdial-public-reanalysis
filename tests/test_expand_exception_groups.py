"""TL-XEMPTY: exceptions remain members of their explicitly named decision group."""

import copy
import json
import unittest

import test_expand_triage_spec as fixture


class ExceptionGroupTests(unittest.TestCase):
    def all_rows_by_exception(self):
        document = fixture.spec()
        group = document["groups"][0]
        group["match"] = {"sample_id": "not_a_sample"}
        for index in (0, 2):
            document["exceptions"].append({
                "id": f"row_{index}", "row": {"index": index}, "unit": fixture.U1,
                "group": "G1", "confidence": "high", "rationale": "Synthetic exact placement."})
        # Each Catalog table holds the same rows, including the other arm's rows.
        for index in (0, 2):
            document["exceptions"].append({
                "id": f"other_row_{index}", "row": {"index": index}, "unit": fixture.U2,
                "group": "G1", "confidence": "high", "rationale": "Synthetic other-arm placement."})
        return document

    def test_exception_only_group_counts_rows_and_resolves_flag_references(self):
        document = self.all_rows_by_exception()
        document["units"][fixture.U1]["flags"].append({
            "code": "other", "certainty": "suspected", "detail": "Synthetic group question.", "groups": ["G1"]})
        result = fixture.run(document)
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        payload = json.loads(result.payloads[fixture.U1])
        self.assertEqual(payload["flags"][-1]["row_indices"], [0, 2])
        self.assertEqual([row["rule_id"] for row in payload["rows"]], ["row_0", "row_2"])

    def test_exception_only_member_group_counts_members_and_question_paths(self):
        document = fixture.spec()
        group = next(g for g in document["groups"] if g["id"] == "M1")
        group["match"] = {"paths": ["not_present.mzML"]}
        document["exceptions"].append({
            "id": "qc_exception", "member": "HILIC_POS/QC_HILIC_pos.mzML", "group": "M1",
            "confidence": "high", "rationale": "Synthetic QC placement."})
        document["units"][fixture.U1]["needs_person"].append({
            "code": "other", "question": "Synthetic QC question?", "groups": ["M1"]})
        result = fixture.run(document)
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        payload = json.loads(result.payloads[fixture.U1])
        self.assertEqual(payload["needs_person"][-1]["member_paths"], ["HILIC_POS/QC_HILIC_pos.mzML"])

    def test_truly_empty_group_still_refuses(self):
        document = fixture.spec()
        group = copy.deepcopy(document["groups"][0])
        group.update(id="empty", match={"sample_id": "not_a_sample"})
        document["groups"].append(group)
        self.assertIn("X-EMPTY-GROUP", fixture.codes(fixture.run(document)))

    def test_ungrouped_exception_preserves_payload(self):
        document = fixture.spec()
        exception = document["exceptions"][0]
        group_id = exception.pop("group")
        group = next(g for g in document["groups"] if g["id"] == group_id)
        exception["disposition"] = copy.deepcopy(group["disposition"])
        exception["file"] = {**group["file"], **exception["file"]}
        expected = fixture.run(fixture.spec())
        actual = fixture.run(document)
        self.assertTrue(actual.ok, [f.as_dict() for f in actual.findings])
        for unit, payload in actual.payloads.items():
            self.assertEqual(fixture.ex.comparable(json.loads(payload)),
                             fixture.ex.comparable(json.loads(expected.payloads[unit])))

    def test_wrong_applies_to_group_still_refuses(self):
        document = fixture.spec()
        document["exceptions"][0]["group"] = "M1"
        self.assertIn("X-UNKNOWN-REF", fixture.codes(fixture.run(document)))
