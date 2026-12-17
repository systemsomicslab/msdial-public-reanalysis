"""C1 derived header bindings, using synthetic campaign directories only."""

import contextlib
import hashlib
import json
from pathlib import Path
import sqlite3
import unittest

import test_header_answer as base
from header_evidence import QUESTION, read_event
from campaign import curated

FIELD = "header_event_derivation"
answer, verify = base.answer, base.verify


def derived_event(ledger, unit, ancestor, *, seq=1, polarity="pos", kind="polarity_split", payload_unit=None):
    key = f"{unit}-{polarity}"
    path = ledger.parent / "handoffs" / key / f"{unit}.polarity-split.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"unit_id": payload_unit or unit, "unit_technical": {"ion_mode": polarity},
               "derived_from": {"kind": kind, "triage_sha256": ancestor}}
    path.write_text(json.dumps(payload), encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with contextlib.closing(sqlite3.connect(ledger)) as db, db:
        old_key, raw = db.execute("SELECT unit_key,detail_json FROM campaign_event WHERE seq=?", (seq,)).fetchone()
        detail = json.loads(raw)
        detail.update(analysis_unit_key=key, triage_sha256=digest)
        db.execute("UPDATE campaign_event SET unit_key=?,detail_json=? WHERE seq=?", (key, json.dumps(detail), seq))
        if db.execute("SELECT name FROM sqlite_master WHERE name='unit'").fetchone():
            db.execute("INSERT INTO unit SELECT ?,workspace FROM unit WHERE unit_key=?", (key, old_key))
    resolution = {"kind": "polarity_split", "sha256": digest,
                  "relative_path": path.relative_to(ledger.parent).as_posix(), "triage_sha256": ancestor}
    return path, read_event(ledger, seq, unit)[0], resolution


class DerivedAnswerTests(unittest.TestCase):
    def setUp(self):
        self.case = base.HeaderAnswerTests("test_listing_offers_bound_question_without_recording")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.unit = "AN000001"
        self.ancestor = hashlib.sha256(self.case.payload.read_bytes()).hexdigest()

    def test_child_event_lists_and_records_resolved_payload(self):
        path, binding, resolution = derived_event(self.case.ledger, self.unit, self.ancestor)
        code, text = self.case.run_cli(*self.case.bound_args())
        self.assertEqual(code, 0, text)
        shown = json.loads(text)
        self.assertIn(QUESTION, shown["questions"])
        self.assertEqual(binding, shown["header_event"])
        self.assertEqual(resolution, shown[FIELD])
        self.assertFalse((self.case.folder / curated.REVIEW_LOG).exists())
        code, text = self.case.run_cli(*self.case.bound_args(), "--question-code", QUESTION,
                                       "--by", "Synthetic Reviewer", "--answer", "Synthetic child answer.")
        self.assertEqual(code, 0, text)
        self.assertEqual(json.loads(text)[FIELD], resolution)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), resolution["sha256"])
        self.assertEqual(answer.validator.read_review_log(self.case.folder)[1], [])
        self.assertEqual(verify.verify(self.case.root).verdict, "pass")

    def test_child_event_remains_valid_after_one_payload_revision(self):
        self.case.payload.write_bytes(self.case.payload.read_bytes() + b" ")
        curated.record_path(self.case.payload).write_text(json.dumps({"supersedes": self.ancestor}), encoding="utf-8")
        _, _, resolution = derived_event(self.case.ledger, self.unit, self.ancestor)
        code, text = self.case.run_cli(*self.case.bound_args())
        self.assertEqual(code, 0, text)
        self.assertEqual(json.loads(text)[FIELD], resolution)

    def test_same_unit_answer_can_be_recorded_for_each_child_event(self):
        with contextlib.closing(sqlite3.connect(self.case.ledger)) as db, db:
            db.execute("INSERT INTO campaign_event SELECT 2,at,kind,unit_key,detail_json FROM campaign_event WHERE seq=1")
        expected = []
        for seq, polarity in ((1, "pos"), (2, "neg")):
            _, binding, resolution = derived_event(self.case.ledger, self.unit, self.ancestor, seq=seq, polarity=polarity)
            code, text = self.case.run_cli("--ledger", str(self.case.ledger), "--header-event", str(seq),
                "--question-code", QUESTION, "--by", "Synthetic Reviewer", "--answer", "Same synthetic unit answer.")
            self.assertEqual(code, 0, text)
            entry = json.loads(text)
            self.assertEqual((entry["header_event"], entry[FIELD]), (binding, resolution))
            expected.append(seq)
        entries, problems = answer.validator.read_review_log(self.case.folder)
        self.assertEqual(problems, [])
        self.assertEqual([entry["header_event"]["seq"] for entry in entries], expected)

    def test_unverified_derivations_never_record_an_answer(self):
        for reason in ("hash", "lineage", "kind", "unit", "prefix", "missing", "other_campaign", "ambiguous"):
            with self.subTest(reason=reason):
                path, _, _ = derived_event(self.case.ledger, self.unit,
                    "0" * 64 if reason == "lineage" else self.ancestor,
                    kind="another_kind" if reason == "kind" else "polarity_split",
                    payload_unit="AN000002" if reason == "unit" else None)
                if reason == "hash":
                    path.write_bytes(path.read_bytes() + b" ")
                elif reason == "prefix":
                    with contextlib.closing(sqlite3.connect(self.case.ledger)) as db, db:
                        detail = json.loads(db.execute("SELECT detail_json FROM campaign_event WHERE seq=1").fetchone()[0])
                        detail["analysis_unit_key"] = "AN000002-pos"
                        db.execute("UPDATE campaign_event SET detail_json=?", (json.dumps(detail),))
                elif reason in ("missing", "other_campaign"):
                    if reason == "other_campaign":
                        elsewhere = self.case.root / "another_campaign" / "handoffs" / path.parent.name / path.name
                        elsewhere.parent.mkdir(parents=True)
                        elsewhere.write_bytes(path.read_bytes())
                    path.unlink()
                elif reason == "ambiguous":
                    path.with_name("duplicate.polarity-split.json").write_bytes(path.read_bytes())
                code, text = self.case.run_cli(*self.case.bound_args(), "--question-code", QUESTION,
                    "--by", "Synthetic Reviewer", "--answer", "Must be refused.")
                self.assertEqual(code, 2, text)
                self.assertFalse((self.case.folder / curated.REVIEW_LOG).exists())
