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
