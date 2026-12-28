"""Fail-closed person acquisition gates using only synthetic scratch artifacts."""

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import test_verify_inputs_and_acquisition as acq
from campaign import person_acquisition as person
from person_acquisition_fixture import evidence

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
        disposition = acq._disposition([])
        record = acq._record(
            path, "Unknown", "DDA", outcome="ok", console_acquisition_basis="person_answer",
            header_console_acquisition_type=None,
        )
        self.unit.preflight([record])
        self.unit.manifest["campaign_disposition"] = disposition
        self.set_scope("DDA")
        self.baseline = copy.deepcopy(self.unit.manifest)
        self.reset()

    def set_scope(self, kind, *, multi=False):
        folder = self.unit.root / f"evidence-{kind}"
        triage, sha = evidence(folder, {KEY: {"member_path": "folder/S0.mzML", "acquisition_type": kind}})
        request = person.resolve_triage_request(triage, sha, folder)
        decision = request["by_input"][KEY]
        self.disposition.update({REQUEST: request, RESULT: {
            "rule": RULE, "key_basis": request["key_basis"], "by_input": copy.deepcopy(request["by_input"]), "refused": []}})
        self.unit.manifest["project"]["repository_metadata"] = {"curated_selection": {
            "path": str(folder / "unit-synthetic.r1.json"), "triage_sha256": sha,
            REQUEST: copy.deepcopy(request), "rows_kept": triage["rows"]}}
        self.record.update(console_acquisition_type=kind, person_acquisition_decision={
            "rule": RULE, "input_key": KEY, **copy.deepcopy(decision), "ms2_evidence": "has_ms2"})
        if kind == "AIF" and not multi:
            self.disposition["aif_run_as_swath"] = {"rule": acq.verifier.AIF_AS_SWATH_RULE, "collision_energies": [30.0]}
            self.record.update(console_acquisition_type="SWATH", console_processing_basis=acq.verifier.AIF_AS_SWATH_BASIS,
                               ms2_collision_energies=[30.0])
        if hasattr(self, "rows"):
            self.rows[0]["acquisition_type"] = self.record["console_acquisition_type"]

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
                self.set_scope(kind)
                check = self.check()
                self.assertEqual(acq.verifier.WARN, check.status, check.detail)
                self.assertIn(RULE, check.detail)
                self.assertIn("Synthetic test reviewer", check.detail)
                self.assertEqual({"person_answer": 1}, check.evidence["sources"])

    def test_single_ce_person_aif_requires_the_swath_rule_and_matching_energy(self):
        for case in ("valid", "rule_missing", "rule_wrong", "basis_missing", "energy_missing", "energy_wrong", "multiple_energies", "native_aif"):
            with self.subTest(case=case):
                self.reset()
                self.set_scope("AIF")
                if case == "rule_missing":
                    self.disposition.pop("aif_run_as_swath")
                elif case == "rule_wrong":
                    self.disposition["aif_run_as_swath"]["rule"] = "not-approved"
                elif case == "basis_missing":
                    self.record.pop("console_processing_basis")
                elif case == "energy_missing":
                    self.record.pop("ms2_collision_energies")
                elif case == "energy_wrong":
                    self.record["ms2_collision_energies"] = [40.0]
                elif case == "multiple_energies":
                    self.record["ms2_collision_energies"] = [10.0, 30.0]
                elif case == "native_aif":
                    self.record["console_acquisition_type"] = self.rows[0]["acquisition_type"] = "AIF"
                check = self.check()
                self.assertEqual(acq.verifier.WARN if case == "valid" else acq.verifier.FAIL, check.status, check.detail)
                if case == "valid":
                    self.assertIn(acq.verifier.AIF_AS_SWATH_RULE, check.detail)
                    self.assertEqual("AIF", self.record["person_acquisition_decision"]["acquisition_type"])
                    self.assertEqual("Unknown", self.record["acquisition_mode"])
                elif case == "basis_missing":
                    self.assertIn("processing basis", check.detail)
                    self.assertIn(acq.verifier.AIF_AS_SWATH_BASIS, check.detail)
                elif case in ("energy_missing", "energy_wrong", "multiple_energies"):
                    self.assertIn("collision-energy sets differ: per-file", check.detail)
                    self.assertIn("binding single-CE SWATH rule", check.detail)
                elif case in ("rule_missing", "rule_wrong"):
                    self.assertIn("requires the single-CE SWATH rule:", check.detail)

    def test_run_triage_hash_must_match_request(self):
        self.unit.manifest["project"]["repository_metadata"]["curated_selection"]["triage_sha256"] = "0" * 64
        self.refused()

    def test_self_consistent_rewritten_request_is_not_independent_evidence(self):
        request = self.disposition[REQUEST]
        ref = request["by_input"][KEY]["person_answer"]
        ref["entry"]["answer"] = "Consistently rewritten embedded answer"
        ref["entry_sha256"] = digest(ref["entry"])
        self.disposition[RESULT]["by_input"] = copy.deepcopy(request["by_input"])
        self.record["person_acquisition_decision"].update(copy.deepcopy(request["by_input"][KEY]))
        self.unit.manifest["project"]["repository_metadata"]["curated_selection"][REQUEST] = copy.deepcopy(request)
        self.refused()

    def test_missing_original_evidence_holds_instead_of_warn(self):
        folder = self.unit.root / "evidence-DDA"
        (folder / "review-log.jsonl").unlink()
        check = self.check()
        self.assertEqual(acq.verifier.NOT_EVALUABLE, check.status, check.detail)
        self.assertTrue(check.blocks_run)

    def test_runner_copy_uses_original_evidence_directory(self):
        block = self.unit.manifest["project"]["repository_metadata"]["curated_selection"]
        original = Path(block["path"])
        copied = self.unit.root / "runner-copy.json"
        copied.write_bytes(original.read_bytes())
        block.update(path=str(copied), triage_record={"path": str(original.with_suffix(".record.json"))})
        self.assertEqual(acq.verifier.WARN, self.check().status)

    def test_changed_source_payload_fails_even_with_intact_frozen_request(self):
        path = Path(self.unit.manifest["project"]["repository_metadata"]["curated_selection"]["path"])
        path.write_bytes(path.read_bytes() + b" ")
        self.refused()

    def test_legacy_ms_levels_proof_does_not_rewrite_header(self):
        self.record.pop("has_ms2")
        self.record["ms_levels"] = [1, 2]
        self.record["person_acquisition_decision"]["ms2_evidence"] = "ms_levels"
        self.assertEqual(acq.verifier.WARN, self.check().status)
        self.assertNotIn("has_ms2", self.record)

    def test_split_child_rechecks_full_original_answer_then_filters_its_members(self):
        folder = self.unit.root / "evidence-child"
        triage, sha = evidence(folder, {
            KEY: {"member_path": "folder/S0.mzML", "acquisition_type": "DDA"},
            "sibling/s1.mzml": {"member_path": "sibling/S1.mzML", "acquisition_type": "SWATH"}})
        full = person.resolve_triage_request(triage, sha, folder)
        request = person.request_for_members(full, ["folder/S0.mzML"])
        self.disposition[REQUEST] = request
        self.disposition[RESULT]["by_input"] = copy.deepcopy(request["by_input"])
        self.record["person_acquisition_decision"].update(copy.deepcopy(request["by_input"][KEY]))
        self.unit.manifest["project"]["repository_metadata"]["curated_selection"] = {
            "path": str(folder / "unit-synthetic.r1.json"), "triage_sha256": sha, REQUEST: copy.deepcopy(request),
            "rows_kept": [triage["rows"][0]]}
        self.assertEqual(acq.verifier.WARN, self.check().status)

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
                    self.record["ms_levels"] = [1]
                    if legacy:
                        self.record.pop("console_acquisition_type")
                    self.refused()
        self.reset()
        self.record.pop("has_ms2")
        self.record["ms_levels"] = [1]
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

    def test_independent_extractor_cannot_deny_ms2_while_manifest_claims_it(self):
        for flag, levels in ((False, [1, 2]), (None, [1]), ({"value": False}, {"value": [1, 2]})):
            with self.subTest(flag=flag, levels=levels):
                self.reset()
                header = acq._extracted(self.rows[0]["file_path"], "Unknown")
                header["acquisition"].update(hasMs2=flag, msLevels=levels)
                self.unit.preflight([self.record], extractor=[header])
                self.assertIn("independent extractor header reports no MS2", self.refused().detail)

    def test_person_aif_does_not_bypass_multi_energy_safety_checks(self):
        for case in ("valid", "processing_basis", "console", "energies"):
            with self.subTest(case=case):
                self.reset()
                self.set_scope("AIF", multi=True)
                self.record.update(console_acquisition_type="AIF", ms2_collision_energies=[10.0, 20.0],
                                   console_processing_basis=acq.verifier.AIF_MULTI_CE_BASIS)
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


