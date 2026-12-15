"""Portable, byte-bound header facts from synthetic read-only sources."""
import contextlib
import hashlib
import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from header_evidence import QUESTION, header_facts, read_event


def fixture(root, unit="AN004454", seq=1):
    workspace = root / unit
    preflight = workspace / "provenance/raw-metadata-preflight.json"
    preflight.parent.mkdir(parents=True, exist_ok=True)
    field = lambda v: {"value": v, "evidence": "Observed headers C:\\Users\\Private\\x secret@example.test"}
    preflight.write_text(json.dumps([{"source": {"filePath": str(workspace / "raw/data/QC.mzML"),
                                               "operator": "Private"}, "acquisition": {
        "method": field("Unknown"), "polarity": field("Positive"), "hasMs1": field(True), "hasMs2": field(True)}}]))
    ledger = root / "ledger.sqlite"
    with contextlib.closing(sqlite3.connect(ledger)) as c, c:
        c.executescript("CREATE TABLE IF NOT EXISTS campaign(campaign_id TEXT);"
                        "CREATE TABLE IF NOT EXISTS campaign_event(seq INTEGER, kind TEXT, unit_key TEXT, detail_json TEXT);"
                        "CREATE TABLE IF NOT EXISTS unit(unit_key TEXT, workspace TEXT);")
        if not c.execute("SELECT * FROM campaign").fetchall():
            c.execute("INSERT INTO campaign VALUES ('old-campaign')")
        c.execute("INSERT INTO unit VALUES (?, ?)", (unit, str(workspace)))
        c.execute("INSERT INTO campaign_event VALUES (?, 'header_reconciliation', ?, ?)", (seq, unit, json.dumps({
            "verdict": "disagree", "reason": QUESTION, "files": [{"file": "QC.mzML", "member_path": "QC.mzML",
            "acquisition_mode": {"header": "Unknown"}, "ion_mode": {"header": "Positive"}}]})))
    return ledger, read_event(ledger, seq, unit)[0], preflight


class FactsTests(unittest.TestCase):
    def test_relative_identities_survive_helper_and_wrapper_bytes(self):
        spec = importlib.util.spec_from_file_location("header_scrubber", Path(__file__).resolve().parents[1] / "scripts/run-triage-agent.py")
        wrapper = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = wrapper
        spec.loader.exec_module(wrapper)
        with tempfile.TemporaryDirectory() as tmp:
            ledger, _, source = fixture(Path(tmp))
            names = ["EZH2/ESI (+)/A677G_1.mzML", "EZH2/ESI (-)/A677G_1_neg.mzML", "dir (1)/f.mzML",
                     "dir (+)/Users/f.mzML", "dir (-)/home/f.mzML"]
            record = json.loads(source.read_bytes())[0]
            records, files = [], []
            for name in names:
                item = json.loads(json.dumps(record))
                item["source"]["filePath"] = str(source.parents[1] / "raw/data" / name)
                item["acquisition"]["method"]["evidence"] = "Observed /private/data; file:///private/data; C:\\private\\data"
                records.append(item)
                files.append({"file": name, "member_path": name})
            source.write_text(json.dumps(records))
            with contextlib.closing(sqlite3.connect(ledger)) as c, c:
                c.execute("UPDATE campaign_event SET detail_json=?", (json.dumps({"verdict": "disagree", "reason": QUESTION, "files": files}),))
            binding = read_event(ledger, 1, "AN004454")[0]
            data, _, _ = header_facts(ledger, binding, "AN004454")
            scrub = wrapper.Scrubber.for_session(Path(tmp), ())
            released = (json.dumps(scrub.value(json.loads(data)), indent=1) + "\n").encode()
            for content in (data, released):
                facts = json.loads(content)
                self.assertEqual([f["event"]["member_path"] for f in facts["files"]], names)
                self.assertEqual([f["event"]["file"] for f in facts["files"]], names)
                self.assertEqual(scrub.found(content.decode()), [])
            for absolute in ("/private/data", "text /private/data", "file:///private/data", r"C:\private\data", r"\\nas\private\data"):
                self.assertNotEqual(scrub.text(absolute), absolute)
            for name in names:
                self.assertEqual(scrub.text(name), name)

    def test_helper_removes_spaced_profile_path_and_individual_operator_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger, binding, source = fixture(Path(tmp))
            records = json.loads(source.read_bytes())
            records[0]["acquisition"]["method"]["evidence"] = (
                r"Observed headers C:\Users\Synthetic Reviewer\x; operator Reviewer; contact person@example.test")
            source.write_text(json.dumps(records))
            with mock.patch.dict("os.environ", {"USERNAME": "Synthetic Reviewer", "USER": "Synthetic Reviewer"}):
                data, _, _ = header_facts(ledger, binding, "AN004454")
            for private in (b"Synthetic", b"Reviewer", b"Users", b"C:", b"person@example", b"\\\\x"):
                self.assertNotIn(private, data)
            self.assertIn(b"Observed headers", data)

    def test_portable_facts_and_source_fingerprints(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger, binding, source = fixture(Path(tmp))
            before = ledger.read_bytes()
            data, path, digest = header_facts(ledger, binding, "AN004454")
            facts = json.loads(data)
            self.assertEqual(path, source)
            self.assertEqual(digest, hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertTrue(facts["files"][0]["acquisition"]["hasMs2"]["value"])
            self.assertNotIn(b"Private", data)
            self.assertNotIn(b"secret@example", data)
            self.assertNotIn(b"C:", data)
            self.assertEqual(ledger.read_bytes(), before)
            source.write_bytes(source.read_bytes() + b" ")
            with self.assertRaisesRegex(ValueError, "preflight changed"):
                header_facts(ledger, binding, "AN004454", digest)
            source.unlink()
            with self.assertRaises(OSError):
                header_facts(ledger, binding, "AN004454")

    def test_changed_event_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger, binding, _ = fixture(Path(tmp))
            with contextlib.closing(sqlite3.connect(ledger)) as c, c:
                c.execute("UPDATE campaign_event SET detail_json=detail_json || ' '")
            with self.assertRaisesRegex(ValueError, "event changed"):
                header_facts(ledger, binding, "AN004454")
