"""Schema-4 review policy, frozen scope, aliasing and read-only boundaries (synthetic data)."""

import gzip
import hashlib
import importlib.util
import json
import sqlite3
import sys
import tempfile
import types
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from campaign import schema4 as s


def fields(**changes):
    data = {"separation": "LC-MS", "acquisition_mode": "DDA", "ion_mode": "Positive",
            "ion_mobility": "Disabled", "fragmentation": "CID/HCD", "untargeted": "true"}
    return {k: {"value": v, "state": "decided", "level": "unit_structured", "rule_version": "test"}
            for k, v in (data | changes).items()}


class PolicyTests(unittest.TestCase):
    def test_supported_acquisitions(self):
        for mode in s.ACQUISITIONS:
            with self.subTest(mode=mode):
                self.assertEqual(s.classify(fields(acquisition_mode=mode), [])["tier"], "decided")
                self.assertEqual(s.classify(fields(acquisition_mode=mode), [])["status"], "candidate")

    def test_unknown_and_unknown_untargeted_are_header_pending(self):
        for name in ("acquisition_mode", "untargeted"):
            f = fields()
            f[name].update(value="Unknown" if name == "acquisition_mode" else "unknown", state="unknown", level=None)
            self.assertEqual(s.classify(f, [])["tier"], "header_pending")

    def test_every_contested_field_requires_review(self):
        for name in fields():
            f = fields()
            f[name].update(state="contested", value="Unknown")
            self.assertEqual(s.classify(f, [])["status"], "review", name)

    def test_non_lc_separations_never_admitted(self):
        for separation in ("GC-MS", "CE-MS", "IC-MS", "DI-MS", "SFC-MS", "NMR", "MALDI/imaging", "Unknown"):
            self.assertEqual(s.classify(fields(separation=separation), [])["status"], "excluded")

    def test_fullscan_targeted_modes_mobility_and_fragmentation_excluded(self):
        for mode in ("FullScan", "PRM", "Product-ion only", "MRM", "SRM", "SIM"):
            self.assertEqual(s.classify(fields(acquisition_mode=mode), [])["status"], "excluded")
        self.assertEqual(s.classify(fields(ion_mobility="Enabled"), [])["status"], "excluded")
        for fragmentation in ("OAD", "EAD", "ETD", "UVPD"):
            self.assertEqual(s.classify(fields(fragmentation=fragmentation), [])["status"], "excluded")

    def test_mixed_requires_subunit_review(self):
        self.assertEqual(s.classify(fields(acquisition_mode="Mixed"), [])["status"], "review")

    def test_targeted_evidence_levels(self):
        for level in ("unit_structured", "unit_text", "study_structured", "manual"):
            f = fields(untargeted="false")
            f["untargeted"]["level"] = level
            self.assertEqual(s.classify(f, [])["status"], "excluded")
        f["untargeted"]["level"] = "study_text"
        self.assertEqual(s.classify(f, [])["status"], "candidate")
        self.assertEqual(s.classify(f, [])["tier"], "study_text_targeted")

    def test_execution_and_historical_dispositions_differ(self):
        for code in ("campaign_done", "campaign_excluded", "fullscan_only", "no_supported_spectral_inputs"):
            self.assertEqual(s.classify(fields(), [{"code": code, "scope": "execution"}])["status"], "excluded")
        self.assertEqual(s.classify(fields(), [{"code": "campaign_done", "scope": "historical-campaign"}])["status"], "candidate")

    def test_unknown_review_disposition_fails_closed(self):
        self.assertEqual(s.classify(fields(), [{"code": "future_review_rule", "scope": "review"}])["status"], "review")
        self.assertEqual(s.classify(fields(), [{"code": "future_execution_rule", "scope": "execution"}])["status"], "excluded")

    def test_changed_scope_requires_fresh_class(self):
        for code in s.SCOPE_CHANGED:
            verdict = s.classify(fields(), [{"code": code, "scope": "review"}])
            self.assertEqual(verdict["status"], "candidate")
            self.assertEqual(verdict["class_scope"], "fresh_projection")
        self.assertEqual(s.classify(fields(), [])["class_scope"], "original_scope")

    def test_both_and_switching_split_on_existing_keys_and_contract(self):
        for mode in ("Both", "Switching"):
            parts = s.run_parts("canonical", fields(ion_mode=mode))
            self.assertEqual([p["unit_key"] for p in parts], ["canonical-pos", "canonical-neg"])
            self.assertEqual(parts[0]["polarity_split"]["sibling_unit_key"], "canonical-neg")
            self.assertEqual(parts[1]["polarity_split"]["parent_unit_id"], "canonical")
        for mode in ("Positive", "Negative"):
            self.assertEqual(s.run_parts("u", fields(ion_mode=mode)), [{"unit_key": "u", "ion_mode": mode}])

    def test_estimates_and_unknown_rates_are_explicit(self):
        self.assertEqual(s.estimate_hours("DDA", 81)["console_hours_min"], 1)
        self.assertEqual(s.estimate_hours("DIA", 36)["console_hours_min"], 1)
        self.assertEqual(s.estimate_hours("AIF", 30)["console_hours_max"], 2)
        self.assertEqual(s.estimate_hours("AIF", 30, 2)["console_hours_max"], 4)
        self.assertFalse(s.estimate_hours("Unknown", 0)["file_count_known"])

    def test_tier_precedes_size_and_large_aif_goes_last_inside_tier(self):
        units = [{"unit_id": key, "repository": "r", "accession": "a", "tier": tier,
                  "large_aif": large, "console_hours_max": hours}
                 for key, tier, large, hours in (("study", "study_text_targeted", False, 1),
                                                ("large", "decided", True, 30),
                                                ("header", "header_pending", False, 1),
                                                ("small", "decided", False, 100))]
        s.order_units(units)
        self.assertEqual([u["unit_id"] for u in units], ["small", "large", "header", "study"])

    def test_identity_or_parent_done_does_not_prove_execution_coverage(self):
        rows = [{"campaign": "earlier", "state": "done"}, {"campaign": "earlier", "state": "pending"}]
        self.assertEqual(s.history_reviews(rows), ["historical_scope_unverified"])
        self.assertEqual(s.history_reviews(rows[:1]), ["historical_scope_unverified"])
        self.assertFalse(s.history_reviews([{"state": "skipped", "terminal_reason": "operator_skip"}]))

    def test_primary_files_not_biological_sample_rows_drive_estimates(self):
        view = {"analysis_inputs": [{"path": "p.raw"}, {"path": "n.raw"}],
                "samples": [{"sample_id": "same", "raw_file": "p.raw", "ion_mode": "Positive"},
                            {"sample_id": "same", "raw_file": "n.raw", "ion_mode": "Negative"}]}
        estimate = s.execution_estimate(view, fields(ion_mode="Both"))
        self.assertEqual(estimate["estimated_files_min"], 2)
        self.assertEqual(estimate["estimated_files_max"], 2)
        switching = s.execution_estimate(view, fields(ion_mode="Switching"))
        self.assertEqual(switching["estimated_files_max"], 4)
        for row in view["samples"]:
            row.pop("ion_mode")
        ambiguous = s.execution_estimate(view, fields(ion_mode="Both"))
        self.assertEqual((ambiguous["estimated_files_min"], ambiguous["estimated_files_max"]), (2, 4))
        self.assertFalse(ambiguous["processed_file_count_known"])
        self.assertIsNone(s.execution_estimate({}, fields())["console_hours_max"])

    def test_all_cannot_substitute_for_missing_sample_identity(self):
        unit = {"raw_header": {"class_decision_required": True, "matched_members": 0,
                               "expected_members": 2, "partial": True,
                               "selected_members": [{"url": "https://example.test/archive", "member": "positive.wiff"}]}}
        identity = s.class_identity(unit)
        self.assertTrue(identity["mapping_required"])
        self.assertEqual(identity["selected_member_count"], 1)
        with self.assertRaisesRegex(ValueError, "Class All cannot resolve identity"):
            s.class_proposal(None, unit, "fresh_projection", "test")

    def test_objects_are_distinct_and_unknown_not_zero(self):
        unit = {"files": [{"url": "https://example.test/bundle", "size_bytes": 100, "role": "raw"}] * 2
                         + [{"url": "https://example.test/unknown", "size_bytes": 0, "role": "raw"},
                            {"url": "https://example.test/docs", "size_bytes": 9, "role": "documentation"}]}
        totals = s.object_totals(s.objects_for(unit))
        self.assertEqual(totals["distinct_objects"], 2)
        self.assertEqual(totals["known_bytes_lower_bound"], 100)
        self.assertEqual(totals["unknown_size_objects"], 1)

    def test_member_role_filter_and_conflicting_size(self):
        unit = {"files": [{"url": "https://example.test/a", "role": "raw", "size_bytes": n} for n in (10, 20)]}
        totals = s.object_totals(s.objects_for(unit))
        self.assertEqual(totals["conflicting_size_objects"], 1)
        self.assertEqual(totals["unknown_size_objects"], 1)
        self.assertEqual(totals["known_bytes_lower_bound"], 0)
        unit["download"] = {"role_filtered": {}}
        self.assertFalse(s.objects_for(unit))

    def test_bundle_members_and_shared_unit_claims_are_counted_once(self):
        first = {"files": [{"name": "a.raw", "url": "https://example.test/bundle", "size_bytes": 100, "role": "raw"},
                           {"name": "b.raw", "url": "https://example.test/bundle", "size_bytes": 900, "role": "raw"}],
                 "download": {"role_filtered": {"https://example.test/bundle": 900}}}
        objects = s.objects_for(first)
        s.merge_objects(objects, s.objects_for(first))
        totals = s.object_totals(objects)
        self.assertEqual(totals["distinct_objects"], 1)
        self.assertEqual(totals["known_bytes_lower_bound"], 1000)
        self.assertEqual(totals["conflicting_size_objects"], 0)

    def test_sciex_scan_dependency_survives_auxiliary_and_role_filter(self):
        unit = {"files": [{"name": "s.wiff", "url": "https://example.test/s.wiff", "size_bytes": 100, "role": "raw"},
                          {"name": "s.wiff.scan", "url": "https://example.test/s.wiff.scan", "size_bytes": 900, "role": "auxiliary"}],
                "download": {"role_filtered": {"https://example.test/s.wiff": 100}}}
        totals = s.object_totals(s.objects_for(unit))
        self.assertEqual((totals["distinct_objects"], totals["known_bytes_lower_bound"]), (2, 1000))


