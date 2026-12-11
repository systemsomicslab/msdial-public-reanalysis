"""Fail-closed person acquisition gates using only synthetic scratch artifacts."""

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import test_verify_inputs_and_acquisition as acq


RULE = "header_unknown_decided_by_person_2026_12_11"
REQUEST = "person_decided_acquisition_request"
RESULT = "person_decided_acquisition"
KEY = "folder/s0.mzml"


def digest(entry):
    data = json.dumps(entry, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


class PersonGateRefusalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.unit = acq.Unit(self.temp.name)
        path = self.unit.inputs(["folder/S0.mzML"])[0]
        answer = {
            "seq": 1, "kind": "person_answer", "decision_id": "b" * 64,
            "question_code": "acquisition_unresolved", "channel": "conversation",
            "by": "Synthetic gate tester (not the author)",
            "answer": "SYNTHETIC TEST ONLY: accept this exact input as DDA.",
        }
        decision = {
            "member_path": "folder/S0.mzML", "acquisition_type": "DDA",
            "question_decision_id": answer["decision_id"],
            "person_answer": {"seq": 1, "entry_sha256": digest(answer), "entry": answer},
        }
        request = {
            "rule": RULE, "key_basis": "path_relative_to_input_directory",
            "triage_sha256": "a" * 64, "review_log_head_sha256": "c" * 64,
            "by_input": {KEY: copy.deepcopy(decision)},
        }
        disposition = acq._disposition([])
        disposition.update({REQUEST: request, RESULT: {
            "rule": RULE, "key_basis": request["key_basis"],
            "by_input": {KEY: copy.deepcopy(decision)}, "refused": [],
        }})
        record = acq._record(
            path, "Unknown", "DDA", outcome="ok", console_acquisition_basis="person_answer",
            header_console_acquisition_type=None,
            person_acquisition_decision={"rule": RULE, "input_key": KEY, **copy.deepcopy(decision)},
        )
        self.unit.preflight([record])
        self.unit.manifest["campaign_disposition"] = disposition
        self.baseline = copy.deepcopy(self.unit.manifest)
        self.reset()

    def reset(self):
        self.unit.manifest = copy.deepcopy(self.baseline)
        self.rows = self.unit.rows("DDA")

    @property
    def record(self):
        return self.unit.manifest["raw_metadata_preflight"]["summary"]["per_file"][0]

    @property
    def disposition(self):
        return self.unit.manifest["campaign_disposition"]

    def check(self, run_manifest=None):
        report = acq.verifier.Report(self.unit.root)
        acq.verifier.check_acquisition_type_is_the_headers(
            report, self.unit.manifest, "", self.rows, "", run_manifest=run_manifest)
        return acq._check(report, "ACQ-1")

    def refused(self):
        check = self.check()
        self.assertEqual(acq.verifier.FAIL, check.status, check.detail)
        self.assertIn("person acquisition decision refused", check.detail)
        return check

    def test_valid_decision_is_warn_for_each_supported_console_type(self):
        for kind in ("DDA", "SWATH", "AIF"):
            with self.subTest(kind=kind):
                self.reset()
                self.rows[0]["acquisition_type"] = kind
                self.record["console_acquisition_type"] = kind
                self.record["person_acquisition_decision"]["acquisition_type"] = kind
                for field in (REQUEST, RESULT):
                    self.disposition[field]["by_input"][KEY]["acquisition_type"] = kind
                check = self.check()
                self.assertEqual(acq.verifier.WARN, check.status, check.detail)
                self.assertIn(RULE, check.detail)
                self.assertIn("Synthetic gate tester", check.detail)
                self.assertEqual({"person_answer": 1}, check.evidence["sources"])

    def test_missing_or_null_console_type_cannot_enter_the_legacy_path(self):
        for binding in (True, False):
            for missing in (True, False):
                with self.subTest(binding=binding, missing=missing):
                    self.reset()
                    if not binding:
                        self.disposition.pop(REQUEST)
                        self.disposition.pop(RESULT)
                    if missing:
                        self.record.pop("console_acquisition_type")
                    else:
                        self.record["console_acquisition_type"] = None
                    self.assertIn("recorded console_acquisition_type", self.refused().detail)

    def test_typed_header_refused_with_or_without_the_modern_console_field(self):
        for method in ("DDA", "DIA", "SWATH", "AIF"):
            for legacy in (True, False):
                with self.subTest(method=method, legacy=legacy):
                    self.reset()
                    self.record.update(acquisition_mode=method, header_console_acquisition_type=method)
                    if legacy:
                        self.record.pop("console_acquisition_type")
                    self.refused()

    def test_ms2_must_be_explicitly_confirmed(self):
        for value in (False, None, "true"):
            for legacy in (True, False):
                with self.subTest(value=value, legacy=legacy):
                    self.reset()
                    self.record["has_ms2"] = value
                    if legacy:
                        self.record.pop("console_acquisition_type")
                    self.refused()
        self.reset()
        self.record.pop("has_ms2")
        self.refused()

    def test_claimed_input_requires_person_basis_even_on_a_legacy_record(self):
        for basis in (None, "header", "declaration"):
            for legacy in (True, False):
                with self.subTest(basis=basis, legacy=legacy):
                    self.reset()
                    self.record["console_acquisition_basis"] = basis
                    if legacy:
                        self.record.pop("console_acquisition_type")
                    self.refused()

    def test_claimed_input_without_any_records_is_an_explicit_failure(self):
        self.unit.manifest["raw_metadata_preflight"]["summary"]["per_file"] = []
        self.assertIn("raw-header record is missing", self.refused().detail)

    def test_claimed_input_missing_among_other_records_is_a_failure(self):
        other = str(self.unit.data / "other.mzML")
        self.unit.manifest["raw_metadata_preflight"]["summary"]["per_file"] = [acq._record(other, "DDA", "DDA")]
        self.assertIn("raw-header record is missing", self.refused().detail)

    def test_case_insensitive_relative_request_keys_still_claim_missing_records(self):
        request = self.disposition[REQUEST]["by_input"]
        request["FOLDER\\S0.MZML"] = request.pop(KEY)
        self.assertEqual(acq.verifier.WARN, self.check().status)
        self.unit.manifest["raw_metadata_preflight"]["summary"]["per_file"] = []
        self.refused()

    def test_missing_and_changed_answer_evidence_is_refused(self):
        for case in ("missing", "hash", "by", "answer", "channel", "question"):
            with self.subTest(case=case):
                self.reset()
                decision = self.disposition[REQUEST]["by_input"][KEY]
                ref = decision["person_answer"]
                if case == "missing":
                    decision.pop("person_answer")
                elif case == "hash":
                    ref["entry_sha256"] = "0" * 64
                elif case == "question":
                    decision["question_decision_id"] = "d" * 64
                else:
                    ref["entry"][case] = "tool" if case == "channel" else ""
                    ref["entry_sha256"] = digest(ref["entry"])
                self.refused()

    def test_missing_binding_result_or_per_file_evidence_is_refused(self):
        for case in ("request", "result", "applied", "per_file"):
            with self.subTest(case=case):
                self.reset()
                if case == "request":
                    self.disposition.pop(REQUEST)
                elif case == "result":
                    self.disposition.pop(RESULT)
                elif case == "applied":
                    self.disposition[RESULT]["by_input"] = {}
                else:
                    self.record.pop("person_acquisition_decision")
                self.refused()

    def test_csv_and_record_type_mismatches_are_refused(self):
        for case in ("csv", "record"):
            with self.subTest(case=case):
                self.reset()
                if case == "csv":
                    self.rows[0]["acquisition_type"] = "SWATH"
                else:
                    self.record["console_acquisition_type"] = "SWATH"
                self.refused()

    def test_independent_typed_extractor_record_is_refused(self):
        self.unit.preflight([self.record], extractor=[acq._extracted(self.rows[0]["file_path"], "DDA")])
        self.assertIn("extractor header gives DDA", self.refused().detail)

    def test_person_aif_does_not_bypass_multi_energy_safety_checks(self):
        for case in ("valid", "processing_basis", "console", "energies"):
            with self.subTest(case=case):
                self.reset()
                self.rows[0]["acquisition_type"] = "AIF"
                self.record.update(console_acquisition_type="AIF", ms2_collision_energies=[10.0, 20.0],
                                   console_processing_basis=acq.verifier.AIF_MULTI_CE_BASIS)
                self.record["person_acquisition_decision"]["acquisition_type"] = "AIF"
                for field in (REQUEST, RESULT):
                    self.disposition[field]["by_input"][KEY]["acquisition_type"] = "AIF"
                self.disposition["aif_multi_ce_run"] = {
                    "rule": acq.verifier.AIF_MULTI_CE_RULE, "collision_energies": [10.0, 20.0],
                }
                self.disposition["multi_energy_aif_console"] = {
                    "capability": acq.verifier.MULTI_ENERGY_AIF_CAPABILITY,
                    "available": True, "assembly_sha256": "e" * 64,
                }
                run_manifest = {"console": {"assembly_sha256": "e" * 64}}
                if case == "processing_basis":
                    self.record.pop("console_processing_basis")
                elif case == "console":
                    run_manifest = None
                elif case == "energies":
                    self.record.pop("ms2_collision_energies")
                check = self.check(run_manifest)
                expected = acq.verifier.WARN if case == "valid" else acq.verifier.FAIL
                self.assertEqual(expected, check.status, check.detail)

    def test_unrelated_or_nonbinding_request_preserves_declaration_warning(self):
        for case in ("absent", "other_folder", "not_applied"):
            with self.subTest(case=case):
                self.reset()
                self.record["console_acquisition_basis"] = "declaration"
                self.record.pop("person_acquisition_decision")
                if case == "absent":
                    self.disposition.pop(REQUEST)
                    self.disposition.pop(RESULT)
                elif case == "other_folder":
                    request = self.disposition[REQUEST]["by_input"]
                    request["another-folder/s0.mzml"] = request.pop(KEY)
                else:
                    self.disposition["applied"] = False
                check = self.check()
                self.assertEqual(acq.verifier.WARN, check.status, check.detail)
                self.assertEqual({"declaration": 1}, check.evidence["sources"])

    def test_unclaimed_legacy_and_ms1_records_keep_their_existing_verdicts(self):
        for method, basis, legacy, expected in (
            ("DDA", "header", True, acq.verifier.PASS),
            ("Unknown", "declaration", True, acq.verifier.WARN),
            ("Unknown", "folded_ms1_only", False, acq.verifier.WARN),
        ):
            with self.subTest(method=method, basis=basis, legacy=legacy):
                self.reset()
                self.disposition.pop(REQUEST)
                self.disposition.pop(RESULT)
                self.record.update(acquisition_mode=method, console_acquisition_basis=basis)
                if legacy:
                    self.record.pop("console_acquisition_type")
                if basis == "folded_ms1_only":
                    self.record["has_ms2"] = False
                check = self.check()
                self.assertEqual(expected, check.status, check.detail)

    def test_unclaimed_missing_records_remain_not_evaluable(self):
        request = self.disposition[REQUEST]["by_input"]
        request["another-folder/s0.mzml"] = request.pop(KEY)
        self.unit.manifest["raw_metadata_preflight"]["summary"]["per_file"] = []
        self.assertEqual(acq.verifier.NOT_EVALUABLE, self.check().status)

    def test_standalone_isolated_gate_warns_or_refuses_without_import_errors(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                self.reset()
                if legacy:
                    self.record.pop("console_acquisition_type")
                self.unit.csv(self.rows)
                workspace = self.unit.write()
                done = subprocess.run(
                    [sys.executable, "-B", "-I", str(acq._MODULE_PATH), str(workspace),
                     "--stage", "before-production", "--json"],
                    capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
                )
                self.assertIn(done.returncode, (0, 2), done.stderr)
                checks = [c for c in json.loads(done.stdout)["checks"] if c["check_id"] == "ACQ-1"]
                self.assertEqual(1, len(checks))
                expected = acq.verifier.FAIL if legacy else acq.verifier.WARN
                self.assertEqual(expected, checks[0]["status"], checks[0]["detail"])


if __name__ == "__main__":
    unittest.main()
