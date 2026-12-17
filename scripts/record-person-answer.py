"""Record a named person's answer to a question a triage left open, before the plan (docs/llm-assisted-curation.md 2.2, 2.4).

A v2 triage that carries a blocking flag, asks a needs_person question, or keeps a file inferred at low confidence in a
ready unit does not pass validate-triage.py until the accession's review-log.jsonl holds a person_answer about that
payload with the matching question_code. The runner writes such answers only for units already in an approved
campaign; a unit whose triage does not pass is never planned, so its answer is recorded here.

The answer is a person's, never the agent's. Run this with --by only after that person has read the question in the
conversation and given their answer; --by is that person (a name or the initials they agreed to publish), --answer
their words, verbatim. Without --by, nothing is recorded: the questions of the unit's current payload are shown.

    python -I scripts/record-person-answer.py <campaign dir>\\triage\\<accession> --unit <unit_id>
        shows the current payload's open questions, flags and low-confidence kept files; records nothing
    python -I scripts/record-person-answer.py <triage dir> --unit <unit_id> --question-code <code> \\
        --by "<name>" --answer "<their words>" [--decision-id <sha256>]
        appends one person_answer entry (channel conversation) through curated.append_review_log

For triage_header_disagreement only, --ledger <ledger.sqlite> --header-event <seq> can instead name a recorded
header_reconciliation (disagree, reason triage_header_disagreement) for this unit or its child/polarity key.
The ledger is opened mode=ro; the answer binds {campaign_id, seq, sha256}, never its private location. The hash
is of the whole row (sorted-key compact UTF-8 JSON, ensure_ascii=False). These flags also work without --by
to list the question and its event without recording anything, even across campaigns.

Every other question code must be one the payload raises: a blocking flag's code, a needs_person question's code, or
inferred_low_confidence when a kept file is inferred at low confidence. The entry names the current payload (its
highest revision); --decision-id, when given, must be that payload's sha256, so an answer given about what was shown
is never recorded against a payload that changed since. A needs_person unit stays needs_person: the answer lets a
revision (run-triage-agent.py --revise <unit_id>=<seq>) make it ready.

For acquisition_unresolved, --decision-id is required along with --accept-unit (the entire displayed
file/type mapping) or --reject-all-shown. The entry stores that mapping and its SHA-256 separately
from the person's verbatim answer. Partial acceptance requires a revised question and new confirmation.

Exit status: 0 shown or recorded; 2 refused (nothing written); 3 the triage directory is not usable.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from campaign import curated  # noqa: E402
from header_evidence import DERIVATION_FIELD, QUESTION, read_event, resolve_event_lineage  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("validate_triage_for_answers", SCRIPTS / "validate-triage.py")
assert _SPEC and _SPEC.loader
validator = importlib.util.module_from_spec(_SPEC)
sys.modules["validate_triage_for_answers"] = validator
_SPEC.loader.exec_module(validator)

CHANNEL = curated.PERSON_ANSWER_CHANNEL


def questions(payload: dict[str, Any]) -> dict[str, str]:
    """{question code: what it asks} for the payload: its blocking flags, its needs_person questions, and
    inferred_low_confidence when a ready unit keeps a file inferred at low confidence."""
    from campaign.person_acquisition import validate_questions
    validate_questions(payload)
    out: dict[str, str] = {}
    for flag in payload.get("flags") or []:
        if isinstance(flag, dict) and flag.get("code") in validator.BLOCKING_FLAGS:
            out[str(flag["code"])] = str(flag.get("detail") or "a blocking flag")
    for question in payload.get("needs_person") or []:
        if isinstance(question, dict) and question.get("code"):
            out[str(question["code"])] = str(question.get("question") or "a question for a person")
            proposals = question.get("person_decided_acquisition_by_input")
            if isinstance(proposals, dict):
                out[str(question["code"])] += "\nExact per-input proposal:\n" + json.dumps(proposals, indent=2, ensure_ascii=False)
    low = [str(item.get("member_path") or item.get("raw_file")) for item in
           [*(payload.get("rows") or []), *(payload.get("added_members") or [])]
           if isinstance(item, dict) and item.get("basis") == "inferred" and item.get("confidence") == "low"]
    if low:
        out[validator.LOW_CONFIDENCE_CODE] = ("kept on an inferred reading at low confidence: " + ", ".join(low[:10])
                                              + (" ..." if len(low) > 10 else ""))
    return out


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("triage_dir", type=Path)
    parser.add_argument("--unit", required=True)
    parser.add_argument("--question-code")
    parser.add_argument("--by", help="the person who answered (a name or the initials they agreed to publish)")
    parser.add_argument("--answer", help="their answer, verbatim")
    parser.add_argument("--decision-id", help="the sha256 of the payload the person was shown")
    parser.add_argument("--ledger", type=Path, help="read-only ledger holding the cited header disagreement")
    parser.add_argument("--header-event", type=int, help="the header_reconciliation event seq in --ledger")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--accept-unit", "--accept-all-shown", dest="accept_unit", action="store_true", help="person explicitly accepted the unit's entire file/type mapping as shown")
    selection.add_argument("--reject-all-shown", action="store_true", help="person explicitly accepted none of the proposed files")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    triage_dir = args.triage_dir
    if not triage_dir.is_dir():
        print(f"not a directory: {triage_dir}", file=sys.stderr)
        return 3
    payload_path = curated.payload_path(triage_dir, args.unit)
    if payload_path is None:
        print(f"no payload of {args.unit} in {triage_dir.name}", file=sys.stderr)
        return 3
    data = payload_path.read_bytes()
    try:
        payload = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as error:
        print(f"{payload_path.name} is not readable JSON: {error}", file=sys.stderr)
        return 3
    decision_id = hashlib.sha256(data).hexdigest()
    try:
        asked = questions(payload if isinstance(payload, dict) else {})
    except ValueError as error:
        print(f"invalid person question: {error}; nothing was recorded", file=sys.stderr)
        return 2
    header_event = None
    header_derivation = None
    if args.ledger is not None or args.header_event is not None:
        if args.ledger is None or args.header_event is None or args.question_code not in (None, QUESTION):
            print("--ledger and --header-event are used together, for triage_header_disagreement only", file=sys.stderr)
            return 2
        try:
            header_event, _event, _detail = read_event(args.ledger, args.header_event, str(payload.get("unit_id") or args.unit))
            log, broken = validator.read_review_log(triage_dir)
            if broken:
                raise ValueError("header answer requires an intact review-log chain")
            supersedes = {}
            for path in triage_dir.glob("*.json"):
                record_path = curated.record_path(path)
                if record_path.is_file():
                    record = json.loads(record_path.read_bytes())
                    if isinstance(record, dict):
                        supersedes[hashlib.sha256(path.read_bytes()).hexdigest()] = record.get("supersedes")
            header_derivation = resolve_event_lineage(args.ledger, _event, _detail,
                str(payload.get("unit_id") or args.unit), validator.lineage(decision_id, supersedes, log))
        except (OSError, ValueError) as error:
            print(str(error), file=sys.stderr)
            return 2
        asked[QUESTION] = f"recorded header disagreement: {header_event['campaign_id']} event {header_event['seq']}"
    shown = {"unit": args.unit, "payload": payload_path.name, "decision_id": decision_id,
             "status": payload.get("status") if isinstance(payload, dict) else None, "questions": asked}
    if header_event is not None:
        shown["header_event"] = header_event
    if header_derivation is not None:
        shown[DERIVATION_FIELD] = header_derivation
    if not args.by:
        if args.answer or (args.question_code and header_event is None) or args.accept_unit or args.reject_all_shown:
            print("an answer is recorded only with --by naming the person who gave it; nothing was recorded",
                  file=sys.stderr)
            return 2
        lines = [f"{payload_path.name} ({decision_id}), status {shown['status']}:"]
        lines += [f"  {code}: {text}" for code, text in asked.items()] or ["  no open question"]
        print(json.dumps(shown, indent=1, ensure_ascii=False) if args.json else "\n".join(lines))
        return 0
    problems = []
    if not str(args.by).strip():
        problems.append("--by names nobody")
    if not args.question_code:
        problems.append("--question-code is required with --by")
    elif args.question_code not in asked:
        problems.append(f"{payload_path.name} raises no question {args.question_code!r} "
                        f"({', '.join(asked) or 'it raises none'})")
    if not str(args.answer or "").strip():
        problems.append("--answer (the person's words, verbatim) is required")
    if args.decision_id and args.decision_id.casefold() != decision_id:
        problems.append(f"--decision-id {args.decision_id} is not the current payload {payload_path.name} ({decision_id})")
    _log, broken = validator.read_review_log(triage_dir)
    if broken:
        problems.append(f"{curated.REVIEW_LOG}'s chain does not hold ({broken[0]})")
    acceptance = None
    from campaign.person_acquisition import ACCEPTANCE_FIELD, QUESTION_CODE, make_acceptance
    if args.question_code == QUESTION_CODE:
        if not args.decision_id:
            problems.append("Acquisition acceptance requires --decision-id of the exact question shown")
        try:
            acceptance = make_acceptance(payload, decision_id,
                                         all_shown=args.accept_unit, reject_all=args.reject_all_shown)
        except ValueError as error:
            problems.append(str(error))
    elif args.accept_unit or args.reject_all_shown:
        problems.append("Acquisition acceptance flags apply only to acquisition_unresolved")
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print("nothing was recorded", file=sys.stderr)
        return 2
    entry = curated.append_review_log(triage_dir, "person_answer", decision_id,
                                      datetime.now().astimezone().isoformat(timespec="seconds"),
                                      by=str(args.by).strip(), question_code=args.question_code, answer=args.answer,
                                      channel=CHANNEL, **({"header_event": header_event} if header_event is not None else {}),
                                      **({DERIVATION_FIELD: header_derivation} if header_derivation is not None else {}),
                                      **({ACCEPTANCE_FIELD: acceptance} if acceptance is not None else {}))
    print(json.dumps(entry, indent=1, ensure_ascii=False) if args.json else
          f"recorded review log entry {entry['seq']}: {args.question_code} on {payload_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