def fixture(path):
    c = sqlite3.connect(path)
    c.executescript("""
      CREATE TABLE schema_info(version); INSERT INTO schema_info VALUES(4);
      CREATE TABLE unit_alias(old_unit_id,canonical_unit_id,legacy_unit_json);
      INSERT INTO unit_alias VALUES('old','new','{}');
      CREATE TABLE study(study_id,repository,accession,title,description,public_url);
      INSERT INTO study VALUES('study','example','S1','title','','https://example.test');
      CREATE TABLE analysis_unit(unit_id,study_id); INSERT INTO analysis_unit VALUES('new','study');
      CREATE TABLE unit_projection(unit_id,source_hash);
      CREATE TABLE source_blob(source_hash,encoding,payload);
      CREATE TABLE unit_classification(unit_id,field,value,state,level,rule_version,candidates_json,conflicts_json,evidence_ids_json);
      CREATE TABLE unit_disposition(unit_id,code,scope,details_json);
      CREATE TABLE sample(unit_id,sample_pk,sample_id,raw_file,attributes_json);
      CREATE TABLE sample_attribute(sample_pk,field_name,raw_value);
      CREATE TABLE raw_file(unit_id,path,role,size_bytes,checksum,download_url,sample_id);
    """)
    raw = json.dumps({"sample_metadata": [{"sample_id": "new-sample", "raw_file": "new.mzML", "values": {}}],
                      "files": [{"name": "new.mzML", "url": "https://example.test/new.mzML", "role": "raw", "size_bytes": 10}]}).encode()
    sha = hashlib.sha256(raw).hexdigest()
    c.execute("INSERT INTO unit_projection VALUES('new',?)", (sha,))
    c.execute("INSERT INTO source_blob VALUES(?,'gzip-json-v1',?)", (sha, gzip.compress(raw)))
    for name, f in fields().items():
        c.execute("INSERT INTO unit_classification VALUES('new',?,?,?,?,?,'[]','[]','[]')",
                  (name, f["value"], f["state"], f["level"], f["rule_version"]))
    c.commit()
    c.close()


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "catalog-storage" / "catalog.sqlite"
        self.db.parent.mkdir()
        fixture(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_alias_reads_current_projection_without_writing(self):
        before = self.db.read_bytes()
        with closing(s.Reader(self.db)) as reader:
            self.assertEqual(reader.resolve("old"), "new")
            self.assertEqual(reader.unit("old")["unit_id"], "new")
            with self.assertRaises(sqlite3.OperationalError):
                reader.connection.execute("DELETE FROM analysis_unit")
        self.assertEqual(before, self.db.read_bytes())

    def test_projection_checksum_validated(self):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("UPDATE source_blob SET payload=?", (gzip.compress(b'{}'),))
            c.commit()
        with closing(s.Reader(self.db)) as reader, self.assertRaisesRegex(ValueError, "checksum"):
            reader.unit("new")

    def test_whole_transfer_includes_other_unit_members(self):
        raw = json.dumps({"files": [{"name": "other.raw", "url": "https://example.test/new.mzML",
                                     "size_bytes": 900, "role": "raw"}]}).encode()
        sha = hashlib.sha256(raw).hexdigest()
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("INSERT INTO analysis_unit VALUES('other','study')")
            c.execute("INSERT INTO unit_projection VALUES('other',?)", (sha,))
            c.execute("INSERT INTO source_blob VALUES(?,'gzip-json-v1',?)", (sha, gzip.compress(raw)))
            c.commit()
        with closing(s.Reader(self.db)) as reader:
            objects = reader.objects(reader.unit("new"))
            self.assertEqual(s.object_totals(objects)["known_bytes_lower_bound"], 910)
            self.assertEqual(s.object_totals(objects)["distinct_objects"], 1)

    def test_historical_done_needs_coverage_but_execution_disposition_excludes(self):
        ledger = self.root / "ledger.sqlite"
        with closing(sqlite3.connect(ledger)) as c:
            c.execute("CREATE TABLE unit(unit_key,catalog_unit_id,state)")
            c.executemany("INSERT INTO unit VALUES(?,?,?)", [("old-pos", "old", "done"), ("old-neg", "old", "pending")])
            c.commit()
        with closing(s.Reader(self.db)) as reader:
            result = s.review_plan(reader, purpose="test", interactive_pin={"version": "0.5.75", "commit": "x"}, ledgers=[ledger])
        self.assertFalse(result["units"])
        self.assertEqual(result["review"][0]["reasons"], ["historical_scope_unverified"])
        self.assertFalse(result["class_proposals"])
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("INSERT INTO unit_disposition VALUES('new','campaign_done','execution','{}')")
            c.commit()
        with closing(s.Reader(self.db)) as reader:
            result = s.review_plan(reader, purpose="test", interactive_pin={"version": "0.5.75", "commit": "x"}, ledgers=[ledger])
        self.assertEqual(result["excluded"][0]["reasons"], ["campaign_done"])

    def test_changed_scope_ignores_legacy_class_rows_unchanged_preserves_them(self):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("INSERT INTO sample VALUES('new','old-pk','original-sample','original.mzML','{}')")
            c.execute("INSERT INTO raw_file VALUES('new','original.mzML','raw',10,'','https://example.test/old','original-sample')")
            c.commit()
        module = types.ModuleType("msdial_repository_catalog.class_proposal")
        module.normalize_analysis_unit = lambda unit: unit
        with closing(s.Reader(self.db)) as reader, patch.dict(sys.modules, {"msdial_repository_catalog.class_proposal": module}):
            unit = reader.unit("new")
            original = reader.class_unit(unit, "original_scope")
            fresh = reader.class_unit(unit, "fresh_projection")
            self.assertEqual(original["samples"][0]["sample_id"], "original-sample")
            self.assertEqual(original["files"][0]["path"], "original.mzML")
            self.assertEqual(fresh["samples"][0]["sample_id"], "new-sample")
            self.assertEqual(fresh["files"][0]["path"], "new.mzML")

    def test_schema3_not_migrated(self):
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("UPDATE schema_info SET version=3")
            c.commit()
        before = self.db.read_bytes()
        with self.assertRaisesRegex(ValueError, "no migration"):
            s.Reader(self.db)
        self.assertEqual(before, self.db.read_bytes())

    def test_old_pin_and_missing_commit_refused(self):
        with closing(s.Reader(self.db)) as reader:
            for pin in ({"version": "0.5.72", "commit": "x"}, {"version": "0.5.75"}):
                with self.assertRaisesRegex(ValueError, "0.5.73"):
                    s.review_plan(reader, purpose="test", interactive_pin=pin)

    def test_ic_handoff_preserves_source_fields(self):
        uid = "b9f144cfdf2419dbae9d"
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE study SET repository='mb_post', accession='MPST000018'")
            for table in ("analysis_unit", "unit_classification", "unit_projection"):
                db.execute(f"UPDATE {table} SET unit_id=?", (uid,))
            db.execute("UPDATE unit_classification SET value='Unknown', state='unknown' "
                       "WHERE field IN ('separation', 'acquisition_mode')")
            raw = json.loads(gzip.decompress(db.execute("SELECT payload FROM source_blob").fetchone()[0]))
            raw = json.dumps({**raw, "chromatography": "IC_Anion exchage mode"}).encode()
            sha = hashlib.sha256(raw).hexdigest()
            db.execute("UPDATE source_blob SET source_hash=?, payload=?", (sha, gzip.compress(raw)))
            db.execute("UPDATE unit_projection SET source_hash=?", (sha,))
        with closing(s.Reader(self.db)) as reader, patch.object(s.Reader, "class_unit", return_value={
            "samples": [{"raw_file": "new.mzML"}], "analysis_inputs": [{"path": "new.mzML"}]}), patch.object(s, "class_proposal", return_value={
            "kind": "abstention", "scope": "original_scope", "proposal_id": "fresh", "assignment_count": 1,
            "requires_approval": True, "approved": False, "proposal": {"status": "proposed"}}):
            output = self.root / "review"
            result = s.write_review(reader, output, purpose="test", interactive_pin={"version": "0.5.75", "commit": "x"})
            self.assertEqual(result["units"][0]["tier"], "header_pending")
            handoff = json.loads((output / f"handoffs/{uid}.json").read_bytes())
            self.assertEqual(handoff["technical_settings"]["separation"], "Unknown")
            self.assertEqual(handoff["technical_settings"]["acquisition_mode"], "Unknown")
            self.assertEqual(handoff["person_decided_separation_request"]["campaign_separation"], "LC-MS")

    def test_dry_run_has_no_approval_and_fresh_digest(self):
        with closing(s.Reader(self.db)) as reader, patch.object(s.Reader, "class_unit", return_value={
            "samples": [{"raw_file": "new.mzML"}], "analysis_inputs": [{"path": "new.mzML"}]}), patch.object(s, "class_proposal", return_value={
            "kind": "abstention", "scope": "original_scope", "proposal_id": "fresh", "assignment_count": 1,
            "requires_approval": True, "approved": False, "proposal": {"status": "proposed"}}):
            output = self.root / "review"
            result = s.write_review(reader, output, purpose="test", interactive_pin={"version": "0.5.75", "commit": "x"})
            self.assertEqual(result["units"][0]["class_decision"]["proposal_id"], "fresh")
            self.assertIsNone(result["approval"])
            self.assertFalse(result["execution_allowed"])
            self.assertFalse(list(self.root.rglob("ledger.sqlite")))
            handoff = json.loads((output / "handoffs/new.json").read_text())
            self.assertIn("review", handoff["schema"])
            self.assertEqual(handoff["classification"]["acquisition_mode"]["state"], "decided")
            self.assertEqual(handoff["classification"]["acquisition_mode"]["level"], "unit_structured")
            with self.assertRaisesRegex(ValueError, "already exists"):
                s.write_review(reader, output, purpose="test", interactive_pin={"version": "0.5.75", "commit": "x"})

    def test_wal_ledger_alias_and_terminal_outcome(self):
        path = self.root / "ledger.sqlite"
        writer = sqlite3.connect(path)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE unit(unit_key,catalog_unit_id,state)")
        writer.execute("INSERT INTO unit VALUES('old','old','done')")
        writer.commit()
        try:
            with closing(s.Reader(self.db)) as reader:
                rows, snapshots = s.ledger_rows([path], reader)
                self.assertEqual(rows[0]["canonical_unit_id"], "new")
                self.assertIn("mode=ro", snapshots[0]["read_mode"])
                self.assertEqual(writer.execute("PRAGMA user_version").fetchone()[0], 0)
        finally:
            writer.close()

    def test_cli_writes_only_review_and_refuses_approval(self):
        from campaign import plan, ports

        path = Path(__file__).resolve().parents[1] / "scripts" / "campaign-runner.py"
        spec = importlib.util.spec_from_file_location("schema4_runner_cli", path)
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        interactive = self.root / "interactive"
        (interactive / "msdial_app").mkdir(parents=True)
        (interactive / "msdial_app/__init__.py").write_text('__version__ = "0.5.75"\n')
        catalog = self.root / "catalog-code"
        package = catalog / "src/msdial_repository_catalog"
        package.mkdir(parents=True)
        for name in ("class_selection.py", "class_proposal.py"):
            (package / name).write_text("# synthetic Class API\n")
        before = self.db.read_bytes()
        with patch.object(ports, "git_state", return_value={"commit": "test-commit", "dirty": False}), \
             patch.object(s.Reader, "class_unit", return_value={"samples": [{"raw_file": "new.mzML"}]}), \
             patch.object(s, "class_proposal", return_value={
                 "kind": "abstention", "scope": "original_scope", "proposal_id": "fresh", "assignment_count": 1,
                 "requires_approval": True, "proposal": {"status": "proposed"}}):
            args = cli.parser().parse_args(["--interactive-root", str(interactive), "--catalog-root", str(catalog),
                                            "plan-schema4", "--catalog", str(self.db), "--purpose", "test",
                                            "--out", str(self.root / "review-cli")])
            self.assertEqual(cli.command_plan_schema4(args), 0)
        result = json.loads((self.root / "review-cli/manifest.json").read_text())
        self.assertTrue(any("cannot be approved" in problem for problem in plan.approval_problems(result, [])))
        self.assertTrue(result["pins"]["catalog"]["class_code_sha256"])
        self.assertEqual(before, self.db.read_bytes())
        self.assertFalse(list(self.root.rglob("ledger.sqlite")))


if __name__ == "__main__":
    unittest.main()
