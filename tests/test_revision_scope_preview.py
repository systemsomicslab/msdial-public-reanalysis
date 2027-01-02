"""The in-session check catches shared text changing an unrevised unit, without widening scope."""
import copy
import dataclasses
import hashlib
import inspect
import json
from pathlib import Path
import types
import unittest

import test_revision_unit_phase as phase
import test_run_triage_agent as wrapper

rta = wrapper.rta
server = rta.load_module(wrapper.ROOT, rta.SPEC_SERVER_PATH)
ex = server.expander
ACC, UNITS = phase.ACC, phase.UNITS


def shared_spec():
    spec = phase.specimen()
    spec["groups"] = [spec["groups"][0]]
    spec["groups"][0]["id"] = "shared_samples"
    spec["groups"][0]["disposition"] = {"keep": list(UNITS), "shared_reason": "Synthetic shared reference sample."}
    for index, unit in enumerate(UNITS, 2):
        group = copy.deepcopy(phase.specimen()["groups"][0])
        group.update(id="own_" + unit, match={"sample_id": f"S{index}"}, disposition={"keep": unit})
        spec["groups"].append(group)
    return spec


def shared_handoff(unit):
    data = phase.handoff(unit)
    own = UNITS.index(unit) + 2
    data["sample_metadata"] = [{"sample_id": f"S{i}", "raw_file": f"S{i}.mzML", "attributes": {}} for i in (1, own)]
    return data


class ScopePreviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture = phase.UnitPhaseTests("runTest")
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        for unit in UNITS:
            data = shared_handoff(unit)
            folder = self.fixture.inputs / unit
            (folder / "handoff.json").write_text(json.dumps(data), encoding="utf-8")
            (folder / "samples.json").write_text(json.dumps(data["sample_metadata"]), encoding="utf-8")
        (self.fixture.inputs / "outer.members.tsv").write_text(
            "archive\tpath\tsize\tcrc32\n" + "".join(f"outer.zip\tS{i}.mzML\t100\t{i:08X}\n" for i in (1, 2, 3)), encoding="utf-8")
        self.spec = shared_spec()
        initial = ex.expand(json.dumps(self.spec).encode(), ex.inputs_from_dir(self.fixture.inputs),
            phase.expansion.CTX, spec_name=f"{ACC}.spec.json")
        self.assertTrue(initial.ok)
        self.current = {unit: json.loads(data) for unit, data in initial.payloads.items()}
        self.protected = {UNITS[1]: hashlib.sha256(ex.comparable(self.current[UNITS[1]])).hexdigest()}
        self.purpose = None
        self.out = self.fixture.root / "out"
        self.out.mkdir()
        self.path = self.out / f"{ACC}.spec.r1.json"

    def check(self):
        self.path.write_text(json.dumps(self.spec), encoding="utf-8")
        # On old code the check accepts the shared-text change: the regression fails for that reason, not a TypeError.
        extra = {"protected_unit_sha256": self.protected} if "protected_unit_sha256" in inspect.signature(server.check).parameters else {}
        if "purpose" in inspect.signature(server.check).parameters:
            extra["purpose"] = self.purpose
        return server.check(str(self.path), self.fixture.inputs, self.out, None, "2.2.0", **extra)

    def triaged_with(self, purpose):
        """The sibling's payload as a triage given an analysis purpose wrote it."""
        first = ex.expand(json.dumps(self.spec).encode(), ex.inputs_from_dir(self.fixture.inputs),
            dataclasses.replace(phase.expansion.CTX, purpose=purpose), spec_name=f"{ACC}.spec.json")
        self.assertTrue(first.ok)
        payload = json.loads(first.payloads[UNITS[1]])
        self.assertEqual(payload["purpose"], purpose)
        self.protected = {UNITS[1]: hashlib.sha256(ex.comparable(payload)).hexdigest()}

    def scope_findings(self):
        return [f["unit"] for f in self.check()["findings"] if f["code"] == "X-SCOPE"]

    def test_an_unrevised_unit_with_a_purpose_is_not_called_changed(self):
        """ST001738 and ST003387: every payload held the purpose, the check expanded with none, and no answer passed."""
        self.triaged_with("Synthetic purpose.")
        self.purpose = "Synthetic purpose."
        self.spec["units"][UNITS[0]]["rationale"] = "Synthetic answer changes only this unit."
        answer = self.check()
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(set(answer["counts"]), set(UNITS))

    def test_a_purpose_hides_no_change_of_an_unrevised_unit(self):
        self.triaged_with("Synthetic purpose.")
        self.purpose = "Synthetic purpose."
        self.spec["groups"][0]["rationale"] = "Person's answer wrongly copied into shared prose."
        self.assertEqual(self.scope_findings(), [UNITS[1]])

    def test_another_purpose_than_the_unrevised_units_is_a_change_of_it(self):
        self.triaged_with("Synthetic purpose.")
        for purpose in ("Another purpose.", None):
            with self.subTest(purpose=purpose):
                self.purpose = purpose
                self.assertEqual(self.scope_findings(), [UNITS[1]])

    def test_changed_shared_text_is_refused_in_session(self):
        answer = self.check()
        self.assertTrue(answer["ok"], answer)
        self.spec["groups"][0]["rationale"] = "Person's answer wrongly copied into shared prose."
        answer = self.check()
        self.assertFalse(answer["ok"], answer)
        self.assertTrue(any(f["code"] == "X-SCOPE" and f["unit"] == UNITS[1] for f in answer["findings"]))

    def test_answer_in_the_revised_units_own_field_passes(self):
        self.spec["units"][UNITS[0]]["rationale"] = "Synthetic answer changes only this unit."
        answer = self.check()
        self.assertTrue(answer["ok"], answer)

    def test_actual_unrevised_phase_or_flag_change_still_refuses(self):
        self.spec["units"][UNITS[1]]["phase"] = "post_preflight"
        answer = self.check()
        self.assertFalse(answer["ok"], answer)
        self.assertTrue(any(f["code"] == "X-SCOPE" for f in answer["findings"]))

    def test_modified_private_scope_fingerprint_refuses(self):
        path = self.fixture.root / "protected.json"
        scope = {"schema": "msdial-triage-preview-scope.v2", "protected_sha256": self.protected, "purpose": "Synthetic."}

        def read(value, tail=b""):
            data = json.dumps(value).encode()
            path.write_bytes(data + tail)
            return server.read_scope_context(path, hashlib.sha256(data).hexdigest())

        self.assertEqual(read(scope), (self.protected, "Synthetic."))
        self.assertEqual(read({**scope, "purpose": None}), (self.protected, None))
        with self.assertRaisesRegex(ValueError, "changed"):
            read(scope, b" ")
        with self.assertRaisesRegex(ValueError, "purpose that is not text"):
            read({**scope, "purpose": ["Synthetic."]})
        # A context without the purpose cannot say what the units were expanded with: refused, not read as none.
        for value in ({k: v for k, v in scope.items() if k != "purpose"}, {**scope, "schema": "msdial-triage-preview-scope.v1"}):
            with self.assertRaisesRegex(ValueError, "Invalid preview scope context"):
                read(value)

    def test_shared_group_notice_includes_exception_placed_items(self):
        current = copy.deepcopy(self.current)
        spec = copy.deepcopy(self.spec)
        spec["exceptions"] = [{"id": "one_item", "group": "shared_samples"}]
        for payload in current.values():
            payload["rows"][0]["rule_id"] = "one_item"
        notice = rta.shared_revision_groups(spec, current, {UNITS[0]})
        self.assertEqual(len(notice), 1)
        self.assertIn("shared_samples", notice[0])
        self.assertIn(UNITS[1], notice[0])


