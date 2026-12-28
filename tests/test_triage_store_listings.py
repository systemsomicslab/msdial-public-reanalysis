"""TL-LIST: immutable store-listing supplements, synthetic providers and fake sessions only."""

import copy
import csv
import hashlib
import io
import json
from pathlib import Path
import urllib.parse
import types
from unittest import mock

import test_run_triage_agent as base

rta = base.rta


def store_result(members, digest="a" * 64):
    return {"ok": True, "members": members, "provenance": {
        "sha256": digest, "object_id": digest[:16], "installed_at": "2026-12-17T00:00:00Z",
        "version": "1.0.0", "validators": {"etag": "synthetic"}}}


class StoreListingTests(base.WrapperCase):
    def configure_store(self, kind="7z"):
        old_handoff = self.catalog.handoff
        # Resolve the fixture's actual archive label rather than assuming its URL spelling.
        listing_path = base.te.load("ST002747")[2]
        rows = list(csv.DictReader(io.StringIO(listing_path.read_text(encoding="utf-8")), delimiter="\t"))
        archive = rows[0]["archive"]
        objects = {}
        url = "https://example.org/ST002747/" + archive.rsplit(".", 1)[0] + "." + kind
        if kind == "objects":
            for index, row in enumerate(rows):
                object_url = "https://example.org/ST002747/raw/" + urllib.parse.quote(row["path"])
                objects[object_url] = store_result([{"archive": "", "path": row["path"], "size": int(row["size"]),
                    "crc32": row["crc32"], "crc32_source": "computed", "type": "file", "depth": 0,
                    "disposition": "extracted"}], hashlib.sha256(str(index).encode()).hexdigest())
        else:
            name = url.rsplit("/", 1)[-1]
            objects[url] = store_result([{**row, "archive": name, "size": int(row["size"]), "depth": 1,
                "type": "file", "disposition": "extracted", "crc32_source": "computed"} for row in rows])

        def handoff(unit):
            result = old_handoff(unit)
            path = Path(result["handoff_path"])
            data = json.loads(path.read_bytes())
            data["files"] = [{"download_url": address, "path": address.rsplit("/", 1)[-1], "role": "raw"}
                             for address in objects]
            data["download_scope"] = {"objects": [{"url": address} for address in objects]} if kind == "objects" else {
                "bundle_urls": [{"url": address} for address in objects]}
            Path(data["file_manifest_path"]).write_text(json.dumps(data["files"]), encoding="utf-8")
            path.write_text(json.dumps(data), encoding="utf-8")
            return result

        self.catalog.handoff = handoff
        self.ports.store_lister = lambda _repo, _acc, address: objects[address]
        return objects

    def test_first_triage_accepts_7z_tar_and_nonarchive_store_evidence(self):
        for kind in ("7z", "tar.gz", "objects"):
            with self.subTest(kind=kind):
                # Independent fixture per encoding; immutable decisions are never overwritten.
                fixture = StoreListingTests("runTest")
                fixture.setUp()
                try:
                    fixture.configure_store(kind)
                    code, [summary] = fixture.run_wrapper("ok")
                    self.assertEqual((code, summary.get("verdict")), (0, "pass"), summary)
                    record_path = next(fixture.triage_dir().glob("*.record.json"))
                    record = json.loads(record_path.read_bytes())
                    [item] = [item for item in record["inputs"] if item["role"] == "archive_listing"]
                    self.assertEqual(item["retrieval"]["method"], "download_store")
                    self.assertTrue(item["retrieval"]["objects"])
                    self.assertTrue(all(obj["sha256"] for obj in item["retrieval"]["objects"]))
                    if kind == "objects":
                        self.assertEqual(Path(item["path"]).name, "ST002747.objects.tsv")
                    listing = fixture.triage_dir() / item["path"]
                    scrub = rta.Scrubber.for_session(fixture.tmp, rta.operator_terms(["Quokka"]))
                    for offered in (fixture.triage_dir() / "inputs").rglob("*"):
                        if offered.is_file() and offered.suffix in {".tsv", ".md"}:
                            self.assertEqual(scrub.found(offered.read_text(encoding="utf-8")), [], offered.name)
                    listing.write_bytes(listing.read_bytes() + b" ")
                    report = fixture.validate()
                    self.assertTrue(any(f.check == "T-RECORD" and f.level == "error" for f in report.findings))
                finally:
                    fixture.tearDown()

    def test_remote_zip_listing_is_preferred_without_reading_store(self):
        self.ports.store_lister = mock.Mock(side_effect=AssertionError("Store must not be read"))
        code, [summary] = self.run_wrapper("ok")
        self.assertEqual((code, summary["verdict"]), (0, "pass"), summary)
        self.ports.store_lister.assert_not_called()

    def test_store_triage_handoffs_are_projected_for_release_without_rewriting_bound_originals(self):
        self.configure_store("7z")
        code, [summary] = self.run_wrapper("ok")
        self.assertEqual((code, summary.get("verdict")), (0, "pass"), summary)
        folder = self.triage_dir()
        originals = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
        handoffs = {name: data for name, data in originals.items() if name.endswith("/handoff.json")}
        self.assertTrue(handoffs)
        self.assertTrue(all(base.curated._holds_absolute_path(data) for data in handoffs.values()))
        # Only synthetic release metadata: no runner, ledger or campaign operation.
        (self.campaign / "campaign-manifest.json").write_text(json.dumps({
            "triage": {"directory": str(self.campaign / "triage")}}), encoding="utf-8")
        for label, workspace in (("relative", self.campaign), ("external", self.tmp / "unrelated-workspace")):
            bundle = self.tmp / ("release-" + label)
            index = base.curated.write_release(campaign_dir=self.campaign, out=bundle, workspace_root=workspace,
                                              approved_digest="sha256:" + base.curated.sha256_file(self.campaign / "campaign-manifest.json"))
            projected = {entry["name"]: entry for entry in index["triage_inputs"]}
            self.assertEqual(set(projected), {f"triage/ST002747/{name}" for name in handoffs})
            for name, original in handoffs.items():
                entry = projected[f"triage/ST002747/{name}"]
                released = (bundle / entry["release"]).read_bytes()
                self.assertEqual(entry["projection"], "release_projection")
                self.assertEqual(entry["original_sha256"], hashlib.sha256(original).hexdigest())
                self.assertEqual(entry["release_sha256"], hashlib.sha256(released).hexdigest())
                value = json.loads(released)
                for key, filename, _kind in rta._SIDECARS:
                    self.assertEqual(value[key], filename if label == "relative" else "<external>/" + filename)
                self.assertFalse(base.curated._holds_absolute_path(released))
            self.assertEqual(base.curated.release_redaction_findings(bundle), [])
            for name, original in originals.items():
                self.assertEqual((folder / name).read_bytes(), original, name)

    def test_an_archive_keeps_its_real_file_name_and_no_listing_replaces_another(self):
        # 2026-12-28: a triage names a member's archive by the name Interactive reads from the URL.
        for served, name in (("cells%20(pos).zip", "cells (pos).zip"), ("a+b.zip", "a+b.zip"), ("", "archive.zip"),
                             ("plain_1.zip", "plain_1.zip"), ("a%2Fb.zip", "a%2Fb.zip"), ("a%3F.zip", "a%3F.zip")):
            self.assertEqual(rta._archive_name(f"https://example.org/x/{served}?v=1"), name)
        folder = self.tmp / "listings"
        folder.mkdir()
        first = rta._listing_target(folder, "a_b.members.tsv", b"one")
        first.write_bytes(b"one")
        second = rta._listing_target(folder, "a_b.members.tsv", b"two")
        self.assertEqual((first.name, second.parent, second.exists()), ("a_b.members.tsv", folder, False))
        self.assertRegex(second.name, r"^a_b\.members-[0-9a-f]{12}\.tsv$")

    def test_a_listing_bound_under_the_older_archive_name_is_that_archives(self):
        folder = self.tmp / "bound"
        (folder / "AN000001").mkdir(parents=True)
        url, other = "https://example.org/cells%20pos.zip", "https://example.org/cells_pos.zip"
        (folder / "cells_pos.members.tsv").write_bytes(rta._listing_tsv("cells_pos.zip", [
            {"path": "S1.mzML", "size": 1, "crc32": "1"}]))
        bound = [rta.Offered("inputs/cells_pos.members.tsv", "listing", None, {"retrieval": {}})]
        lister = mock.Mock(return_value={"ok": False, "reason": "not_ready"})
        for urls, asked in (([url], []), ([url, other], [url])):
            (folder / "AN000001" / "handoff.json").write_text(json.dumps({
                "repository": "metabolomics_workbench", "files": [{"download_url": each} for each in urls]}), encoding="utf-8")
            lister.reset_mock()
            rta.offer_store_listings(folder, bound, lister, "ST000001")
            self.assertEqual([call.args[2] for call in lister.call_args_list], asked)

    def test_not_ready_store_offers_nothing(self):
        self.configure_store()
        self.ports.store_lister = lambda *_args: {"ok": False, "reason": "not_ready"}
        code, [summary] = self.run_wrapper("ok", "--dry-run")
        self.assertEqual(code, 0, summary)
        self.assertEqual(list((self.triage_dir() / "inputs").glob("*.tsv")), [])
        self.assertTrue(any("store listing refused" in note for note in summary["notes"]))

    def test_overlapping_listings_disagreeing_on_size_or_crc_refuse(self):
        for column, value in (("size", "11"), ("crc32", "00000002")):
            with self.subTest(column=column):
                paths = []
                for index in range(2):
                    fields = {"archive": "x.7z", "path": "sample.d/scan.bin", "size": "10", "crc32": "00000001"}
                    if index:
                        fields[column] = value
                    path = self.tmp / f"{column}-{index}.tsv"
                    path.write_bytes(rta._store_listing_tsv([fields]))
                    paths.append(path)
                report = base.vt.Report()
                base.vt.check_listing_agreement(report, paths)
                self.assertTrue(any(f.check == "T-RECORD" and f.level == "error" for f in report.findings))

    def test_a_vendor_folder_keeps_individual_member_identities(self):
        path = self.tmp / "vendor.tsv"
        path.write_bytes(rta._store_listing_tsv([
            {"archive": "x.zip", "path": "sample.d/one.bin", "size": 10, "crc32": "00000001"},
            {"archive": "x.zip", "path": "sample.d/two.bin", "size": 11, "crc32": "00000002"}]))
        report = base.vt.Report()
        base.vt.check_listing_agreement(report, [path])
        self.assertEqual(report.findings, [])


