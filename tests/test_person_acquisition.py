"""Per-input person answers, triage -> plan -> binding disposition -> ACQ-1. All evidence is synthetic."""

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import test_verify_inputs_and_acquisition as acq
from campaign import curated
from campaign import person_acquisition as person
from person_acquisition_fixture import canonical, evidence
from test_validate_triage_v2 import te, vt
from test_verify_decision_log import vdl


class PersonAcquisitionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "triage" / "ST002747"
        self.docs = te.to_v2(te.build_good("ST002747"))
        self.unit, self.base = next(iter(self.docs.items()))
        self.row = self.base["rows"][0]
        self.row["acquisition_mode"] = "DDA"
        self.base["unit_technical"]["acquisition_mode"] = "DDA"
        self.proposals = {"folder/s0.mzml": {"member_path": self.row["member_path"], "acquisition_type": "DDA"}}
        self.triage, self.sha = evidence(self.folder, self.proposals, self.base)
        self.request = person.resolve_triage_request(self.triage, self.sha, self.folder)

    def validate(self):
        return vt.validate(self.folder, vt.read_catalog(te.fixture_dir("ST002747") / "catalog.json"),
                           vt.read_listing(te.load("ST002747")[2]), payload_only=True)

    def test_triage_accepts_bound_answer_and_refuses_absent_or_wrong_answer(self):
        report = self.validate()
        self.assertFalse([f for f in report.findings if f.unit == self.unit and f.level == "error"], report.as_dict())
        log = self.folder / "review-log.jsonl"
        log.unlink()
        report = self.validate()
        self.assertTrue(any(f.check == "T-ACQUISITION" for f in report.findings), report.as_dict())

    def test_question_is_a_blocking_flag_until_the_author_answers(self):
        (self.folder / f"{self.unit}.r1.json").unlink()
        (self.folder / "review-log.jsonl").unlink()
        report = self.validate()
        self.assertNotEqual("pass", report.unit_verdict(self.unit))
        self.assertIn("acquisition_unresolved", vt.BLOCKING_FLAGS)

    def test_structural_preview_never_passes_without_persisted_answer_evidence(self):
        (self.folder / "review-log.jsonl").unlink()
        preview = self.validate()
        self.assertEqual("hold", preview.unit_verdict(self.unit))
        self.assertTrue(any(f.check == "T-ACQUISITION" and f.level == "hold" for f in preview.findings))
        full = vt.validate(self.folder, vt.read_catalog(te.fixture_dir("ST002747") / "catalog.json"),
                           vt.read_listing(te.load("ST002747")[2]))
        self.assertTrue(any(f.check == "T-ACQUISITION" and f.level == "error" for f in full.findings))

    def test_duplicate_question_codes_are_refused_before_an_answer_can_be_shown(self):
        import importlib.util
        source = Path(__file__).resolve().parents[1] / "scripts/record-person-answer.py"
        spec = importlib.util.spec_from_file_location("person_acquisition_answer_preview", source)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        question = json.loads((self.folder / f"{self.unit}.json").read_bytes())
        question["needs_person"].append(copy.deepcopy(question["needs_person"][0]))
        with self.assertRaisesRegex(ValueError, "Only one"):
            module.questions(question)

    def test_old_code_trees_still_rederive_but_new_helpers_cannot_be_omitted(self):
        root = self.root / "snapshot"
        script = "scripts/expand-triage-spec.py"
        files = {script: b"VALUE = 'synthetic snapshot'\n",
                 **{name: b"{}\n" for name in vt.LEGACY_SPEC_CODE_TREE}}
        files["scripts/validate-triage.py"] = b"# synthetic old validator without extra dependencies\n"
        for name, data in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        from person_acquisition_fixture import digest
        record = {"path": script, "repo_commit": "a" * 40, "sha256": digest(files[script]),
                  "tree": {name: digest(files[name]) for name in vt.LEGACY_SPEC_CODE_TREE}}
        provenance = vt.Provenance(vt.CodeSource(root), None, None)
        module, why, _level = vt.load_code_module(provenance, record)
        self.assertIsNone(why)
        self.assertEqual("synthetic snapshot", module.VALUE)
        changed = b"# synthetic new validator reads person_acquisition\n"
        (root / "scripts/validate-triage.py").write_bytes(changed)
        record["tree"]["scripts/validate-triage.py"] = digest(changed)
        module, why, level = vt.load_code_module(vt.Provenance(vt.CodeSource(root), None, None), record)
        self.assertIsNone(module)
        self.assertEqual("error", level)
        self.assertIn("omits", why)

    def test_decision_log_refuses_a_changed_answer_reference(self):
        report = vdl.Report()
        vdl.check_review_log(report, vdl.Accession(self.folder), [])
        self.assertEqual("pass", report.verdict, report.findings)
        changed = copy.deepcopy(self.triage)
        changed[person.DECISIONS_FIELD]["folder/s0.mzml"]["person_answer"]["entry_sha256"] = "0" * 64
        (self.folder / f"{self.unit}.r1.json").write_bytes(canonical(changed))
        report = vdl.Report()
        vdl.check_review_log(report, vdl.Accession(self.folder), [])
        self.assertTrue(any(f["check"] == "L-ACQUISITION" for f in report.findings), report.findings)

    def test_plan_carries_exact_frozen_request(self):
        with patch.object(curated, "bound_listing", return_value={"problem": "", "listing": {}, "archive_listings": []}), \
                patch.object(curated, "catalog_rows", return_value=[]):
            entries, reason, detail = curated.unit_entries(
                accession_dir=self.folder, triage_root=self.folder.parent, unit_id=self.unit,
                validation={"verdict": "pass"}, catalog=None)
        self.assertIsNone(reason, detail)
        self.assertEqual(self.request, entries[0]["curated_selection"][person.REQUEST_FIELD])

    def gate(self, *, method="Unknown", has_ms2=True, mode="DDA", binding=True, record_basis=True, decided="DDA"):
        unit = acq.Unit(str(self.root / "gate"))
        paths = unit.inputs(["folder/S0.mzML"])
        decision = self.request["by_input"]["folder/s0.mzml"]
        record = acq._record(paths[0], method, decided, outcome="ok", has_ms2=has_ms2,
                             console_acquisition_basis=person.BASIS if record_basis else "header",
                             header_console_acquisition_type=method if method != "Unknown" else None,
                             person_acquisition_decision={"rule": person.RULE, "input_key": "folder/s0.mzml", **decision,
                                                          "ms2_evidence": "has_ms2"})
        record["has_ms2"] = has_ms2
        unit.preflight([record])
        disposition = acq._disposition([])
        if binding:
            disposition.update({person.REQUEST_FIELD: self.request, person.RESULT_FIELD: {
                "rule": person.RULE, "key_basis": person.KEY_BASIS, "by_input": self.request["by_input"], "refused": []}})
        unit.manifest["campaign_disposition"] = disposition
        unit.manifest["project"]["repository_metadata"] = {"curated_selection": {
            "path": str(self.folder / f"{self.unit}.r1.json"), "triage_sha256": self.sha,
            person.REQUEST_FIELD: self.request, "rows_kept": self.triage["rows"]}}
        unit.csv(unit.rows(mode))
        return acq._check(acq.verifier.verify(unit.write(), "before-production"), "ACQ-1")

    def test_gate_warns_never_passes_for_exact_decision(self):
        check = self.gate()
        self.assertEqual(acq.verifier.WARN, check.status, check.detail)
        self.assertIn(person.RULE, check.detail)
        self.assertIn("Synthetic test reviewer", check.detail)
        self.assertIn("SYNTHETIC TEST ONLY", check.detail)
        self.assertEqual({person.BASIS: 1}, check.evidence["sources"])

    def test_gate_refuses_typed_header_even_when_the_type_agrees(self):
        check = self.gate(method="DDA")
        self.assertEqual(acq.verifier.FAIL, check.status, check.detail)

    def test_gate_still_refuses_a_typed_header_contradiction(self):
        check = self.gate(method="DDA", mode="SWATH", decided="SWATH")
        self.assertEqual(acq.verifier.FAIL, check.status, check.detail)

    def test_gate_refuses_an_unknown_record_with_header_basis(self):
        check = self.gate(record_basis=False)
        self.assertEqual(acq.verifier.FAIL, check.status, check.detail)

    def test_gate_refuses_basis_without_binding_record(self):
        check = self.gate(binding=False)
        self.assertEqual(acq.verifier.FAIL, check.status, check.detail)

    def test_gate_refuses_type_mismatch(self):
        check = self.gate(mode="SWATH", decided="SWATH")
        self.assertEqual(acq.verifier.FAIL, check.status, check.detail)

    def test_gate_refuses_no_ms2(self):
        check = self.gate(has_ms2=False)
        self.assertEqual(acq.verifier.FAIL, check.status, check.detail)

    def test_child_request_filters_only_members_not_basenames(self):
        self.assertEqual(self.request, person.request_for_members(self.request, [self.row["member_path"]]))
        self.assertIsNone(person.request_for_members(self.request, ["not-the-same-folder/S0.mzML"]))

    def test_spec_expansion_preserves_question_and_decision_fields(self):
        import test_expand_triage_spec as expansion
        document = expansion.spec()
        document["phase"] = "post_preflight"
        entry = document["units"][expansion.U1]
        entry[person.DECISIONS_FIELD] = self.triage[person.DECISIONS_FIELD]
        entry["needs_person"] = [{"code": "acquisition_unresolved", "question": "Synthetic question",
                                  person.DECISIONS_FIELD: self.proposals}]
        result = expansion.run(document)
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        output = json.loads(result.payloads[expansion.U1])
        self.assertEqual(entry[person.DECISIONS_FIELD], output[person.DECISIONS_FIELD])
        self.assertEqual(self.proposals, output["needs_person"][0][person.DECISIONS_FIELD])
        source = Path(__file__).resolve().parents[1] / "scripts" / "expand-triage-spec.py"
        schema = json.loads((source.parent.parent / "schemas/msdial-unit-triage-spec.v1.json").read_text())
        self.assertIn(person.DECISIONS_FIELD, schema["$defs"]["unit"]["properties"])
        self.assertIn(person.DECISIONS_FIELD, schema["$defs"]["unit"]["properties"]["needs_person"]["items"]["properties"])
        self.assertIn("acquisition_unresolved", schema["$defs"]["question_code"]["enum"])
