"""Two-unit phase revisions: keep the sibling immutable, including under T-SPEC replay."""
import hashlib
import json
from pathlib import Path
import tempfile
import types
import unittest

import test_expand_triage_spec as expansion
import test_run_triage_agent as wrapper

ex, vt = expansion.ex, expansion.vt
ACC, UNITS = "ST000001", ("AN000001", "AN000002")


def specimen():
    return {"schema": "msdial-unit-triage-spec.v1", "accession": ACC, "phase": "pre_download",
        "structure": "Two synthetic independent units.",
        "evidence_sources": [{"source": "catalog_row", "detail": "Synthetic declarations."}],
        "groups": [{"id": "samples" + str(i), "applies_to": "rows", "match": {"sample_id": "S" + str(i)},
            "disposition": {"keep": unit}, "file": {"role": "sample", "ion_mode": "positive",
                "chromatography": "HILIC", "acquisition_mode": "DDA", "basis": "declared"},
            "evidence": [{"source": "catalog_row", "field": "raw_file", "value": "{raw_file}"}],
            "confidence": "high", "rationale": "Synthetic sample."} for i, unit in enumerate(UNITS, 1)],
        "exceptions": [], "units": {unit: {"status": "ready", "confidence": "high", "rationale": "Synthetic run.",
            "unit_technical": {"ion_mode": "positive", "chromatography": "HILIC", "acquisition_mode": "DDA"}}
            for unit in UNITS}}


def handoff(unit):
    index = UNITS.index(unit) + 1
    return {"schema": "msdial-repository-reanalysis-handoff.v1", "repository": "metabolomics_workbench",
        "accession": ACC, "analysis_unit_id": unit, "source_subrecord_id": unit,
        "technical_settings": {"ion_mode": "Positive", "chromatography": "HILIC", "acquisition_mode": "DDA"},
        "sample_metadata": [{"sample_id": f"S{index}", "raw_file": f"S{index}.mzML", "attributes": {}}],
        "files": [{"download_url": "https://repository.invalid/outer.zip"}],
        "download_scope": {"bundle_urls": [{"url": "https://repository.invalid/outer.zip"}]}, "class_proposal": None}


class UnitPhaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inputs = self.root / "inputs"
        for unit in UNITS:
            folder = self.inputs / unit
            folder.mkdir(parents=True)
            data = handoff(unit)
            (folder / "handoff.json").write_text(json.dumps(data), encoding="utf-8")
            (folder / "samples.json").write_text(json.dumps(data["sample_metadata"]), encoding="utf-8")
        (self.inputs / "outer.members.tsv").write_text(
            "archive\tpath\tsize\tcrc32\nouter.zip\tS1.mzML\t100\t00000001\nouter.zip\tS2.mzML\t100\t00000002\n", encoding="utf-8")
        self.spec = specimen()
        original = ex.expand(json.dumps(self.spec).encode(), ex.inputs_from_dir(self.inputs), expansion.CTX, spec_name=f"{ACC}.spec.json")
        self.assertTrue(original.ok)
        self.current = {unit: json.loads(data) for unit, data in original.payloads.items()}

    def revise(self, spec):
        context = ex.ExpansionContext(decided_at=expansion.CTX.decided_at, model="synthetic",
            skill_version=expansion.CTX.skill_version, revise=frozenset([UNITS[0]]), current=self.current)
        return ex.expand(json.dumps(spec).encode(), ex.inputs_from_dir(self.inputs), context, spec_name=f"{ACC}.spec.r1.json")

    def test_one_post_preflight_unit_keeps_the_siblings_phase_and_validates(self):
        self.spec["units"][UNITS[0]]["phase"] = "post_preflight"
        result = self.revise(self.spec)
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        payloads = {unit: json.loads(data) for unit, data in result.payloads.items()}
        self.assertEqual(payloads[UNITS[0]]["phase"], "post_preflight")
        self.assertEqual(ex.comparable(payloads[UNITS[1]]), ex.comparable(self.current[UNITS[1]]))
        folder = self.root / "payloads"
        folder.mkdir()
        for unit, data in result.payloads.items(): (folder / f"{unit}.json").write_bytes(data)
        listed = vt.read_listing(self.inputs / "outer.members.tsv")
        report = vt.validate(folder, vt.read_catalog(self.inputs), listed, payload_only=True)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])

    def test_an_unrelated_sibling_change_still_refuses_x_scope(self):
        self.spec["units"][UNITS[0]]["phase"] = "post_preflight"
        self.spec["units"][UNITS[1]]["rationale"] = "Unrequested change."
        result = self.revise(self.spec)
        self.assertTrue(any(f.code == "X-SCOPE" and f.unit == UNITS[1] for f in result.findings),
                        [f.as_dict() for f in result.findings])

    def test_top_level_phase_remains_the_default_and_invalid_override_refuses(self):
        self.spec["phase"] = "post_preflight"
        result = ex.expand(json.dumps(self.spec).encode(), ex.inputs_from_dir(self.inputs), expansion.CTX, spec_name=f"{ACC}.spec.json")
        self.assertTrue(result.ok)
        self.assertEqual({json.loads(data)["phase"] for data in result.payloads.values()}, {"post_preflight"})
        self.spec["units"][UNITS[0]]["phase"] = "not_a_phase"
        result = ex.expand(json.dumps(self.spec).encode(), ex.inputs_from_dir(self.inputs), expansion.CTX, spec_name=f"{ACC}.spec.json")
        self.assertTrue(any(f.code == "X-SCHEMA" for f in result.findings))


