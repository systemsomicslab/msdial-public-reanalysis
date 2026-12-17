"""Unit-level scope is a person's explicit decision, never inferred from answer text."""

import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from campaign import person_acquisition as person
from person_acquisition_fixture import canonical, digest, evidence


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.proposals = {f"{x}.mzml": {"member_path": f"{x}.mzML", "acquisition_type": "DDA"} for x in ("a", "b")}
        self.ready, self.sha = evidence(self.root, self.proposals)
        self.question = json.loads((self.root / "unit-synthetic.json").read_bytes())
        self.question_sha = digest((self.root / "unit-synthetic.json").read_bytes())

    def test_accept_unit_records_exact_mapping_and_hash(self):
        acceptance = person.make_acceptance(self.question, self.question_sha, all_shown=True)
        self.assertEqual(self.proposals, acceptance["accepted_by_input"])
        self.assertEqual(digest(canonical(self.proposals)), acceptance["mapping_sha256"])
        request = person.resolve_triage_request(self.ready, self.sha, self.root)
        self.assertEqual(set(self.proposals), set(request["by_input"]))

    def test_no_acceptance_including_negative_free_text_never_authorizes(self):
        acceptance = person.make_acceptance(self.question, self.question_sha, reject_all=True)
        for answer in ("No.", "Only A.", "はい", "Accept everything"):
            with self.subTest(answer=answer):
                with self.assertRaises(ValueError):
                    person.accepted_inputs({"answer": answer}, self.question_sha, self.proposals)
                self.assertEqual({}, person.accepted_inputs({"answer": answer, person.ACCEPTANCE_FIELD: acceptance}, self.question_sha, self.proposals))

    def test_partial_or_rejected_scope_cannot_produce_ready_override(self):
        for selected in (["a.mzml"], []):
            with self.subTest(selected=selected):
                ready, sha = evidence(self.root, self.proposals, selected=selected)
                with self.assertRaises(ValueError):
                    person.resolve_triage_request(ready, sha, self.root)

    def test_revision_cannot_silently_drop_an_accepted_input(self):
        changed = copy.deepcopy(self.ready)
        changed[person.DECISIONS_FIELD].pop("b.mzml")
        data = canonical(changed)
        (self.root / "unit-synthetic.r1.json").write_bytes(data)
        lines = (self.root / "review-log.jsonl").read_bytes().splitlines()
        revision = json.loads(lines[1])
        revision["new_decision_id"] = digest(data)
        (self.root / "review-log.jsonl").write_bytes(lines[0] + b"\n" + canonical(revision) + b"\n")
        with self.assertRaisesRegex(ValueError, "whole-unit acceptance"):
            person.resolve_triage_request(changed, digest(data), self.root)

    def test_changed_mapping_or_question_is_refused(self):
        acceptance = person.make_acceptance(self.question, self.question_sha, all_shown=True)
        for case in ("hash", "question", "type", "member", "extra"):
            with self.subTest(case=case):
                changed = copy.deepcopy(acceptance)
                if case == "hash":
                    changed["mapping_sha256"] = "0" * 64
                elif case == "question":
                    changed["question_decision_id"] = "0" * 64
                else:
                    if case == "extra":
                        changed["accepted_by_input"]["c.mzml"] = dict(self.proposals["a.mzml"])
                    else:
                        changed["accepted_by_input"]["a.mzml"]["acquisition_type" if case == "type" else "member_path"] = "SWATH" if case == "type" else "c.mzML"
                    changed["mapping_sha256"] = digest(canonical(changed["accepted_by_input"]))
                with self.assertRaises(ValueError):
                    person.accepted_inputs({person.ACCEPTANCE_FIELD: changed}, self.question_sha, self.proposals)

    def test_newer_unit_refusal_supersedes_old_approval(self):
        log = self.root / "review-log.jsonl"
        lines = log.read_bytes().splitlines()
        question = copy.deepcopy(self.question)
        question["rationale"] = "Synthetic follow-up question"
        new_question_bytes = canonical(question)
        new_question_sha = digest(new_question_bytes)
        (self.root / "unit-synthetic.r2.json").write_bytes(new_question_bytes)
        revision = {"seq": 3, "kind": "revision", "decision_id": self.sha, "supersedes": self.sha,
                    "new_decision_id": new_question_sha, "prev_sha256": digest(lines[-1])}
        refusal = {"seq": 4, "kind": "person_answer", "decision_id": new_question_sha,
                   "question_code": person.QUESTION_CODE, "channel": "conversation", "by": "Synthetic test only",
                   "answer": "SYNTHETIC ONLY: reject this unit", "prev_sha256": digest(canonical(revision)),
                   person.ACCEPTANCE_FIELD: person.make_acceptance(question, new_question_sha, reject_all=True)}
        changed = copy.deepcopy(self.ready)
        changed["rationale"] = "Agent incorrectly retained an old approval after refusal"
        changed_bytes = canonical(changed)
        changed_sha = digest(changed_bytes)
        (self.root / "unit-synthetic.r3.json").write_bytes(changed_bytes)
        latest = {"seq": 5, "kind": "revision", "decision_id": new_question_sha, "supersedes": new_question_sha,
                  "new_decision_id": changed_sha, "cause": {"kind": "person_answer", "seq": 4},
                  "prev_sha256": digest(canonical(refusal))}
        log.write_bytes(b"\n".join([*lines, canonical(revision), canonical(refusal), canonical(latest)]) + b"\n")
        for triage, sha in ((changed, changed_sha), (self.ready, self.sha)):
            with self.subTest(sha=sha):
                with self.assertRaisesRegex(ValueError, "newer acquisition answer"):
                    person.resolve_triage_request(triage, sha, self.root)

    def test_cli_requires_exact_question_and_unit_decision_without_writing(self):
        script = Path(__file__).resolve().parents[1] / "scripts" / "record-person-answer.py"
        spec = importlib.util.spec_from_file_location("test_record_acquisition_answer", script)
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        # Keep the unanswered original question current, and intercept all writes.
        (self.root / "unit-synthetic.r1.json").unlink()
        common = [str(self.root), "--unit", "unit-synthetic", "--question-code", "acquisition_unresolved",
                  "--by", "Synthetic test only", "--answer", "Synthetic test only"]
        with patch.object(cli.curated, "append_review_log", return_value={"seq": 3}) as append:
            for extra in ([], ["--decision-id", self.question_sha], ["--accept-unit"], ["--decision-id", "0" * 64, "--accept-unit"]):
                self.assertEqual(2, cli.main(common + extra))
                append.assert_not_called()
            self.assertEqual(0, cli.main(common + ["--decision-id", self.question_sha, "--accept-unit"]))
            self.assertEqual("all_shown", append.call_args.kwargs[person.ACCEPTANCE_FIELD]["mode"])


if __name__ == "__main__":
    unittest.main()
