"""Synthetic header answers: no campaign approval and no ledger writes by the CLI."""

import contextlib
import hashlib
import importlib.util
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from campaign import curated
from header_evidence import QUESTION, read_event


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


answer = load("header_answer_cli", "record-person-answer.py")
verify = load("header_answer_verify", "verify-decision-log.py")


class HeaderAnswerTests(unittest.TestCase):
    def test_header_event_does_not_change_required_fields(self):
        self.assertEqual(curated.REVIEW_LOG_KINDS["person_answer"],
                         ("by", "question_code", "answer", "channel"))
        self.assertEqual(curated.REVIEW_LOG_OPTIONAL_FIELDS,
                         {"person_answer": ("header_event", "header_event_derivation", "acquisition_acceptance")})

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "triage" / "ST000001"
        self.folder.mkdir(parents=True)
        self.payload = self.folder / "AN000001.json"
        self.payload.write_text(json.dumps({"unit_id": "AN000001", "status": "ready"}), encoding="utf-8")
        self.ledger = self.root / "ledger.sqlite"
        with contextlib.closing(sqlite3.connect(self.ledger)) as connection, connection:
            connection.executescript("CREATE TABLE campaign(campaign_id TEXT); INSERT INTO campaign VALUES ('old-campaign');"
                                     "CREATE TABLE campaign_event(seq INTEGER, at TEXT, kind TEXT, unit_key TEXT, detail_json TEXT);")
        self.event()

    def event(self, key="AN000001", kind="header_reconciliation", verdict="disagree", reason=QUESTION):
        with contextlib.closing(sqlite3.connect(self.ledger)) as connection, connection:
            connection.execute("DELETE FROM campaign_event")
            connection.execute("INSERT INTO campaign_event VALUES (1, 'synthetic', ?, ?, ?)",
                               (kind, key, json.dumps({"verdict": verdict, "reason": reason, "files": [],
                                "triage_sha256": hashlib.sha256(self.payload.read_bytes()).hexdigest()})))

    def test_same_unit_with_unrelated_payload_is_refused(self):
        self.payload.write_bytes(self.payload.read_bytes() + b" ")
        code, text = self.run_cli(*self.bound_args())
        self.assertEqual(code, 2)
        self.assertIn("lineage", text)
        self.assertFalse((self.folder / curated.REVIEW_LOG).exists())

    def test_event_for_superseded_payload_is_offered(self):
        old = hashlib.sha256(self.payload.read_bytes()).hexdigest()
        self.payload.write_bytes(self.payload.read_bytes() + b" ")
        curated.record_path(self.payload).write_text(json.dumps({"supersedes": old}))
        self.assertEqual(self.run_cli(*self.bound_args())[0], 0)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        before = self.ledger.read_bytes()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = answer.main([str(self.folder), "--unit", "AN000001", "--json", *args])
        self.assertEqual(self.ledger.read_bytes(), before)
        return result, out.getvalue() + err.getvalue()

    def bound_args(self):
        return ["--ledger", str(self.ledger), "--header-event", "1"]

    def test_listing_offers_bound_question_without_recording(self):
        code, text = self.run_cli(*self.bound_args(), "--question-code", QUESTION)
        self.assertEqual(code, 0, text)
        shown = json.loads(text)
        self.assertIn(QUESTION, shown["questions"])
        self.assertEqual(shown["header_event"], read_event(self.ledger, 1, "AN000001")[0])
        self.assertFalse((self.folder / curated.REVIEW_LOG).exists())

    def test_record_appends_one_optional_field_and_verbatim_answer(self):
        original = "  Keep only what these facts settle.\nDo not widen.  "
        code, text = self.run_cli(*self.bound_args(), "--question-code", QUESTION,
                                  "--by", "Synthetic Reviewer", "--answer", original)
        self.assertEqual(code, 0, text)
        entry = json.loads(text)
        self.assertEqual(entry["answer"], original)
        self.assertEqual(set(entry["header_event"]), {"campaign_id", "seq", "sha256"})
        before = (self.folder / curated.REVIEW_LOG).read_bytes()
        self.assertEqual(self.run_cli(*self.bound_args(), "--question-code", QUESTION,
                                     "--by", "Synthetic Reviewer", "--answer", "Again.")[0], 0)
        self.assertTrue((self.folder / curated.REVIEW_LOG).read_bytes().startswith(before))
        report = verify.verify(self.root)
        self.assertEqual(report.verdict, "pass", report.findings)
        self.assertEqual(answer.validator.read_review_log(self.folder)[1], [])

    def test_refuses_wrong_unit_verdict_kind_reason_and_missing_seq(self):
        for changes in ({"key": "AN000002"}, {"key": "AN000001x"}, {"verdict": "agree"},
                        {"kind": "person_answer"}, {"reason": "another_reason"}):
            with self.subTest(changes=changes):
                self.event(**changes)
                self.assertEqual(self.run_cli(*self.bound_args())[0], 2)
        self.event()
        self.assertEqual(self.run_cli("--ledger", str(self.ledger), "--header-event", "99")[0], 2)
        self.assertFalse((self.folder / curated.REVIEW_LOG).exists())

    def test_child_campaign_suffix_and_polarity_keys_use_verifier_matcher(self):
        for key in ("AN000001-pos_DDA", "AN000001@old-campaign", "AN000001-neg", "AN000001-pos@old-campaign"):
            with self.subTest(key=key):
                self.event(key=key)
                self.assertTrue(verify._key_of_unit(key, "AN000001"))
                self.assertEqual(self.run_cli(*self.bound_args())[0], 0)

    def test_other_codes_cannot_use_event_and_answer_still_needs_person_and_words(self):
        for args in (["--question-code", "mixed_acquisition"],
                     ["--question-code", QUESTION, "--answer", "Keep."],
                     ["--question-code", QUESTION, "--by", "Synthetic Reviewer"],
                     ["--by", "Synthetic Reviewer", "--answer", "Keep."],
                     ["--question-code", QUESTION, "--by", "Synthetic Reviewer", "--answer", "Keep.",
                      "--decision-id", "0" * 64]):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*self.bound_args(), *args)[0], 2)
        self.assertEqual(self.run_cli("--ledger", str(self.ledger))[0], 2)
        self.assertEqual(self.run_cli("--header-event", "1")[0], 2)
        self.assertEqual(self.run_cli("--question-code", QUESTION, "--by", "Synthetic Reviewer", "--answer", "Keep.")[0], 2)

    def test_ordinary_answer_without_header_event_still_validates(self):
        self.payload.write_text(json.dumps({"unit_id": "AN000001", "status": "needs_person",
                                           "needs_person": [{"code": "mixed_acquisition", "question": "One run?"}]}),
                                encoding="utf-8")
        code, text = self.run_cli("--question-code", "mixed_acquisition", "--by", "Synthetic Reviewer", "--answer", "One run.")
        self.assertEqual(code, 0, text)
        self.assertNotIn("header_event", json.loads(text))
        self.assertEqual(verify.verify(self.root).verdict, "pass")

    def test_binding_fingerprints_whole_row_and_missing_ledger_is_not_created(self):
        old = read_event(self.ledger, 1, "AN000001")[0]
        with contextlib.closing(sqlite3.connect(self.ledger)) as connection, connection:
            connection.execute("UPDATE campaign_event SET at='changed'")
        self.assertNotEqual(old["sha256"], read_event(self.ledger, 1, "AN000001")[0]["sha256"])
        absent = self.root / "absent.sqlite"
        self.assertEqual(self.run_cli("--ledger", str(absent), "--header-event", "1")[0], 2)
        self.assertFalse(absent.exists())


if __name__ == "__main__":
    unittest.main()
