"""Only wrapper-derived, lineage-scoped answer codes reach the in-session preview."""
import hashlib
import json
from pathlib import Path
import types
import unittest

import test_revision_unit_phase as phase
import test_run_triage_agent as wrapper

ACC, UNITS = phase.ACC, phase.UNITS
rta, vt = wrapper.rta, wrapper.vt
server = rta.load_module(wrapper.ROOT, rta.SPEC_SERVER_PATH)


class AnswerPreviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture = phase.UnitPhaseTests("runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.out = self.fixture.root / "out"
        self.out.mkdir()
        self.spec = self.fixture.spec
        self.spec["units"][UNITS[0]]["flags"] = [dict(code=code, certainty="suspected", detail="Synthetic question.")
            for code in ("ms1_only", "mixed_acquisition", "name_token_disputed")]
        self.path = self.out / (ACC + ".spec.r1.json")

    def check(self, answered=None):
        self.path.write_text(json.dumps(self.spec), encoding="utf-8")
        return server.check(str(self.path), self.fixture.inputs, self.out, None, "2.1.0",
                            preview_answered_codes=answered)

    def test_answered_flags_pass_but_an_unanswered_sibling_flag_still_refuses(self):
        self.assertFalse(self.check()["ok"])
        codes = {UNITS[0]: ["scope_ms1_only", "mixed_acquisition", "name_token_disputed"]}
        self.assertTrue(self.check(codes)["ok"])
        self.spec["units"][UNITS[1]]["flags"] = [dict(code="mixed_acquisition", certainty="suspected", detail="Unanswered.")]
        answer = self.check(codes)
        self.assertFalse(answer["ok"])
        self.assertTrue(any(f["code"] == "T-STATUS" and f["unit"] == UNITS[1] for f in answer["findings"]))

    def test_preview_answers_cannot_bypass_full_validation(self):
        with self.assertRaisesRegex(ValueError, "payload-only"):
            vt.validate(self.fixture.root, preview_answered_codes={UNITS[0]: ["ms1_only"]})

    def test_modified_private_answer_context_refuses(self):
        path = self.fixture.root / "answers.json"
        data = json.dumps({"schema": "msdial-triage-preview-answers.v1", "answered_codes": {UNITS[0]: ["mixed_acquisition"]}}).encode()
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        self.assertEqual(server.read_answer_codes(path, digest), {UNITS[0]: ["mixed_acquisition"]})
        path.write_bytes(data + b" ")
        with self.assertRaisesRegex(ValueError, "changed"):
            server.read_answer_codes(path, digest)

    def test_scope_ms1_only_answer_covers_flag_and_revision_drop_without_clearing_other_codes(self):
        payload = self.fixture.current[UNITS[0]]
        log = [{"kind": "person_answer", "decision_id": "ancestor", "question_code": "scope_ms1_only", "by": "Synthetic"},
               {"kind": "person_answer", "decision_id": "unrelated", "question_code": "mixed_acquisition", "by": "Synthetic"}]
        codes = vt.answered_codes("current", payload, {"current": "ancestor"}, log)
        self.assertEqual(codes, {"scope_ms1_only", "ms1_only"})
        before = json.loads(json.dumps(payload))
        before["flags"] = [dict(code="ms1_only", certainty="confirmed", detail="Synthetic flag.")]
        log[0]["seq"] = 1
        log.append({"kind": "revision", "new_decision_id": "current", "supersedes": "ancestor",
                    "cause": {"kind": "person_answer", "seq": 1}})
        report = vt.Report()
        vt.check_revision(report, UNITS[0], Path(UNITS[0] + ".r1.json"), "current", payload,
            {"ancestor": (Path(UNITS[0] + ".json"), before)}, {"current": "ancestor"}, log, [])
        self.assertFalse(report.findings, [f.as_dict() for f in report.findings])


class AnswerPreviewWrapperTests(wrapper.WrapperCase):
    def test_the_real_spec_server_gets_only_revised_units_answer_codes_not_prior_answer_text(self):
        paths = {}
        for unit in UNITS:
            path = self.tmp / (unit + ".handoff.json")
            path.write_text(json.dumps(phase.handoff(unit)), encoding="utf-8")
            paths[unit] = path
        self.ports.catalog = types.SimpleNamespace(version="synthetic", units=lambda _: [{"unit_id": u} for u in UNITS],
            handoff=lambda unit: {"handoff_path": str(paths[unit])})
        self.ports.fetcher = None
        self.ports.lister = lambda *_: {"ok": True, "members": [{"path": f"S{i}.mzML", "size": 100, "crc32": f"{i:08X}"}
            for i in (1, 2)], "provenance": {"tool": {"name": "synthetic", "version": "1"}}}
        spec = phase.specimen()
        first = spec["units"][UNITS[0]]
        first.update(status="needs_person", flags=[dict(code=code, certainty="suspected", detail="Synthetic flag.")
            for code in ("ms1_only", "mixed_acquisition", "name_token_disputed")], needs_person=[
            dict(code=code, question="Synthetic question.") for code in ("scope_ms1_only", "mixed_acquisition", "name_token_disputed")])
        self.specs.write_text(json.dumps({ACC: spec}), encoding="utf-8")
        code, [summary] = self.run_wrapper("ok", accessions=[ACC])
        self.assertEqual((code, summary.get("verdict")), (1, "hold"), summary)
        folder = self.triage_dir(ACC)
        decision = hashlib.sha256((folder / f"{UNITS[0]}.json").read_bytes()).hexdigest()
        for code in ("scope_ms1_only", "mixed_acquisition", "name_token_disputed"):
            cause = wrapper.curated.append_review_log(folder, "person_answer", decision, rta.now(), by="Synthetic Reviewer",
                question_code=code, answer="Current cause." if code == "name_token_disputed" else "Hidden earlier answer text.", channel="test")
        wrapper.curated.append_review_log(folder, "person_answer",
            hashlib.sha256((folder / f"{UNITS[1]}.json").read_bytes()).hexdigest(), rta.now(), by="Synthetic Reviewer",
            question_code="folder_header_disagreement", answer="Unrelated unit answer text.", channel="test")
        first.update(status="ready", needs_person=[], rationale="Only this unit's answered flags are settled.")
        self.specs.write_text(json.dumps({ACC: spec}), encoding="utf-8")
        code, [summary] = self.run_wrapper("check", "--revise", f"{UNITS[0]}={cause['seq']}", accessions=[ACC])
        self.assertEqual((code, summary.get("verdict")), (0, "pass"), summary)
        session = Path(summary["session_dir"])
        private = session / "harness/revision-answers.json"
        value = json.loads(private.read_bytes())
        self.assertEqual(value["answered_codes"], {UNITS[0]: ["mixed_acquisition", "ms1_only", "name_token_disputed", "scope_ms1_only"]})
        for path in session.joinpath("inputs").rglob("*"):
            if path.is_file():
                self.assertNotIn(b"Hidden earlier answer text", path.read_bytes())
                self.assertNotIn(b"Unrelated unit answer text", path.read_bytes())
        self.assertFalse(any(path.name == "review-log.jsonl" for path in session.rglob("*")))
        config = json.loads((session / "harness/mcp.json").read_bytes())["mcpServers"][rta.SPEC_SERVER]
        self.assertIn("--answered-codes-sha256", config["args"])
        records = json.loads((folder / (UNITS[0] + ".r1.record.json")).read_bytes())
        [call] = [item for item in records["tool_calls"] if item["tool"].endswith("triage_spec_check")]
        stored = json.loads((folder / call["result_path"]).read_bytes())
        result = json.loads(stored["content"][0]["text"])
        self.assertTrue(result["ok"], result)