class ScopePreviewWrapperTests(wrapper.WrapperCase):
    def test_prompt_names_shared_group_and_real_checker_protects_the_sibling(self):
        self.revise_beside_a_sibling(None)

    def test_a_revision_beside_a_sibling_passes_when_the_triage_was_given_a_purpose(self):
        """The first triage's purpose reaches the check without being given again, as it reaches the final expansion."""
        self.revise_beside_a_sibling("Synthetic purpose.")

    def revise_beside_a_sibling(self, purpose):
        paths = {}
        for unit in UNITS:
            data = shared_handoff(unit)
            path = self.tmp / f"{unit}.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            paths[unit] = path
        self.ports.catalog = types.SimpleNamespace(version="synthetic", units=lambda _: [{"unit_id": u} for u in UNITS],
            handoff=lambda unit: {"handoff_path": str(paths[unit])})
        self.ports.fetcher = None
        self.ports.lister = lambda *_: {"ok": True, "members": [{"path": f"S{i}.mzML", "size": 100, "crc32": f"{i:08X}"} for i in (1, 2, 3)],
            "provenance": {"tool": {"name": "synthetic", "version": "1"}}}
        spec = shared_spec()
        self.specs.write_text(json.dumps({ACC: spec}), encoding="utf-8")
        code, [summary] = self.run_wrapper("ok", *(["--analysis-purpose", purpose] if purpose else []), accessions=[ACC])
        self.assertEqual((code, summary.get("verdict")), (0, "pass"), summary)
        folder = self.triage_dir(ACC)
        sibling = (folder / f"{UNITS[1]}.json").read_bytes()
        cause = wrapper.curated.append_review_log(folder, "person_answer",
            hashlib.sha256((folder / f"{UNITS[0]}.json").read_bytes()).hexdigest(), rta.now(),
            by="Synthetic Reviewer", question_code="other", answer="Synthetic unit-specific answer.", channel="test")
        spec["units"][UNITS[0]]["rationale"] = "Synthetic answer remains in its own unit."
        self.specs.write_text(json.dumps({ACC: spec}), encoding="utf-8")
        code, [summary] = self.run_wrapper("check", "--revise", f"{UNITS[0]}={cause['seq']}", accessions=[ACC])
        self.assertEqual((code, summary.get("verdict")), (0, "pass"), summary)
        session = Path(summary["session_dir"])
        # What the session itself was told: the wrapper accepts the revision whatever the check answered.
        record = json.loads((folder / f"{UNITS[0]}.r1.record.json").read_text(encoding="utf-8"))
        [call] = [c for c in record["tool_calls"] if c["tool"].endswith("__triage_spec_check")]
        answer = json.loads(json.loads((folder / call["result_path"]).read_text(encoding="utf-8"))["content"][0]["text"])
        self.assertTrue(answer["ok"], answer)
        prompt = (session / "harness/prompt.md").read_text(encoding="utf-8")
        self.assertIn("shared_samples", prompt)
        self.assertIn(UNITS[1], prompt)
        context = json.loads((session / "harness/revision-scope.json").read_bytes())
        self.assertEqual(set(context["protected_sha256"]), {UNITS[1]})
        self.assertEqual(context["purpose"], purpose)
        self.assertEqual(json.loads(sibling)["purpose"], purpose)
        self.assertNotIn("rationale", context)
        self.assertEqual((folder / f"{UNITS[1]}.json").read_bytes(), sibling)
