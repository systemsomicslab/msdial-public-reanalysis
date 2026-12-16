"""Normal wrapper question -> synthetic scratch answer -> revision -> frozen plan request.

No author answer is recorded, no record-person-answer CLI is invoked, and no real model or data is run.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from campaign import curated
from campaign import person_acquisition as person
from person_acquisition_fixture import canonical, digest
from test_run_triage_agent import WrapperCase, te


class PersonAcquisitionWrapperTests(WrapperCase):
    def test_question_and_answer_revision_follow_the_normal_wrapper(self):
        accession, unit_id = "ST002747", "AN004454"
        member = te.build_good(accession)[unit_id]["rows"][0]["member_path"]
        proposals = {member: {"member_path": member, "acquisition_type": "DDA"}}
        specs = json.loads(self.specs.read_text(encoding="utf-8"))
        specs[accession]["phase"] = "post_preflight"
        unit = specs[accession]["units"][unit_id]
        unit.update(status="needs_person", flags=[{
            "code": "acquisition_unresolved", "certainty": "confirmed", "detail": "Synthetic Unknown acquisition"}],
            needs_person=[{"code": "acquisition_unresolved", "question": "SYNTHETIC ONLY: accept this input as DDA?",
                           person.DECISIONS_FIELD: proposals}])
        self.specs.write_text(json.dumps(specs), encoding="utf-8")
        code, [summary] = self.run_wrapper("ok")
        self.assertEqual((1, "hold"), (code, summary["verdict"]), summary)
        folder = self.triage_dir()
        question = folder / f"{unit_id}.json"
        answer = curated.append_review_log(folder, "person_answer", digest(question.read_bytes()),
                                           "2026-12-11T00:00:00Z", by="Synthetic wrapper tester (not the author)",
                                           question_code="acquisition_unresolved", channel="conversation",
                                           answer="SYNTHETIC TEST ONLY: accept the listed input as DDA.",
                                           acquisition_acceptance=person.make_acceptance(
                                               json.loads(question.read_bytes()), digest(question.read_bytes()), all_shown=True))
        unit.update(status="ready", needs_person=[])
        unit[person.DECISIONS_FIELD] = {
            key: {**item, "person_answer": {"seq": answer["seq"], "entry_sha256": digest(canonical(answer))}}
            for key, item in proposals.items()}
        self.specs.write_text(json.dumps(specs), encoding="utf-8")
        code, [summary] = self.run_wrapper("ok", "--revise", f"{unit_id}={answer['seq']}")
        self.assertEqual((0, "pass"), (code, summary.get("verdict")), summary)
        ready_path = folder / f"{unit_id}.r1.json"
        ready = json.loads(ready_path.read_bytes())
        request = person.resolve_triage_request(ready, digest(ready_path.read_bytes()), folder)
        self.assertEqual("DDA", request["by_input"][member.casefold()]["acquisition_type"])
        self.assertEqual(answer, request["by_input"][member.casefold()]["person_answer"]["entry"])
        self.assertEqual("pass", self.validate().verdict)
