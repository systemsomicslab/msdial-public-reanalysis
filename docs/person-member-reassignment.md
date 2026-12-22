# Member reassignment in an approved triage

Interactive's attribution lease normally refuses a file whose name or source
row points to another unit. A scoped v2 `name_token_disputed` question, named
conversation answer and answer-caused revision can settle that member's owner.
No answer prose is parsed; the exact row, sample, role, archive/member, polarity
and chromatography must match the answered proposal.

`curated.unit_entries` derives `person_member_reassignment_request` from the
original evidence directory and freezes it inside the manifest's
`curated_selection`. Logical children receive only their members' claims.
The request carries answer hashes and provenance, the triage hash and the stable
review-log prefix. A sibling must explicitly exclude the same row/member for
the new owner, and no latest sibling payload may still keep it, including a QC.
The row's person evidence names the code, or cites the answer's review-log entry
(`name_token_disputed (review log entry N)` or `review log entry N
(name_token_disputed)`). It cites the latest answer about the member, and no entry
but applied answers about it; an answer recorded later on a payload that is ready
again counts too. With no sibling giving the member away, the dispute was settled
inside its own unit and freezes no request, whatever the wording.

Planning and approval require `person_member_reassignment: true` in the pinned
Interactive only when this request is present. The value is determined from the
loaded `PERSON_MEMBER_REASSIGNMENT_CAPABILITY` marker, not a version number.
`verify-env` checks the same marker whenever the recorded pin claims it. Old
campaigns without that pin retain their prior capability requirements.

Interactive recomputes and compares the approved request, checks exact input
lineage and preserves all other attribution refusals. Raw headers and source
names are not rewritten; conflicting headers still hold the unit. No broad
waiver based on an answered flag or a same-named file is introduced.

This is tooling only. It does not repin, approve, resume or retry a campaign,
rewrite a ledger or triage, record a real person's answer or download data.
Existing approvals cannot silently gain a new request. Release and replay retain
the manifest's frozen request through the existing provenance projection.
Tests use synthetic evidence and optionally compare the shared contract against
`MSDIAL_INTERACTIVE_ROOT`.
