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

Development approval of this safety rule is not a campaign plan, execution
approval or runtime person answer. The end-to-end regression uses a synthetic
revoked ledger and a two-child triage; it calls build_manifest without executing
any campaign.