class StoreRevisionTests(base.WrapperCase):
    def test_a_listing_hold_revision_offers_and_binds_new_store_evidence_once(self):
        accession, unit = "ST000001", "AN000001"
        url = "https://repository.invalid/ST000001/deposit.7z"
        handoff = {"schema": "msdial-repository-reanalysis-handoff.v1", "repository": "metabolomics_workbench",
            "accession": accession, "analysis_unit_id": unit, "source_subrecord_id": "AN000001",
            "technical_settings": {"chromatography": "HILIC", "ion_mode": "Positive", "acquisition_mode": "DDA"},
            "sample_metadata": [{"sample_id": "S1", "raw_file": "S1.mzML", "attributes": {}}],
            "files": [{"download_url": url}], "download_scope": {"bundle_urls": [{"url": url}]},
            "class_proposal": None}
        path = self.tmp / "source-handoff.json"
        path.write_text(json.dumps(handoff), encoding="utf-8")
        self.ports.catalog = types.SimpleNamespace(version="synthetic", units=lambda _acc: [{"unit_id": unit}],
            handoff=lambda _unit: {"handoff_path": str(path)})
        self.ports.lister = None
        self.ports.fetcher = None
        spec = {"schema": "msdial-unit-triage-spec.v1", "accession": accession, "phase": "pre_download",
            "structure": "One synthetic declared run.", "evidence_sources": [{"source": "catalog_row", "detail": "Synthetic row."}],
            "groups": [{"id": "samples", "applies_to": "rows", "match": {"sample_id": "S1"},
                "file": {"role": "sample", "ion_mode": "positive", "chromatography": "HILIC", "acquisition_mode": "DDA", "basis": "declared"},
                "evidence": [{"source": "catalog_row", "field": "raw_file", "value": "{raw_file}"}],
                "disposition": {"keep": unit}, "confidence": "high", "rationale": "The declared synthetic sample."}],
            "exceptions": [], "units": {unit: {"status": "ready", "confidence": "high", "rationale": "One declared run.",
                "unit_technical": {"ion_mode": "positive", "chromatography": "HILIC", "acquisition_mode": "DDA"}}}}
        self.specs.write_text(json.dumps({accession: spec}), encoding="utf-8")
        code, [summary] = self.run_wrapper("ok", accessions=[accession])
        self.assertEqual((code, summary.get("verdict")), (1, "hold"), summary)
        folder = self.triage_dir(accession)
        old_digest = (folder / "inputs/digest.md").read_bytes()
        entries, problems = base.vt.read_review_log(folder)
        self.assertEqual(problems, [])
        cause = next(entry for entry in entries if entry["kind"] == "validator_verdict" and entry["verdict"] == "hold")
        self.ports.store_lister = lambda *_args: store_result([{"archive": "deposit.7z", "path": "S1.mzML", "size": 123,
            "crc32": "00000001", "crc32_source": "computed", "type": "file", "depth": 1, "disposition": "extracted"}])
        code, [summary] = self.run_wrapper("ok", "--revise", f"{unit}={cause['seq']}", accessions=[accession])
        self.assertEqual((code, summary.get("verdict")), (0, "pass"), summary)
        record = json.loads((folder / f"{unit}.r1.record.json").read_bytes())
        [listing] = [entry for entry in record["inputs"] if entry["role"] == "archive_listing"]
        self.assertEqual(listing["retrieval"]["method"], "download_store")
        self.assertEqual(record["derivation"]["digest"]["path"], "inputs/spec.r1/digest.md")
        self.assertEqual((folder / "inputs/digest.md").read_bytes(), old_digest)
        code, [summary] = self.run_wrapper("ok", "--revise", f"{unit}={cause['seq']}", accessions=[accession])
        self.assertEqual(code, 3, summary)
        self.assertIn("already caused a revision", str(summary))
