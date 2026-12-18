"""TL-NESTED: bind closed nested listings without treating their containers as raw inputs."""

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import test_expand_triage_spec as expansion
import test_triage_store_listings as store

rta, vt = store.rta, expansion.vt
UNIT, ACC = "AN000001", "ST000001"


def nested_members(*, raw=True):
    return [
        {"archive": "outer.zip", "path": "inner.zip", "size": 1000, "crc32": "00000001", "type": "file",
         "depth": 1, "disposition": "expanded_archive"},
        {"archive": "inner.zip", "path": "inner/S1.mzML" if raw else "inner/only.metdb", "size": 100,
         "crc32": "00000002", "type": "file", "depth": 2, "disposition": "extracted"},
    ]


def specimen(*, excluded=False):
    group = {"id": "samples", "applies_to": "rows", "match": {"sample_id": "S1"},
             "confidence": "high", "rationale": "Synthetic declaration."}
    if excluded:
        group["disposition"] = {"exclude": "not_in_archive", "detail": "Closed listing contains no raw file."}
    else:
        group.update(disposition={"keep": UNIT}, file={"role": "sample", "ion_mode": "positive", "chromatography": "HILIC",
            "acquisition_mode": "DDA", "basis": "declared"},
            evidence=[{"source": "catalog_row", "field": "raw_file", "value": "{raw_file}"}])
    unit = {"status": "excluded" if excluded else "ready", "confidence": "high", "rationale": "Synthetic run.",
            "unit_technical": {"ion_mode": "positive", "chromatography": "HILIC", "acquisition_mode": "DDA"}}
    if excluded:
        unit["exclusion"] = {"reason": "no_files", "detail": "Only a metdb, not raw data."}
    return {"schema": "msdial-unit-triage-spec.v1", "accession": ACC, "phase": "pre_download",
            "structure": "Synthetic nested deposit.", "evidence_sources": [{"source": "archive_listing", "detail": "Synthetic store listing."}],
            "groups": [group], "exceptions": [], "units": {UNIT: unit}}


class NestedTriageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.inputs = self.root / "inputs"
        (self.inputs / UNIT).mkdir(parents=True)
        handoff = {"repository": "metabolomics_workbench", "accession": ACC, "analysis_unit_id": UNIT,
                   "technical_settings": {"chromatography": "HILIC", "ion_mode": "Positive", "acquisition_mode": "DDA"}}
        (self.inputs / UNIT / "handoff.json").write_text(json.dumps(handoff), encoding="utf-8")
        (self.inputs / UNIT / "samples.json").write_text(json.dumps([{"sample_id": "S1", "raw_file": "S1.mzML", "attributes": {}}]), encoding="utf-8")
        self.listing = self.inputs / "outer.store.members.tsv"

    def expand(self, members, document=None):
        self.listing.write_bytes(rta._store_listing_tsv(members))
        data = json.dumps(document or specimen()).encode("utf-8")
        return expansion.ex.expand(data, expansion.ex.inputs_from_dir(self.inputs), expansion.CTX, spec_name=f"{ACC}.spec.json")

    def validate(self, result, *extra):
        folder = self.root / "payloads"
        folder.mkdir(exist_ok=True)
        for unit, payload in result.payloads.items():
            (folder / f"{unit}.json").write_bytes(payload)
        paths = [self.listing, *extra]
        return vt.validate(folder, vt.read_catalog(self.inputs), [member for path in paths for member in vt.read_listing(path)],
                           listing_files=paths, payload_only=True)

    def test_nested_member_expands_and_validates(self):
        result = self.expand(nested_members())
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        row = json.loads(result.payloads[UNIT])["rows"][0]
        self.assertEqual((row["member_path"], row["archive"]), ("inner/S1.mzML", "inner.zip"))
        report = self.validate(result)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])

    def test_closed_metdb_only_archive_has_no_raw_files(self):
        result = self.expand(nested_members(raw=False), specimen(excluded=True))
        self.assertTrue(result.ok, [f.as_dict() for f in result.findings])
        report = self.validate(result)
        self.assertEqual(report.verdict, "pass", [f.as_dict() for f in report.findings])
        self.assertEqual(json.loads(result.payloads[UNIT])["exclusion"]["reason"], "no_files")

    def test_missing_nested_parent_refuses_expansion(self):
        result = self.expand(nested_members()[1:])
        self.assertFalse(result.ok)
        self.assertTrue(any(f.code == "X-SCHEMA" and "parent container" in f.message for f in result.findings))

    def test_expanded_container_is_never_kept_as_raw(self):
        result = self.expand(nested_members())
        payload = json.loads(result.payloads[UNIT])
        payload["rows"][0]["member_path"] = "inner.zip"
        result.payloads[UNIT] = json.dumps(payload).encode("utf-8")
        report = self.validate(result)
        self.assertTrue(any(f.check == "T-FORMAT" and "container" in f.message for f in report.findings))

    def test_outer_inner_disagreement_refuses(self):
        result = self.expand(nested_members())
        outer = self.inputs / "outer.remote.members.tsv"
        outer.write_text("archive\tpath\tsize\tcrc32\nouter.zip\tinner.zip\t1000\tFFFFFFFF\n", encoding="utf-8")
        report = self.validate(result, outer)
        self.assertTrue(any(f.check == "T-RECORD" and "disagree" in f.message for f in report.findings))

    def test_store_supplements_unopened_remote_once_without_replacing_it(self):
        url = "https://repository.invalid/ST000001/outer.zip"
        path = self.inputs / UNIT / "handoff.json"
        handoff = json.loads(path.read_bytes())
        handoff["files"] = [{"download_url": url}]
        path.write_text(json.dumps(handoff), encoding="utf-8")
        remote = self.inputs / "outer.remote.members.tsv"
        remote.write_text("archive\tpath\tsize\tcrc32\nouter.zip\tinner.zip\t1000\t00000001\n", encoding="utf-8")
        before = remote.read_bytes()
        bound = [rta.Offered("inputs/outer.remote.members.tsv", "listing", None,
                            {"retrieval": {"method": "remote_central_directory", "tool": "synthetic", "url": url}})]
        added, notes = rta.offer_store_listings(self.inputs, bound,
            lambda *_args: store.store_result(nested_members()), ACC)
        self.assertEqual((len(added), notes), (1, []))
        self.assertEqual(remote.read_bytes(), before)
        forbidden = mock.Mock(side_effect=AssertionError("Closed listing must not be re-offered"))
        more, _ = rta.offer_store_listings(self.inputs, [*bound, *added], forbidden, ACC)
        self.assertEqual(more, [])
        forbidden.assert_not_called()
