# Campaign-only IC separation decision

The author's decision in `2026-12-20-e1-ic-ms-as-lc.md` admits exactly eight
MB-POST IC units as LC projects. `scripts/campaign/person_separation.py` records
the author, question, verbatim answer, original technical facts and exact
repository/accession/unit identities. It is shared with Interactive.

The planner admits these Unknown-separation records only into the
`acquisition_unknown` pool. It freezes `person_decided_separation_request` in
the manifest. Schema-4 review and triage digest retain the original Unknown
separation and `IC_Anion exchage mode` chromatography alongside that request.
No other Unknown-separation unit is admitted by this rule.

The pinned Interactive must advertise `campaign_person_decided_separation`.
Planning, approval and `verify-env` require that capability when applicable;
a release number is not a substitute. Interactive consumes the decision only
through the existing digest-bound campaign authorization, revalidates the
download crossing and preserves the binding for split children and preflight.
An ordinary handoff field grants no override.

Acquisition stays Unknown until the raw headers decide it. MS1-only inputs,
unresolved acquisition and contradictory separation headers follow the existing
scope rules. Both-polarity units still use the existing header-driven split.
The decision is recorded in the approval event, run provenance and release;
release checks the actual manifest bytes against the approved digest first.

This code does not change Catalog, triage or ledger data, approve a campaign,
repin a runner, download raw data or execute Console. Any new plan and approval
remain separate operations after review of both repositories' Draft PRs.
