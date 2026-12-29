# Curated Child Workspace Safety

The author approved review decision D1 on 2026-12-15: an existing child owned by
a campaign not named by --replan-from is excluded as campaign_workspace, just
like an existing parent. It must not receive a new authorization or download.
An existing child with no recorded state in a named campaign is excluded too.
Named unfinished children can be replanned; NOT_REPLANNED children are excluded.
Every skip records the child key, campaign and selection basis in the manifest.

This replaces the earlier rule that an unnamed campaign's done child was planned.
The parent guard, revoked-approval prerequisite and --reopen behavior are unchanged.
In particular, child expansion retains the existing parent-level reopen handling,
including its legacy bypass for a child in a running NOT_REPLANNED state. This
change does not grant permission to reopen a live run or alter its state.
When a reopened child has no workspace of its own, reopened_from preserves the
parent's recorded campaign and state. An existing child's own origin takes
precedence. This provenance fallback does not assign a parent workspace to the child.

--reopen may also name one child by its own key (2026-12-28). That child alone is
planned again, into <child key>@<campaign id>, with its reason, evidence and
origin on record; its siblings keep the rules above. It is excluded all the same
while a campaign has a job running for it, or where its workspace belongs to a
campaign not named by --replan-from. A key that no child of the triage explains
is refused.

What another campaign planned again is excluded too, a unit or a child, reopened
or not: the plan reads the workspaces <key>@<campaign id> beside the first one,
which names only the campaign that made it. A campaign --replan-from does not
name may still be running there. In a named one, a unit that is running is
excluded, and one that ended done is excluded unless --reopen names it. A child
of a unit --reopen names whole is held to this as well; its legacy bypass above
concerns the child's first workspace and the states of the named campaigns only.

Interactive names the parts it splits a unit into after the unit's key
(<unit key>-dda), beside the unit's workspace, whatever that workspace is called.
A second split of a reopened unit would therefore write into the first run's
parts. A child that was split before is excluded. A whole unit is planned, since
its triage may give it one polarity or children now, and the summary names the
earlier parts; the runner reads the preview of a split first, and holds the unit
(contract_held, raw data kept, nothing written) where a part would go into
another campaign's workspace.

A key --reopen names and the plan leaves out is listed in the manifest
(reopen_not_planned) and in the summary (REOPEN NOT PLANNED) with the reason.
reopened_from lists every earlier run of the key with its campaign, state and
workspace, in the order of the approvals (earlier_runs), and names the one the
new run replaces: the latest that ended done.

Development approval of this safety rule is not a campaign plan, execution
approval or runtime person answer. The end-to-end regression uses a synthetic
revoked ledger and a two-child triage; it calls build_manifest without executing
any campaign.