class UntargetedFromAPersonDecisionTests(unittest.TestCase):
    """ELIG-1 accepts untargeted_inferred_from_person_decided_acquisition (Interactive 0.5.87) only with the person's
    per-input decision behind every running input whose header gives no type, and never over a targeted declaration."""

    WARNING = "untargeted_inferred_from_person_decided_acquisition"
    PERSON, TYPED, OUT = "folder/S0.mzML", "folder/S1.mzML", "folder/S2.mzML"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.unit = acq.Unit(self.temp.name)
        person_file, typed_file, excluded_file = self.unit.inputs([self.PERSON, self.TYPED, self.OUT])
        self.unit.preflight([
            acq._record(person_file, "Unknown", "DDA", outcome="ok", console_acquisition_basis="person_answer",
                        header_console_acquisition_type=None),
            acq._record(typed_file, "DDA", "DDA", outcome="ok", console_acquisition_basis="header",
                        header_console_acquisition_type="DDA"),
            acq._record(excluded_file, "Unknown", None, outcome="ok", header_console_acquisition_type=None),
        ])
        for record in self.unit.manifest["raw_metadata_preflight"]["summary"]["per_file"]:
            record.update(has_ms1=True, has_ms2=True)
        disposition = acq._disposition([{"path": excluded_file, "reason": "acquisition_unresolved"}])
        disposition.update({
            "warnings": [self.WARNING],
            "untargeted_inference": {"basis": "person_decided_acquisition", "rule": self.WARNING,
                                     "person_decided_inputs": 1, "header_typed_inputs": 1},
            RESULT: {"rule": RULE, "key_basis": "path_relative_to_input_directory", "refused": [],
                     "by_input": {KEY: {"member_path": self.PERSON, "acquisition_type": "DDA"}}},
        })
        self.unit.manifest["campaign_disposition"] = disposition
        self.unit.manifest["project"].update({"untargeted": True, "repository_metadata": {"catalog_handoff": {
            "technical_settings": {"ion_mode": "Positive", "acquisition_mode": "Unknown", "untargeted": None}}}})

    @property
    def disposition(self):
        return self.unit.manifest["campaign_disposition"]

    @property
    def records(self):
        return self.unit.manifest["raw_metadata_preflight"]["summary"]["per_file"]

    def elig1(self):
        report = acq.verifier.Report(self.unit.root)
        acq.verifier.check_execution_allowed(report, self.unit.manifest, "")
        return acq._check(report, "ELIG-1")

    def refused(self, words):
        check = self.elig1()
        self.assertEqual(acq.verifier.FAIL, check.status, check.detail)
        self.assertIn(words, check.detail)

    def test_a_recorded_person_decision_beside_typed_headers_passes(self):
        self.assertEqual(acq.verifier.PASS, self.elig1().status, self.elig1().detail)

    def test_every_header_that_was_read_shows_ms1_and_ms2(self):
        """As Interactive asks: of the files that do not run and of an MS1-only file folded into the run too."""
        for index in (0, 1, 2):
            for change in ({"has_ms1": False}, {"has_ms2": False}, {"has_ms2": None, "ms_levels": None},
                           {"has_ms1": None, "has_ms2": None, "ms_levels": [2]}):
                with self.subTest(index=index, change=change):
                    before = dict(self.records[index])
                    self.records[index].update(change)
                    self.refused("MS1 and MS2")
                    self.records[index].clear()
                    self.records[index].update(before)
        self.records[1].update(has_ms1=None, has_ms2=None, ms_levels=[1, 2])
        self.assertEqual(acq.verifier.PASS, self.elig1().status, self.elig1().detail)
        self.records[2].update(outcome="failed", has_ms1=None, has_ms2=None)
        self.assertEqual(acq.verifier.PASS, self.elig1().status, self.elig1().detail)

    def test_the_inference_must_name_its_basis(self):
        for inference in (None, {}, "person_decided_acquisition", {"basis": "declared_acquisition"}):
            with self.subTest(inference=inference):
                self.disposition["untargeted_inference"] = inference
                self.refused("basis")

    def test_the_decision_must_have_entries_and_no_refusal(self):
        entries = self.disposition[RESULT]["by_input"]
        for change in ({"by_input": {}}, {"by_input": None}, {"refused": [{"input_key": KEY}]}, {"refused": None},
                       {"rule": "another_rule"},
                       {"by_input": {KEY: {"member_path": self.PERSON, "acquisition_type": "PRM"}}},
                       {"by_input": {KEY: "DDA"}}):
            with self.subTest(change=change):
                self.disposition[RESULT] = {"rule": RULE, "by_input": copy.deepcopy(entries), "refused": [], **change}
                self.refused("person_decided_acquisition")
        self.disposition.pop(RESULT)
        self.refused("person_decided_acquisition")

    def test_an_input_typed_by_neither_is_refused(self):
        self.records[1].update(acquisition_mode="Unknown", header_console_acquisition_type=None,
                               console_acquisition_basis="declaration")
        self.refused("S1.mzML")

    def test_an_entry_for_a_file_of_the_same_name_in_another_folder_types_nothing(self):
        by_input = self.disposition[RESULT]["by_input"]
        by_input["another/s0.mzml"] = by_input.pop(KEY)
        self.refused("S0.mzML")

    def test_an_input_without_a_record_is_refused(self):
        self.unit.inputs([self.PERSON, self.TYPED, "folder/S3.mzML"])
        self.refused("S3.mzML")

    def test_a_unit_that_lists_no_inputs_is_refused(self):
        self.unit.manifest["input_candidates"] = []
        self.refused("no running input")

    def test_a_targeted_declaration_is_refused(self):
        settings = self.unit.manifest["project"]["repository_metadata"]["catalog_handoff"]["technical_settings"]
        for mode in ("PRM", "MRM", "srm", "SIM", "Targeted", "LC-MRM/SRM", "targeted MS2", "dMRM", "scheduledMRM",
                     "Pseudotargeted", "Parallel reaction monitoring", "tMS2", "Something else"):
            with self.subTest(handoff=mode):
                settings["acquisition_mode"] = mode
                self.refused("targeted acquisition")
        settings["acquisition_mode"] = "Unknown"
        self.disposition["declared"] = {"acquisition_mode": "PRM"}
        self.refused("targeted acquisition")

    def test_a_study_whose_text_names_a_targeted_method_is_refused(self):
        handoff = self.unit.manifest["project"]["repository_metadata"]["catalog_handoff"]
        for text in ({"title": "Targeted quantification by PRM"}, {"description": "by parallel reaction monitoring"},
                     {"unit_attributes": {"ms method": ["LC-MS/MS (dMRM)"]}}, {"title": "targeted and untargeted"}):
            with self.subTest(text=text):
                handoff.update(title="", description="", unit_attributes={})
                handoff.update(text)
                self.refused("targeted method")
        handoff.update(title="Untargeted profiling", description="NIST SRM 1950, non-targeted", unit_attributes={})
        self.assertEqual(acq.verifier.PASS, self.elig1().status, self.elig1().detail)

    def test_the_acquisitions_that_name_no_targeted_method_pass(self):
        settings = self.unit.manifest["project"]["repository_metadata"]["catalog_handoff"]["technical_settings"]
        for mode in ("DDA", "dia", "AIF", "SWATH", "FullScan", "Unknown", "", None):
            with self.subTest(handoff=mode):
                settings["acquisition_mode"] = mode
                self.assertEqual(acq.verifier.PASS, self.elig1().status, self.elig1().detail)

    def test_a_split_part_is_held_to_its_own_inputs_under_its_parents_decision(self):
        parent = copy.deepcopy(self.unit.manifest)
        path = self.unit.root / "parent.json"
        part = self.unit.manifest
        part.pop("campaign_disposition")
        part["split_from"] = {"manifest_path": str(path)}
        part["input_candidates"] = part["input_candidates"][:1]
        path.write_text(json.dumps(parent), encoding="utf-8")
        self.assertEqual(acq.verifier.PASS, self.elig1().status, self.elig1().detail)

        parent["campaign_disposition"][RESULT]["by_input"] = {
            "folder/s1.mzml": {"member_path": self.TYPED, "acquisition_type": "DDA"}}
        path.write_text(json.dumps(parent), encoding="utf-8")
        part.pop("raw_metadata_preflight")
        self.refused("S0.mzML")


if __name__ == "__main__":
    unittest.main()