class UnitPhaseWrapperTests(wrapper.WrapperCase):
    def test_a_two_unit_revision_commits_and_replays_without_changing_the_sibling(self):
        paths = {}
        for unit in UNITS:
            path = self.tmp / (unit + ".handoff.json")
            path.write_text(json.dumps(handoff(unit)), encoding="utf-8")
            paths[unit] = path
        self.ports.catalog = types.SimpleNamespace(version="synthetic", units=lambda _: [{"unit_id": u} for u in UNITS],
            handoff=lambda unit: {"handoff_path": str(paths[unit])})
        self.ports.fetcher = None
        self.ports.lister = lambda *_: {"ok": True, "members": [{"path": f"S{i}.mzML", "size": 100, "crc32": f"{i:08X}"}
            for i in (1, 2)], "provenance": {"tool": {"name": "synthetic", "version": "1"}}}
        spec = specimen()
        self.specs.write_text(json.dumps({ACC: spec}), encoding="utf-8")
        code, [summary] = self.run_wrapper("ok", accessions=[ACC])
        self.assertEqual((code, summary.get("verdict")), (0, "pass"), summary)
        folder = self.triage_dir(ACC)
        old = {path.name: path.read_bytes() for path in folder.glob(UNITS[1] + "*")}
        cause = wrapper.curated.append_review_log(folder, "person_answer",
            hashlib.sha256((folder / f"{UNITS[0]}.json").read_bytes()).hexdigest(), wrapper.rta.now(),
            by="Synthetic Reviewer", question_code="triage_header_disagreement", answer="Synthetic header revision.", channel="test")
        spec["units"][UNITS[0]].update(phase="post_preflight", rationale="Synthetic header review changes only this unit.")
        self.specs.write_text(json.dumps({ACC: spec}), encoding="utf-8")
        code, [summary] = self.run_wrapper("ok", "--revise", f"{UNITS[0]}={cause['seq']}", accessions=[ACC])
        self.assertEqual((code, summary.get("verdict")), (0, "pass"), summary)
        self.assertEqual(self.validate(ACC).verdict, "pass")
        self.assertEqual({path.name: path.read_bytes() for path in folder.glob(UNITS[1] + "*")}, old)
