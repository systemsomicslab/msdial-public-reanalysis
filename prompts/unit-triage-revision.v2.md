<!--
unit-triage-revision.v2: the task prompt scripts/run-triage-agent.py --revise renders for one revision session under
skill 2.2.0 (docs/llm-assisted-curation.md sections 2.4 and 6). A revision rewrites the accession's spec as
<accession>.spec.r<N>.json because of review-log entries (a person's answer, or a validator verdict) about named units;
code expands it, and only the named units' payloads may change (X-SCOPE). The skill states the procedure; this prompt
states only the accession, the units, their causes, the directories and the boundaries.

Placeholders, each written as its name in double braces below this comment and replaced as plain text:
  accession         the repository accession, e.g. ST000001
  unit_ids          the Catalog analysis unit ids revised, comma separated
  input_dir         the directory holding what the agent may read (the inputs the current payloads rest on, the
                    current spec, each current payload and each cause)
  output_dir        the directory the agent writes its revised spec into
  spec_name         the revised spec's file name, <accession>.spec.r<N>.json
  previous_spec     the current spec, relative to the working directory
  analysis_purpose  the analysis_purpose, verbatim, or the word null
  revisions         one line per unit: its current payload and the cause entry
  shared_groups     kept groups also used by an unrevised unit

The rendered prompt is stored as inputs\<unit_id>\r<N>\prompt.md and released byte for byte, so it must hold no
absolute path, user name or e-mail address. The record binds this template by its sha256 at the repository commit and
the rendered prompt by its own sha256. This comment block is part of the template's bytes.
-->
# Unit triage revision: {{accession}}

Revise the triage of accession **{{accession}}**, following the `msdial-unit-triage` skill
(`.claude/skills/msdial-unit-triage/SKILL.md`; the spec schema it names is `schemas/msdial-unit-triage-spec.v1.json`,
beside it in the working directory), hard rule 9 (Revisions). Read the skill first and follow it exactly.

## Units and causes

Revise these units, and only these: {{unit_ids}}.

{{revisions}}

The current spec is `{{previous_spec}}`. Each `previous.json` is a unit's current payload, which stays as it is. Each
`cause.json` is one line of the accession's review log, exactly as it holds it: a `person_answer` (a named person's
answer, verbatim, to the question its `question_code` names) or a `validator_verdict` (the findings that made the
payload an error or a hold). Revise only what the cause settles. A blocking flag may be dropped, or a unit made `ready`
over a question, only where the cause is a person's answer to that code; a person's answer is followed as it is
worded, never widened. The units not named must expand exactly as before.

## Inputs

Everything you may read is in `{{input_dir}}`: `digest.md`, the files the current payloads rest on, the current spec
and each revised unit's `r<N>/previous.json` and `r<N>/cause.json`. Never follow the paths a `handoff.json` names.
Nothing else is evidence. A read outside `{{input_dir}}`, `{{output_dir}}`, the skill and the schema refuses the whole
session.

When offered, each unit's `r<N>/header.json` holds bound `raw_header_facts`. Read all offered units' files, including
both units' facts for a QC pairing. Cite them as `raw_header` evidence with the revised unit's
`units.<unit_id>.phase: post_preflight`. Keep the top-level default and every unrevised unit's effective phase
unchanged; changing the whole study's phase may change a sibling and must still fail X-SCOPE. Method Unknown is
not absence of MS2: read `hasMs1` and `hasMs2`. These facts do not widen the person's answer or the MS1-only policy.
An answer to `triage_header_disagreement` does not settle `folder_header_disagreement` or `ms1_only`:
each needs its own separate person answer. One cause still revises once; do not spend a header cause to clear them.
When a study has two polarity-child events, obtain two answers and make two revisions, one per event.

The check knows the revised units' already-answered codes from their decision lineage, not earlier answer text.
Only the current cause is offered to you. Keep a settled flag's record; do not create a new `other` question for
an answered flag. An unanswered flag must still be settled by its own person answer. `scope_ms1_only` also settles
the `ms1_only` flag, never a different scope or acquisition code.

The analysis purpose (context only; `null` means none was stated):
{{analysis_purpose}}

## Output

### Shared Decisions That Must Stay Unchanged

{{shared_groups}}

Keep shared group evidence, rationale, file fields and disposition unchanged. Put the person's answer in the
revised unit's own rationale, flags or other unit-specific fields, never into prose inherited by a sibling.
Even groups not listed here may affect an unrevised payload; every unrevised unit remains protected.

Write the whole spec again as `{{output_dir}}/{{spec_name}}`, and nothing else. Check it with `triage_spec_check` and
fix what it reports with `Edit` until the check reports no error. The check compares the units left alone against
wrapper-bound fingerprints and reports X-SCOPE before acceptance. Keep their groups, flags and questions as before;
the wrapper and full validator repeat that protection independently. Then reply with the single word
`done`.

## Boundaries

- Read only: no download, no MS-DIAL run, no Catalog write, no tool call with `confirmed=true`, and no tool outside
  the skill's `allowed-tools`.
- Say in each revised unit's `rationale` what the cause changed.
- No absolute path, user name or e-mail address in the spec. A person's name in a cause is not copied.

## Explicit Acquisition Consent

An acquisition revision must preserve exactly the whole-unit mapping explicitly recorded in the
person's `acquisition_acceptance`, including every file and type. A negative, missing or partial
acceptance does not authorize execution. Never enlarge consent or silently shrink the sample set.
