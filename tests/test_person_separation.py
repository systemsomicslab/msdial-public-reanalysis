"""Synthetic E1 scope and frozen release contract."""
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from campaign import curated, person_separation as ps, plan, schema4
import test_campaign_contract as contract


class SeparationTests(unittest.TestCase):
    def test_exact_unknown_pool(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                CREATE TABLE study(study_id, repository, accession);
                CREATE TABLE analysis_unit(unit_id, study_id, separation, acquisition_mode, chromatography,
                    instrument, ion_mode DEFAULT 'Negative', ion_mobility, untargeted, target_omics);
                CREATE TABLE raw_file(unit_id, path, role);
            """)
            self.assertEqual(len(set(ps.UNITS)), 8)
            for i, (repo, acc, uid) in enumerate(ps.UNITS):
                db.execute("INSERT INTO study VALUES(?,?,?)", (i, repo, acc))
                db.execute("INSERT INTO analysis_unit VALUES(?,?,'Unknown','Unknown',?,NULL,'Negative',NULL,NULL,NULL)",
                           (uid, i, ps.IC))
                db.execute("INSERT INTO raw_file VALUES(?, 'A.raw', ?)", (uid, plan.ANALYSIS_ROLES[0]))
            db.execute("INSERT INTO analysis_unit SELECT 'ce',study_id,separation,acquisition_mode,chromatography,"
                       "'6210',ion_mode,NULL,NULL,NULL FROM analysis_unit LIMIT 1")
            units = plan.select_units(db, "acquisition_unknown")
            self.assertEqual([u["unit_id"] for u in units], [r[2] for r in ps.UNITS])
            self.assertTrue(all(u[ps.FIELD]["unit_id"] == u["unit_id"] and u["analysis_paths"] for u in units))
            uid = units[0]["unit_id"]
            self.assertEqual(plan.select_units(db, "acquisition_unknown", [uid]), units[:1])
            db.execute("UPDATE study SET accession='MPST000022' WHERE study_id=0")
            self.assertFalse(plan.select_units(db, "acquisition_unknown", [uid]))
            db.execute("UPDATE analysis_unit SET acquisition_mode='DDA'")
            self.assertFalse(plan.select_units(db, "declared"))

    def test_schema4_and_release(self):
        identity = dict(repository="mb_post", accession="MPST000018", unit_id="b9f144cfdf2419dbae9d")
        fields = {k: dict(state="unknown", value="Unknown") for k in ("separation", "acquisition_mode")}
        fields["ion_mode"] = dict(state="decided", value="Negative")
        result = schema4.classify(fields, [], identity=identity, chromatography=ps.IC)
        self.assertEqual((result["status"], result["tier"]), ("candidate", "header_pending"))
        self.assertEqual(fields["separation"]["value"], "Unknown")
        for changed, chrom in [({"repository": "other"}, ps.IC), ({"unit_id": "ce"}, ps.IC), ({}, "CE")]:
            self.assertEqual(schema4.classify(fields, [], identity=identity | changed,
                                             chromatography=chrom)["status"], "excluded")
        unit = {**identity, ps.FIELD: result[ps.FIELD], "selection_basis": "acquisition_unknown",
                "separation": "Unknown", "chromatography": ps.IC, "acquisition_mode": "Unknown"}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "campaign-manifest.json"
            path.write_bytes(curated.canonical_json({"units": [unit]}))
            digest = plan.digest_of(path.read_bytes())
            def release(name):
                curated.write_release(campaign_dir=root, out=root / name, workspace_root=root, approved_digest=digest)
            release("out")
            released = json.loads((root / "out/campaign-manifest.release.json").read_bytes())
            self.assertEqual(released["units"][0][ps.FIELD], result[ps.FIELD])
            unit[ps.FIELD]["answer"] = "changed"
            path.write_bytes(curated.canonical_json({"units": [unit]}))
            with self.assertRaisesRegex(curated.TriageError, "approved digest"):
                release("bad")


@unittest.skipUnless(contract.AVAILABLE, "Interactive consumer checkout not available")
class HeaderContractTests(unittest.TestCase):
    """Real Interactive disposition code, synthetic records only. No extractor or download."""

    def decide(self, method="DDA", separation="LiquidChromatography", both=False, project=None):
        from msdial_app.raw_metadata_preflight import decide_disposition
        from msdial_app.repository_reanalysis import _summarize_raw_metadata

        repo, acc, uid = ps.UNITS[6 if both else 0]
        source = dict(repository=repo, accession=acc, unit_id=uid, separation="Unknown",
                      acquisition_mode="Unknown", chromatography=ps.IC, untargeted=True,
                      ion_mode="Both" if both else "Negative")
        records = []
        for polarity in (["Negative", "Positive"] if both else ["Negative"]):
            records.append({
                "schemaVersion": "msdial.raw-metadata.v1",
                "source": {"filePath": polarity + ".raw", "readerName": "SyntheticReader"},
                "acquisition": {
                    "polarity": {"value": polarity}, "separation": {"value": separation},
                    "method": {"value": method, "confidence": 0.3 if method == "Unknown" else 0.95,
                               "source": "SpectrumStatistics"},
                    "hasIonMobility": {"value": False}, "hasMs1": {"value": True},
                    "hasMs2": {"value": method != "FullScan"},
                    "msLevels": [1] if method == "FullScan" else [1, 2],
                },
            })
        summary = _summarize_raw_metadata(records)
        for entry in summary["per_file"]:
            entry.update(outcome="ok", format="raw")
        summary["coverage"] = dict(input_candidates=len(records), inspected=len(records), complete=True)
        return decide_disposition({
            "project": project or {**source, "analysis_unit_id": uid},
            "input_candidates": [entry["file"] for entry in summary["per_file"]],
            "raw_metadata_preflight": {"summary": summary, "extractor": {"sha256": "ab" * 32}},
            # A campaign record alone is not an Interactive authorization.
            **(ps.binding(source) if project is None else {}),
        })

    def test_interactive_handoff_to_preflight_without_an_execution_binding(self):
        from msdial_app import mcp_server as tools, repository_reanalysis as rr

        repo, acc, uid = ps.UNITS[0]
        settings = dict(separation="Unknown", chromatography=ps.IC, acquisition_mode="Unknown",
                        ion_mode="Negative", untargeted=True)
        handoff = {
            "schema": "msdial-repository-reanalysis-handoff.v1", "repository": repo,
            "accession": acc, "analysis_unit_id": uid, "technical_settings": settings,
            "blocking_reasons": ["technical_metadata:separation", "technical_metadata:acquisition_mode"],
            "files": [{"path": "Negative.raw", "download_url": "https://example.invalid/Negative.raw",
                       "size_bytes": 100, "role": "raw"}],
            "sample_metadata": [{"sample_id": "S1", "raw_file": "Negative.raw"}],
            "analysis_input_model": "synthetic",
            "analysis_inputs": [{"path": "Negative.raw", "kind": "file", "sample_id": "S1"}],
        }
        project, _ = tools._project_from_analysis_unit_handoff(handoff)
        self.assertEqual(project["selection_status"], "raw_metadata_required")
        self.assertEqual(tools._repository_download_blockers(project, {"confirmed": True}, 100, 200, True), [])
        current = {"project": project}
        self.assertEqual(rr._declared_technical(current)["separation"], "Unknown")
        skipped = self.decide(separation="Unknown", project=project)
        self.assertEqual((skipped["disposition"], skipped["reasons"]), ("skip", ["separation_unresolved"]))
        resolved = self.decide(project=project)
        self.assertEqual(resolved["disposition"], "run")
        rr._apply_disposition(current, resolved, resolved["assignments"])
        self.assertEqual(current["project"]["separation"], "LC-MS")
        self.assertEqual(handoff["technical_settings"]["separation"], "Unknown")
        self.assertEqual(handoff["technical_settings"]["acquisition_mode"], "Unknown")

    def test_record_alone_cannot_supply_missing_separation(self):
        result = self.decide(separation="Unknown")
        self.assertEqual((result["disposition"], result["reasons"]), ("skip", ["separation_unresolved"]))

    def test_header_rules(self):
        self.assertEqual(self.decide()["disposition"], "run")
        self.assertEqual(self.decide(both=True)["disposition"], "split")
        for method, separation, action, reason in (
            ("FullScan", "LiquidChromatography", "exclude", "acquisition_out_of_scope:FullScan"),
            ("Unknown", "LiquidChromatography", "skip", "acquisition_unresolved"),
            ("DDA", "CapillaryElectrophoresis", "exclude", "separation_out_of_scope:CE-MS"),
        ):
            with self.subTest(reason=reason):
                result = self.decide(method, separation)
                self.assertEqual((result["disposition"], result["reasons"]), (action, [reason]))
                self.assertFalse(result["assignments"])
