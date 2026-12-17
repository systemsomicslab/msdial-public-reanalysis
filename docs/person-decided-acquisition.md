# A person's decision for a read-Unknown acquisition

Rule B2 remains header first. A successfully read Unknown header stays excluded without this
per-file decision. This is not permission to replace DDA/DIA/AIF/SWATH headers, guess missing MS2,
or apply a study-wide override. No campaign is started or repinned by this feature.

## Question and answer

In the unit's **post_preflight** spec, keep a proposed file provisionally (status `needs_person`)
with its proposed type, retain the blocking flag `acquisition_unresolved`, and raise this question:

```json
{
  "code": "acquisition_unresolved",
  "question": "These read-Unknown inputs have MS2. Should the listed Console types be used?",
  "person_decided_acquisition_by_input": {
    "arm/sample.mzML": {"member_path": "arm/sample.mzML", "acquisition_type": "DDA"}
  }
}
```

The map key is the path **relative to the run manifest's input_directory**, compared without case,
not a basename and not an absolute path. `member_path` is the kept archive member. DDA, SWATH and AIF
are the only Console types; bare DIA is not one. Different folders with the same basename stay distinct.

Show the actual question and full per-file list to the author. `record-person-answer.py` previews that
structured proposal as well as its text. Only after the person answers in the conversation may the
existing command record `--by` and their verbatim answer against that question's decision ID. The
person accepts or rejects the **whole unit's proposed mapping**, not one command per file. Use
`--decision-id <shown SHA-256> --accept-unit` only after they explicitly confirm the complete displayed
list. The command records every relative input, member and type, plus the mapping's SHA-256 in
`acquisition_acceptance`. `--reject-all-shown` records refusal and authorizes no override. No flag, a
free-text answer alone, or a partial acceptance cannot make this route runnable. If the scope needs
changing, show a revised question and obtain a new whole-unit answer; the agent must not translate
"only A and B" into approval of A, B and C. Approval
to develop this feature or a retention policy is not a person answer. Never supply an agent's answer
or use a synthetic fixture as runtime approval.

## Revision and approved plan

Revise through the normal wrapper, citing that `person_answer` as the revision cause. The ready spec's
unit entry adds the following map, clears `needs_person`, and **retains the blocking flag** as evidence:

```json
{
  "person_decided_acquisition_by_input": {
    "arm/sample.mzML": {
      "member_path": "arm/sample.mzML",
      "acquisition_type": "DDA",
      "person_answer": {"seq": 7, "entry_sha256": "<SHA-256 of the exact review-log line, excluding newline>"}
    }
  }
}
```

The expander copies both fields deterministically into v2 payloads. Validators require
persisted evidence before a unit can pass. In-session `payload_only` checks validate structure but
hold the unit until the wrapper has stored the real answer-caused revision; previews never certify
an answer or produce runnable PASS. Only one `acquisition_unresolved` question is permitted per
payload, so a single answer cannot silently cover a second question hidden by a duplicate code.
The binding checks require the actual hash-chained log, the ancestral question proposing that exact file and type, and a subsequent revision
caused by the cited answer. The revision's decided mapping must equal the explicitly accepted mapping
exactly; neither additions nor silent removals are allowed. Changing a file, type, answer, question or payload requires new matching
evidence. Existing independent Class and manifest approvals still apply.
A newer acquisition answer for the same unit supersedes old consent, including an explicit rejection;
retaining an earlier accepted reference cannot revive it. Answers about other units remain unrelated.

Planning freezes the resolved `person_decided_acquisition_request` inside `curated_selection`, including
the current triage hash, stable log prefix through its revision, question decision ID, full answer
entry, seq, hash, `by` and answer text. Later unrelated log appends do not change this request.
Logical children receive only decisions for their kept members, with the same original evidence.
Interactive recomputes it from the original decision-record directory and compares it to the approved
plan; there is no new free-standing execution override or MCP argument.

Planning and approval require the pinned Interactive's code capability
`campaign_person_decided_acquisition` whenever a unit freezes this request.
The pin records `person_decided_acquisition: true` only when the loaded
`repository_reanalysis.PERSON_DECIDED_ACQUISITION_CAPABILITY` marker matches exactly.
`verify-env` requires the same loaded-module capability whenever the ledger's recorded
Interactive pin has `person_decided_acquisition: true`; the campaign row itself does not contain units.
A release number alone is not sufficient. The execution environment preserves
the recorded pin's capability even when no unit freezes a person request; only
the planning/approval request-specific guard is conditional on such a request.
This includes campaigns pinned to capable Interactive code from 0.5.77 onward.

## Disposition and gate

Rule: `header_unknown_decided_by_person_2026_12_11`. Basis: `person_answer`.

Interactive refuses an unapproved/unsupported/missing answer, input outside the unit, unreadable or
already typed header, or MS2 not confirmed. Input lineage must bind the selected member; a relative input
cannot borrow another kept member's evidence. Polarity split assignments carry the same person-decision
evidence as ordinary assignments. Under the binding disposition, each accepted input records
the exact decision; the per-file record's `acquisition_type` carries the person's acquired type
(AIF for a person-decided AIF input), while `console_acquisition_type` and
`analysis_files.csv.acquisition_type` carry the processing type (SWATH for single-CE AIF).
Original header fields remain unchanged; MS2 proof is recorded separately as
`person_acquisition_decision.ms2_evidence` (`has_ms2` or `ms_levels`). Any per-input refusal holds the
**whole unit**, with per-input reasons, rather than silently dropping that file and running the rest.

**Single-CE AIF runs as SWATH at cutoff 0**, under `single_ce_aif_as_swath_2026_10_07`, for header-typed
and person-decided inputs alike (option (a), confirmed by the author after the 2026-12-12 Console test).
The person's acquired type stays AIF, `console_acquisition_basis` stays `person_answer`, and
`console_processing_basis` records `aif_single_ce_as_swath`. The binding disposition and matching
single CE must support the SWATH processing type. Header co-members retain their baseline mapping.
More than one CE over the unit, including mixed single/multi-CE files, retains #825, each file's CE
set and the unchanged #106 rule/factor (`aif_ms2dec_amplitude_cutoff_v1`, default 0.5).
DDA/SWATH headers are not reclassified by CE count. No Console build or pin changes are made here.

ACQ-1 accepts the exception only if the read-Unknown, MS2-bearing per-file record and exact input/type
match the binding disposition's request and applied result, including the same person-answer evidence.
It independently binds the request to the run's frozen triage hash and re-resolves the original
question, review-log answer and revision. Runner copies use the original decision-record directory.
Unreadable original evidence is **NOT_EVALUABLE and blocks the run**, not a WARN; altered evidence FAILs.
It is **WARN, never PASS** when verified, naming the rule and answer. Typed headers (even the same type), a different
type, missing binding decision, or missing MS2 FAIL. An independently retained typed extractor header
also refuses the exception. Default B2 and typed-header comparisons otherwise remain unchanged.
An independently retained extractor record denying MS2 also refuses a person-decided row, even when
the manifest's summarized record claims MS2 is present.

Schema, implementation and synthetic tests are released as code. Actual person answers, local input
paths, retained repository metadata and scratch evidence are not public PR content.
