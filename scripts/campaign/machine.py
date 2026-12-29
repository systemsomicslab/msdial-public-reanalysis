"""The per-unit state machine: what each unit does next, how a crash is resumed, what is reported.

ONE UNIT IN HAND. The runner advances the units in the approved order, with at most 1 + prefetch of them
between their Class decision and their end (prefetch is 0 by default), and never more than one MS-DIAL
Console at a time: the ledger's console_slot is a singleton, and Interactive refuses a second Console on
one unit. A unit that waits - for a retry, for disk, for its turn as a split part - leaves the hand, so
the next unit starts: a unit failure never stops the campaign. A unit waiting for disk holds back only
new work behind it; a retry or a split part, which already has its raw data and is what frees space,
still enters the hand.

EVERY STEP IS A COMMITTED TRANSITION. A step opens an attempt (committed), makes its one call, and then
commits the unit's next state, the attempt's end and whatever else records why, in one transaction.
Nothing between two commits is left undone by a crash except that one call, and `reconcile` finds out
whether it happened: a download is found by the lease its manifest records, a Console start by the run
attempt and the boundary-4 crossing Interactive writes into the unit manifest before the job exists. So
a crash at any committed transition resumes without a second download or a second Console
(tests/test_campaign_resume.py stops the runner at every commit and checks it).

WHAT THIS MODULE NEVER DECIDES. Whether a unit may run: that is Interactive's campaign_disposition,
read after the raw-header preflight (policy.read_disposition), and acted on only once Interactive
applied it under the approval (0.5.17). The Class digest, the libraries, the Console and the extractor
were fixed by the approved manifest; a change pauses the campaign.

THE RULES are the user's, as policy.py writes them down: a failed unit is retried twice and then its raw
data are deleted; raw data are deleted once the outputs are produced and the mzTab-M validates, with the
gate verdict recorded beside the deletion, whatever it is; skipped and excluded units' raw data are
deleted too; a short disk pauses the campaign; a before-production FAIL stops the unit's run only for a
check that breaks results (blocks_run), as does such a check left not evaluable where it is required,
and the unit then counts as failed, while any other FAIL is recorded and the unit runs; a
before-production gate that gives no usable report holds the unit (gate_held), unrun and uncounted with
its raw data kept, until a recheck gives one, while the other units go on. "Stop" is per unit, never the
runner's: what pauses the whole campaign is what every unit would meet alike (a pin change, a short disk,
a repository outage, a backend that does not answer, whichever call it does not answer, a job's poll or
the diagnostic's estimate), and each such pause lifts by itself. A reply or a record of Interactive's that
the runner cannot read or act on for one unit holds that unit (contract_held) as a missing report does: a
job poll whose reply cannot be read is never taken for a lost job, so the unit waits while the job's
Console or lease runs and is then held at that poll. A deletion Interactive cannot make as called leaves
the unit's raw data held. A held unit keeps the runner going, as a retry does: run --until-idle returns only once no unit waits
for a recheck, so the rechecks every few hours happen. Every production attempt is recorded in the Catalog
as it ends. Raw data
the rules delete and Interactive would not are "held", counted apart (summary), never reported as kept
or deleted, and looked at again when the runner starts, every few hours and at an operator's
release-held, until Interactive's own deletion takes them. One refusal holds them for a person instead
(policy.RAW_HELD_REFUSALS: Interactive found that a kept member of the download is not the file that was approved, so
the unit is triaged again from the files just downloaded). Such raw data, and the unit's claims in the download store,
stay until an operator's release-held and nothing else looks at them; status says why they are held (raw_held,
for_a_person, and the unit's warnings). The runner never records a person's reading
(boundary 6): READ-1 holding the gate at exit 4 is a state it stores, and such a unit is reported as
"outputs produced", never "completed".

AN EXCLUSION AT THE DOWNLOAD (the contract of 2026-10-15). A unit ends excluded for three reasons, each
Interactive's decision and none the unit's failure: preflight_exclude (the raw-header campaign_disposition),
download_blocked (Interactive refused the download before any byte) and declared_inputs_unsupported_format
(policy.download_exclusion: the lease's attribute stage found that every declared analysis input it lacks is a
declared archive whose files MS-DIAL opens none of, and its failed-lease record says decision "exclude"). The last
is read wherever a download ends failed, from the job's poll (_download_ended: the record the job's lease wrote into
the unit manifest, else the copy Interactive 0.5.40 gives the job as its download_failure) or, for a job the backend
lost, from the unit manifest (_download_lost), and only from a record of this job's lease (a record an earlier job's
lease left says nothing of a unit retried since): nothing is counted, nothing is retried, and the discard deletes the
unit's raw data under boundary 5 as for every exclusion. A failed lease whose record carries no such disposition (an
Interactive before the contract, or any other attribute failure) is a failure, retried as before. status counts
the excluded units by reason (excluded_by_reason).

A DISPOSITION THAT HOLDS (the AIF rule of 2026-10-07, Interactive 0.5.31). A multi-collision-energy AIF unit waits
for a patched Console: Interactive's campaign_disposition says "skip" with hold true and the reason
aif_multi_ce_awaiting_console. The runner holds the unit (disposition_held) instead of ending it as skipped: it
has not run, its raw data are kept, nothing is counted against it, it is reported as held, and the other units
go on. Unlike gate_held and contract_held, no recheck comes by itself, at a start or every few hours, since
nothing changes until the Console does: only an operator's recheck-held (or retry) for the unit makes its
preflight again, and Interactive decides it anew. A held unit does not keep run --until-idle running, nor
make the hourly scheduled start a campaign with work left (remaining_work); a later campaign planned with
--replan-from takes it up again (plan.NOT_REPLANNED does not name the state). An operator's skip of the unit is
the explicit decision that lifts the hold (the agreed contract of 2026-10-07): its discard passes Interactive
release_disposition_hold, which nothing else here passes. A split parent's release passes it only when every part
its disposition holds has its own operator's skip: Interactive's release lifts the hold of every held part it is
told to, so one part's skip must not lift another's. While a held part has none (it ended failed or stopped while
held), the parent's raw tree is kept, and the parent is reported as waiting for that part. Interactive never
discards a held unit or a held split part without it: a held unit's discard made otherwise keeps its raw data
(kept), and an Interactive whose discard cannot take the release leaves them held.

THE PATCHED CONSOLE (MsdialWorkbench #825, Interactive 0.5.34). The preflight and classify_preflight are sent the
pinned Console's path, so Interactive decides a multi-energy AIF unit for the Console that will run it: with #825
it runs as AIF under policy.AIF_MULTI_CE_RULE (the disposition records aif_multi_ce_run and its probe of the
Console), without #825 it is held as above. An operator's recheck-held of such a unit, once the campaign's pinned
Console has #825, therefore brings it through: the preflighted transition and a disposition_hold_lifted event say
what held it and what now runs it, and status counts it under multi_energy_aif_runs. The gate's ACQ-1 refuses such
a run where the Console the run manifest records lacks #825. An Interactive before 0.5.34 is not sent the path
and holds every such unit, as before. Inputs whose energy sets differ run as well with Interactive 0.5.36 (user
decision, 2026-10-08, "run as is"; policy.energy_sets_differ): the unit's status carries
AIF_ENERGY_SETS_DIFFER_WARNING, status counts it under multi_energy_aif_runs.energy_sets_differ, and the preflight
attempt and a disposition_hold_lifted event carry the disposition's warnings. A unit 0.5.34-0.5.35 held for them
(policy.HOLD_CE_DIFFERS) waits for an operator's recheck-held, as every disposition hold does.

AUTOMATIC RT CORRECTION (decided 2026-10-07). A campaign whose recorded policy pins it
(policy.automatic_rt_correction_pinned) sends every Console start execute_automatic_rt_correction true and the
policy's maximum anchors (12), over the profile, as it sends the peak-count targets; the zero-threshold
diagnostic is sent them too, and Interactive turns the correction off for it. A production run whose Console
could not select anchors writes policy.AUTOMATIC_RT_FAILED_LINE and exits -1 with no output, and would again on
every retry: the failed attempt records automatic_rt_correction_failed, and with the policy's fallback the
unit's next attempts run without the correction. Its campaign record (automatic_rt_correction) and its status
row say so. Without the fallback the unit is retried and ends as any failure does. Each start is also sent
policy.AUTOMATIC_RT_BLANK_ANSWER: true (a Blank's model interpolated by analytical order) only where the order
Interactive recorded with the analysis CSV is the raw headers' or the repository sample table's, false (a Blank
keeps its measured RTs) for an order read from the file names or the listing, or none; the campaign record says
which, and the prepare_run attempt keeps Interactive's plan warnings.

WHAT RAN IS RECORDED, BESIDE WHAT WAS APPROVED (2026-10-24). A run's records - the Catalog's analysis_run and
campaign-record.json - name the libraries the approval names (libraries_authorized, the pins) and the ones the run
loaded (libraries_as_run): Interactive's finalisation of that run where it is the run's own, else the run manifest
the run was prepared with (libraries_as_run_source says which). Where the two differ, a
libraries_differ_from_authorization event says how. Until then both records named the pins alone, and so named the
approved LBM2 for the preflight units that had loaded the official one. msdial_version is the pinned Console's
version, as its build recorded it.

A DOWNLOAD SEVERAL UNITS SHARE (2026-10-24). Interactive's lease fetches through the accession's download store,
whose gc deletes an object, under the approval, once no live claim keeps it; only a pending claim, which a batch
approval's pre-claim makes, keeps one for a unit that has not started. The runner made none, so with raw data deleted
after each unit the first unit's cleanup let the store collect the object its siblings were next to fetch, and each
fetched it again (MPST000012's four units fetched one 14.78 GB tar four times), while the plan's summary said each
shared object was fetched once. Now, before any unit of a download group of more than one unit downloads, the runner
claims the group's objects for every other unit of it that will still download (_claim_shared_downloads, through
Interactive's pre_claim_downloads, with the Catalog's URLs). A unit that ends without validated outputs (excluded,
skipped, failed, stopped) releases what it claimed and never read (_release_shared_claims), so the store collects an
object no sibling still needs; a claim its lease materialized is released by Interactive's cleanup or discard, as
before. The finished download's attempt records what the lease moved (download_transfer), and status adds it up
(summary: downloads), so a shared object fetched again shows. A group of one unit is downloaded as before.

A .WIFF IN PLACE OF ITS .WIFF2 (the user's decision of 2026-10-31; Interactive 0.5.55). The positive part of MB-POST
MPST000048 hung three times out of three in the .wiff2 reader while its files were read in parallel. Where a Console
job of a unit or split part - its diagnostic or its production run - fails or times out, the unit analyses a .wiff2 and
it has an attempt left, the runner asks Interactive to switch its inputs to the .wiff beside them
(Runner._wiff_fallback). Interactive switches a DDA unit only, once, and only where every .wiff2 has its .wiff with that
.wiff's .wiff.scan, and records the switch in the unit manifest (encoding_fallback). Where it switched, the attempt
that failed counts as every failed attempt does, and the unit's next attempt resumes at its metadata preparation
(preflighted), not at the step that failed: the analysis CSV, the diagnostic and its threshold, and the run bundle
are made again on the files that now run, and the remaining attempts run on the .wiff. The switch is an attempt of its
own (wiff_fallback, never counted), a wiff2_to_wiff_fallback event, a part of the failed attempt's detail, and is
named in the unit's campaign-record.json and in the provenance of every Catalog analysis_run recorded after it. Where
Interactive refuses (a DIA unit, a .wiff without its .wiff.scan, a unit already switched) or has no such tool, the
retry is exactly what it was. A switch whose reply was lost is found in the unit manifest and adopted. The runner sends
the switch the pinned extractor, with which Interactive reads each .wiff's own header first. Whichever path brings a
switched unit to metadata_prepared or prepared - a retry, an interruption, a Console job the backend lost - a unit whose
inputs were switched after its metadata was last prepared goes back to preflighted first (_stale_after_wiff_fallback), so
no Console starts on a CSV, threshold or run bundle of the .wiff2. The unit record and the Catalog's run records read the
switch from the unit manifest, with its boundary-4 crossing.

.WIFF FIRST FOR DDA (the user's decision of 2026-11-04; Interactive 0.5.58). The verification campaigns V6, V7 and V8
hung on MPST000048's multi-file .wiff2 production run on both polarities every time; the .wiff ran in minutes. Under
the campaign policy's wiff_first_for_dda (on by default), a unit or split part about to have its metadata prepared for
the first time, whose input candidates name a .wiff2 and which records no switch, is switched before anything reads its
input list (Runner._wiff_first): the same tool under policy.WIFF_FIRST_RULE, with no failed job and the pinned
extractor. Interactive decides as for the fallback - DDA only, every .wiff2 with its .wiff and that .wiff's .wiff.scan,
each .wiff's own header one DDA sample in the unit's polarity - and refuses otherwise. It is asked once per unit, an
attempt of its own (wiff_first, never counted), and a switch is said in a wiff_first_for_dda event. A refusal, an
Interactive without the rule (before 0.5.58) and an error leave the unit on its .wiff2, where the fallback above still
answers a failure; a unit switched under either rule is never switched again. A switch whose reply was lost is found
in the unit manifest and adopted.

A CURATED SELECTION (the integration contract's B, 2026-11-16). A unit planned from a triage file (plan --triage-dir)
carries its curated_selection in the approved manifest, which the runner reads from campaign-manifest.json once its
sha256 is the approved digest (a manifest that is not stops each unit at its handoff, manifest_digest_changed).
Whether a unit is curated, and its workspace, are what the approval recorded in the ledger (triage_recorded, in the
approval's transaction), so a manifest that later cannot be read or changed never turns a curated unit into a plain
one: before each step that reads the selection, a lock that may pass waits, a unit with no raw data ends
stopped_policy_drift, and one past its download is held with its raw data (contract_held), both
manifest_digest_changed (_curated_guard), with a terminal_refusal in the decision ledger for a unit that ends so.
At the handoff the triage is copied beside the handoff copy as handoffs\\<unit_key>\\<unit_id>.json, its decision
record as <unit_id>.record.json beside it (the layout Interactive looks for, WS0 decision 2), and each must hash to
what the manifest names (else stopped_policy_drift, triage_digest_changed or triage_record_digest_changed). The
Catalog handoff taken now must be the triaged one (triage.catalog_handoff_sha256) in the evidence the triage read: byte
for byte, or (WS0 decision F, 2026-11-17, superseding decision A's ratification-only scope) in every value Interactive's
verify_handoff_copy compares, which leaves out the sidecar paths and what the Class decides (curated.HANDOFF_CLASS_KEYS,
Interactive's own value: the class_proposal, the Class-derived blocking_reasons codes, and next_action and
ready_for_download_planning where no other blocking reason changed). The triage runs before the Class is saved, and the
Class binds through its own ratification: the copy's class_proposal must be the approved proposal, accepted and
ratified under this campaign's approval (curated.class_binding; another proposal stops the unit, class_digest_changed,
and an unratified one, or a copy with no class_proposal key at all, is held, class_not_ratified, and rechecked from
pending), beside _state_pending's class-digest drift stop. The Class is checked in the bytes copy_handoff hashed
(copy_sha256), and the download start hashes the copy and its sidecars again: one changed since is held
(contract_held, handoff_copy_changed) and rechecked from class_settled, which takes the handoff again. The triaged
bytes are read from the decision record's catalog_handoff input or the accession's inputs\\<unit_id>\\handoff.json and
kept beside the copy (handoff.triaged.json); a handoff that differs in anything else, or whose triaged bytes are not
kept, is held for a person (contract_held, triage_handoff_changed), never passed on its rows (WS0 decision 7). The download passes Interactive curated_selection_path (the copy), decision_record_path
(the original record, beside the inputs\\ it binds), original_handoff_sha256 (the triaged handoff's),
original_handoff_path (the triaged bytes: the Catalog's as taken where they are those, else handoff.triaged.json) and
curated_selection_validator, so an Interactive that cannot apply the selection refuses
(a contract hold) instead of running the unit on its whole study's files; a child of a triaged unit passes its child
key, and a unit whose workspace is not its Catalog unit id (a child, or a reopened unit <unit_key>@<campaign_id>)
passes workspace_unit_key (WS0 decision 5), so the outputs of the run it replaces are never written into. After the
download the unit manifest must record, under project.repository_metadata.curated_selection (WS0 decision 4; the top
level is read too), the selection Interactive applied with the same triage sha256, and Interactive's selection_sha256
(msdial-selection-canonical.v1) must equal the plan's (else contract_held, curated_selection_not_recorded or
curated_selection_selection_mismatch); curated_selection_applied records both and whether they are equal. A refusal no
retry can change (policy.not_retryable: the attribution coverage gate, a curated selection Interactive refuses, the
cross-unit check) ends the unit failed, terminal reason attribution_refused, with no retry counted. The units of one
download group that carry a selection wait at preflighted until every sibling has a unit manifest or has ended before
its download (WS0 decision B: a sibling held before its download, at its handoff say, is waited for, so it never
reaches the check after a sibling has run); then Interactive's msdial_repository_cross_unit_check runs once over their
manifests (rules P, C, S and D), read by its own keys (verdict "passed" or "refused", reasons; WS0 decision 3) and by
position, and each refused unit ends so. A group with a single surviving member is not sent: the verdict is
not_applicable, single_member (WS0 decision 6), recorded once for every curated unit alone in its group as well. A
unit that still reaches the check after the group was judged (a retry of a unit that ended before its download) is
checked after the units that already passed, so rule D refuses it and never a unit that already ran. Where a verdict
refuses a unit that already passed (rules P, C or S can), the newcomers are refused with it, and the passed unit is
never left silently done: it ends invalidated_after_done (terminal; at once if it is done, else in place of done),
its outputs and raw data left as they are and flagged invalid in its campaign record, the Catalog's run record, the
status export and the decision ledger (terminal_refusal), with the question cross_unit_refused_after_done for a
person. A header that disagrees with the triage is
Interactive's disposition hold (triage_header_disagreement), which waits for a person as every disposition hold does;
a unit Interactive recorded no header reconciliation for is not run (contract_held,
curated_selection_reconciliation_not_recorded). Interactive's reconciliation items are copied into the ledger's
header_reconciliation event, never into the review log. A request on a curated unit that answers a question
(--question-code, with the named person in --by) is that person's person_answer, in the ledger and in the accession's
review log with only the fields section 2.4 names (by, question_code, answer, channel); any other request is an
operator_request event (WS0 decision 8). Each decision step is a campaign event in the decision ledger
(curated.DECISION_KINDS, each with its standing, with workspace-relative paths only), which campaign-runner.py
decisions exports, append only and hash chained.

DOWNLOAD-ONLY UNITS (plan --download-only-held, the author's decision of 2026-11-19). A unit the approval recorded as
download-only (its download_only_planned event, read from the ledger, else the approved manifest's download_only) is
downloaded as every unit is (its Class, its handoff, the disk guard, boundary 1, the shared download store and its
claims), then, without a preflight or any Console start, ends kept (terminal_reason download_only_kept), raw disposition
kept, with a download_only_kept event that names its reasons, its raw directory and its bytes. Its raw data are never
deleted by the campaign, whatever the retention: _discard_raw keeps them for any ending (an operator's skip, an
Interactive exclusion after the fetch), and its claims in the store are released without the boundary 5 approval, so the
store never collects what its raw tree holds; a run unit of the same download group deletes only its own hardlinks.

POLARITY-SPLIT UNITS (plan --polarity-split, the author's decision of 2026-11-19). The two children of a polarity-
switching unit, <unit_id>-pos and <unit_id>-neg, are two run units of one Catalog unit and one download group, each in
its own workspace with a curated selection derived from the parent's triage (curated_selection.polarity_split,
recorded at the approval as polarity_split_planned). They run one after the other, as every unit does (one Console at a
time; the plan puts them side by side, and with the wait below the child that downloads second runs first). Their raw
data follow the rules of a shared
download group, unchanged: both carry a selection, so the first to be preflighted waits until its sibling holds a unit
manifest (or ended before its download) before the cross-unit check (WS0 decision B), and neither runs before both
have downloaded; each downloads into its own workspace as hardlinks to the store's one copy, so a child's cleanup after
its validated outputs, or its discard after a failure or an exclusion, deletes only its own hardlinks, and the bytes go
once both children's trees are gone. Interactive (0.5.70) keys each child as <unit_id>-pos or <unit_id>-neg (its
analysis_unit_id, its manifest and approval entry, its store claims), so the runner pre-claims and releases a child's
claims under that key (_store_unit_id) and a sibling's release never takes them; Interactive deletes raw data only
through these per-unit cleanup and discard calls. A child whose files hold no scan of its polarity is excluded at its
preflight (polarity_split_no_scans_of_child_polarity) as any unit is, and its sibling still runs. A sibling that ended
before its download (a failure, a skip) releases its claims as any unit of a group does, and the other child then
downloads on its own. The check never compares the two children with each
other, whose identical inputs at opposite polarities the decision allows (rule D would refuse the second); each is
compared with the group's other units as before, and with none it is not applicable (polarity_split_sibling). The
triaged handoff and the review log are read beside the parent's triage (curated.triage_home).
Two partner units run at their own polarities (the author's decision of 2026-11-20: two Catalog units a repository
registered at opposite polarities over one set of polarity-switching files; polarity_split_planned names the partner)
are treated as these siblings in every rule above: they share their download group by their shared objects, so the
barrier, the per-unit hardlink trees and the deletion only after both have ended hold unchanged, and the check never
compares the two with each other (_polarity_siblings).
A kept unit is not retried (retry restarts only failed, excluded, skipped and stopped units).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from . import curated, person_separation
from . import ledger as ledger_module
from . import policy

UNIT_RECORD_SCHEMA = "msdial-campaign-unit-record.v1"
STATUS_SCHEMA = "msdial-campaign-status.v1"
IN_FLIGHT = ("downloading", "diagnosing", "running")
IDLE = ("pending",) + ledger_module.WAITING_STATES
# Pauses under which nothing new starts; jobs already running are still watched to their end. This runner
# makes no "contract" pause (it holds the unit instead, contract_held); one an earlier runner left in the
# ledger still blocks until an operator resumes.
BLOCKING_PAUSES = ("operator", "contract", "pin", "resource") + ledger_module.FAULT_PAUSES
# Units held for a recheck that comes by itself (and at an operator's recheck-held), counted nothing.
HELD_STATES = ledger_module.HELD_STATES
# A unit's end once its outputs exist, and the discard that ends one without them. A step here that raises
# is tried again later without counting against the unit, still ending as it was going to: nothing after
# the outputs exist turns a unit into a failed one, or rewrites what became of its raw data.
END_STATES = ("run_done", "published", "gated", "releasing", "discarding")
JOB_COLUMN = {"downloading": "download_job_id", "diagnosing": "diagnostic_job_id", "running": "run_job_id"}
# Interactive's entry points that write a boundary-4 crossing, with the job id, before the job exists.
CONSOLE_ENTRY_POINT = {"tuning": "peak_count_diagnostic", "run": "agent_run"}
# Lease statuses that are not a finished download.
UNFINISHED_LEASE = frozenset({"downloading", "download_failed", "discarded"})
# A split part's statuses Interactive already counts as ended without validated output (_part_end); a part
# ending in any other has its end recorded by its own discard (_end_part).
PART_ENDED_STATUSES = frozenset({"skipped_by_preflight", "excluded_by_preflight", "discarded"})
# A download job waiting for another unit's lease to fetch an object they share (plan item 15's store): it
# moves no bytes of its own meanwhile, so it is neither stalled nor ended.
WAITING_FOR_SHARED = "waiting_for_shared_download"
TSV_COLUMNS = (
    "unit_key", "catalog_unit_id", "repository", "accession", "role", "parent_unit_key", "state",
    "terminal_reason", "report_terms", "outputs_produced", "gate_exit_pre", "gate_exit_final",
    "raw_disposition", "failures", "interruptions", "run_job_id", "minimum_peak_height", "threshold_step",
    "workspace", "warnings",
)
# A unit that ran and that a later cross-unit check of its download group refused (WS0 decision B, 2026-11-17): its
# outputs are kept and flagged invalid, never deleted by the runner, and the question below waits for a person.
INVALIDATED_AFTER_DONE = ledger_module.INVALIDATED_AFTER_DONE
INVALIDATION_QUESTION = "cross_unit_refused_after_done"
INVALIDATED_AFTER_DONE_WARNING = (
    "invalidated after done: a later cross-unit check of its download group refused this unit after it had run; its "
    "outputs are kept but are not valid for redistribution, and a person decides (withdraw them, or re-triage and "
    "reopen the unit)"
)
# What the status export says of a download-only unit that ended kept (plan --download-only-held, 2026-11-19).
KEPT_WARNING = (
    "kept: a download-only unit, downloaded and kept for a person's review with its reasons; it was not run, and the "
    "campaign never deletes its raw data"
)
# What the status export says of a unit whose raw data are held for a person (policy.RAW_HELD_REFUSALS); the refusal
# and its reason, the unit's raw_detail, are added.
RAW_HELD_FOR_PERSON_WARNING = (
    "raw data held for a person: the campaign deletes them only at an operator's release-held for the unit, once they "
    "are no longer needed for the new triage"
)
# What the status export says of a unit in gate_held (the user's rule of 2026-10-02), and of one in
# contract_held (that rule applied to a reply or a record the runner cannot read: "stop" is per unit).
GATE_HELD_WARNING = (
    "held: the before-production gate gave no usable report, so the unit has not run, its raw data are kept "
    "and nothing is counted against it. The gate is run again at the runner's next start, every few hours "
    "while it runs and at an operator's recheck-held"
)
CONTRACT_HELD_WARNING = (
    "held: Interactive gave a reply or a record for this unit that the runner cannot read or act on, so the "
    "unit goes no further, its raw data are kept and nothing is counted against it. The step it was held at "
    "is made again at the runner's next start, every few hours while it runs and at an operator's recheck-held"
)
# The hold of a curated unit whose handoff copy (or a sidecar it names) no longer hashes to what the handoff step
# recorded (ports.copy_handoff) and checked (curated.class_binding): the download never passes a copy nobody checked.
HANDOFF_COPY_CHANGED = "handoff_copy_changed"
# The flag on a failed production attempt whose Console could not select anchors for automatic RT correction,
# and what the status export says of a unit whose later attempts therefore ran without it.
AUTOMATIC_RT_FAILED = "automatic_rt_correction_failed"
AUTOMATIC_RT_FALLBACK_WARNING = (
    "automatic RT correction off: the Console could not select anchors for this unit's alignment, so its later "
    "attempts ran without the correction the campaign pins (automatic_rt_correction_fallback)"
)
# What the status export says of a unit in disposition_held (the AIF rule of 2026-10-07).
DISPOSITION_HELD = ledger_module.DISPOSITION_HELD
# The flag an operator's skip of a disposition_held unit carries (terminal_detail), and the argument of
# Interactive's discard and split-parent release that lifts a disposition hold (the agreed contract of
# 2026-10-07): without it Interactive never discards a held unit or a held split part, approval or not.
RELEASE_HOLD = "release_disposition_hold"
DISPOSITION_HELD_WARNING = (
    "held: Interactive's campaign disposition holds this unit (a multi-collision-energy AIF unit waits for a "
    "patched Console, one with MsdialWorkbench#825, or an AIF input's collision energies are unrecorded, or, "
    "under an Interactive before 0.5.36, its AIF inputs' collision energies differ), so it has "
    "not run, its raw data are kept and nothing is counted against it. Only an operator's recheck-held for the "
    "unit makes its preflight again, decided for the pinned Console; nothing rechecks it by itself"
)
# The event a recheck writes when a unit Interactive's disposition held is decided anew and no longer held (with
# Interactive 0.5.34 and a pinned Console that has #825, a multi-energy AIF unit then runs as AIF).
DISPOSITION_HOLD_LIFTED = "disposition_hold_lifted"
# What the status export says of a unit that runs as multi-energy AIF although its inputs record different energy
# sets (user decision, 2026-10-08, "run as is"; Interactive 0.5.36): why it ran, and that it is on record.
AIF_ENERGY_SETS_DIFFER_WARNING = (
    "recorded: this multi-energy AIF unit's inputs record different MS2 collision-energy sets, and it runs as AIF "
    "as it is (user decision, 2026-10-08; " + policy.AIF_CE_SETS_DIFFER_RECORDED + "): the Console with "
    "MsdialWorkbench#825 processes each file with its own representative collision energy, so representative "
    "energies can differ between files. Its disposition's aif_multi_ce_run records the sets"
)
# Where a run record's libraries_as_run were read (Runner._libraries_as_run): Interactive's finalisation of the run,
# or, before it, the run manifest the run was prepared with. And the event that says a run's libraries are not the
# approved ones (library_differences).
FINALISATION_LIBRARIES = "console_run_finalisation"
PREPARED_LIBRARIES = "prepared_run_manifest"
LIBRARIES_DIFFER = "libraries_differ_from_authorization"
# The events of a download several units share (Runner._claim_shared_downloads, _release_shared_claims): the claims
# made for the siblings before a unit of the group downloads, the claims a unit that ended released, and either one
# that could not be made.
SHARED_DOWNLOAD_CLAIMED = "shared_download_claimed"
SHARED_DOWNLOAD_NOT_CLAIMED = "shared_download_not_claimed"
SHARED_DOWNLOAD_RELEASED = "shared_download_released"
SHARED_DOWNLOAD_NOT_RELEASED = "shared_download_not_released"
# A unit's switch from its .wiff2 to the .wiff beside them after a Console job failed (the user's decision of
# 2026-10-31, policy.WIFF_FALLBACK_RULE): the event that says it, and the attempt step each ask for it is recorded as
# (ok where Interactive switched, blocked where it refused or lacks the tool; never counted).
WIFF_FALLBACK = "wiff2_to_wiff_fallback"
WIFF_FALLBACK_STEP = "wiff_fallback"
# A unit's switch to its .wiff before its first metadata preparation (the user's decision of 2026-11-04,
# policy.WIFF_FIRST_RULE): its event, and the attempt step the one ask for it is recorded as (never counted).
WIFF_FIRST = "wiff_first_for_dda"
WIFF_FIRST_STEP = "wiff_first"


@dataclass
class Ports:
    """What the machine acts through. tests/ pass fakes with the same methods; scripts/campaign-runner.py
    passes ports.InteractivePort, CatalogPort, GatePort, LocalDisk, SystemClock, PinReader and
    BackendSupervisor."""

    interactive: Any
    catalog: Any
    gate: Any
    disk: Any
    clock: Any
    pins: Any
    backend: Any = None
    available_commit: Any = None


def _releases_hold(unit: Mapping[str, Any]) -> bool:
    """Whether the unit ended by an operator's skip of its disposition hold (RELEASE_HOLD in terminal_detail)."""
    return _loads(unit.get("terminal_detail")).get(RELEASE_HOLD) is True


def _held_by_disposition(unit: Mapping[str, Any]) -> bool:
    """Whether the last disposition the runner read for the unit holds it (a skip with hold true), as Interactive's
    held_by_disposition reads the manifest's. A recheck whose preflight decided anew replaces the record; one
    whose preflight never answered leaves it, as it leaves Interactive's hold."""
    record = _loads(unit.get("disposition_json"))
    return record.get("disposition") == "skip" and record.get("hold") is True


def _parts_still_held(parts: Iterable[Mapping[str, Any]]) -> list[str]:
    """The split parts their disposition holds that no operator's skip released: each keeps its parent's raw
    tree (the agreed contract of 2026-10-07; review r9-32 of PR #32)."""
    return [str(item["unit_key"]) for item in parts if _held_by_disposition(item) and not _releases_hold(item)]


def _loads(text: str | None) -> dict[str, Any]:
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _failed_job_ids(record: Mapping[str, Any]) -> set[str]:
    """The Console jobs whose failure a switch from .wiff2 to .wiff answered, as its record names them."""
    return {str(item.get("job_id") or "") for item in record.get("failed_jobs") or [] if isinstance(item, Mapping)}


def _flag(value: Any) -> bool | None:
    """A ledger 0/1 column as a record's true or false, and NULL as null."""
    return None if value is None else bool(value)


def _read_object(path: Path) -> dict[str, Any]:
    """A JSON object on disk, or {} where there is none or it cannot be read."""
    try:
        return _loads(path.read_text(encoding="utf-8-sig"))
    except OSError:
        return {}


def _console_version(console: Mapping[str, Any]) -> str:
    """The pinned Console's version for the Catalog's msdial_version: the version its pin records (its build's own
    version output, ports.console_version), else the commit its build provenance names; "" where neither is known,
    and where that build provenance does not describe the pinned bytes (provenance_matches not true, review 2): a
    record left beside a rebuilt or replaced Console names another build."""
    if console.get("provenance_matches") is not True:
        return ""
    version = str(console.get("version") or "").strip()
    head = str(console.get("recorded_git_head") or "").strip()
    return version or (f"commit {head}" if head else "")


def as_run_libraries(entries: Iterable[Any]) -> list[dict[str, Any]]:
    """Library records as a run record names them: file name and sha256, with the role (lbm, msp, text) and the
    library kind (acquired, predicted) where the record gives them, and never a location."""
    found = []
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name") or entry.get("filename") or "").strip() or str(entry.get("path") or "").strip()
        name = name.replace("\\", "/").rsplit("/", 1)[-1]
        if not name:
            continue
        item = {"name": name, "sha256": str(entry.get("sha256") or "").strip().casefold()}
        for key in ("role", "library_kind"):
            if str(entry.get(key) or "").strip():
                item[key] = str(entry[key]).strip()
        found.append(item)
    return sorted(found, key=lambda item: (item["name"].casefold(), item["sha256"]))


def library_differences(
    authorized: Iterable[Mapping[str, Any]], ran: Iterable[Mapping[str, Any]], ion_mode: str
) -> dict[str, list[str]]:
    """How the libraries a run loaded differ from the ones its approval names, by file name (compared without case):
    loaded and not approved; loaded with another sha256 than approved, or with none recorded; and, where the
    approval says which ion modes load each library (plan.library_pins), approved for the run's ion mode and not
    loaded; and, where both state one, loaded as another library kind than approved (an in-silico MSP searched as
    acquired, or the reverse; 2026-10-28). Each list is empty when the two agree."""
    from .plan import library_kind  # as the Console reads a library kind; imported late, as plan.py imports from here

    approved = {str(item["name"]).casefold(): item for item in authorized}
    loaded = {str(item["name"]).casefold(): item for item in ran}
    moded = any("ion_modes" in item for item in approved.values())
    named = {key: item for key, item in loaded.items() if key in approved}
    return {
        "library_kind_differs": sorted(item["name"] for key, item in named.items()
                                       if item.get("library_kind") and approved[key].get("library_kind")
                                       and library_kind(item["library_kind"]) != library_kind(approved[key]["library_kind"])),
        "not_authorized": sorted(item["name"] for key, item in loaded.items() if key not in approved),
        "sha256_differs": sorted(item["name"] for key, item in named.items() if item.get("sha256")
                                 and item["sha256"] != str(approved[key].get("sha256") or "").casefold()),
        "sha256_unrecorded": sorted(item["name"] for item in named.values() if not item.get("sha256")),
        "authorized_not_run": sorted(item["name"] for key, item in approved.items()
                                     if moded and ion_mode in (item.get("ion_modes") or []) and key not in loaded),
    }


def _merge(base: Mapping[str, Any], extra: Mapping[str, Any]) -> dict[str, Any]:
    """base updated by extra, nested objects merged key by key."""
    merged = dict(base)
    for key, value in extra.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = _merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def resolve_library_references(value: Any, libraries: Mapping[str, str]) -> Any:
    """Replace every "library:<file name>" in a profile with where that library is on this machine.

    The approved profile names libraries by file name only; the location comes from the git-ignored
    resource map at run time and goes nowhere but the call to Interactive.
    """
    if isinstance(value, str) and value.startswith("library:"):
        name = value[len("library:"):]
        if name not in libraries:
            raise KeyError(f"The profile names library {name}, which the resource map does not locate.")
        return str(libraries[name])
    if isinstance(value, Mapping):
        return {key: resolve_library_references(item, libraries) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve_library_references(item, libraries) for item in value]
    return value


def started_console_job(
    manifest: Mapping[str, Any] | None, kind: str, since: datetime, known: Iterable[str] = ()
) -> str:
    """The job a Console start made for this unit at or after `since`, from the unit manifest, or ''.

    Interactive writes the boundary-4 crossing with the job id into the manifest before the job exists,
    and opens a run attempt before the Console starts; either is proof that the start call happened,
    whatever became of its reply. A job the ledger already knows for the unit is an earlier start's.
    """
    manifest = manifest or {}
    known = set(known)
    for item in reversed(list(manifest.get("run_attempts") or [])):
        started = policy.parse_iso(item.get("started_at")) if isinstance(item, Mapping) else None
        if started and started >= since and item.get("kind") == kind and item.get("job_id") and item["job_id"] not in known:
            return str(item["job_id"])
    for item in reversed(list(manifest.get("campaign_authorizations") or [])):
        if not isinstance(item, Mapping):
            continue
        validated = policy.parse_iso(item.get("validated_at"))
        if (
            validated and validated >= since and str(item.get("boundary")) == "4"
            and item.get("entry_point") == CONSOLE_ENTRY_POINT[kind] and item.get("job_id")
            and item["job_id"] not in known
        ):
            return str(item["job_id"])
    return ""


def started_download_job(manifest: Mapping[str, Any] | None, since: datetime, known: Iterable[str] = ()) -> str:
    """The download job whose lease this unit's manifest records as begun at or after `since`, or ''."""
    manifest = manifest or {}
    started = policy.parse_iso(manifest.get("download_started_at"))
    job = str((manifest.get("lease_owner") or {}).get("job_id") or "")
    return job if job and started and started >= since and job not in set(known) else ""


def contract_problem(result: Mapping[str, Any]) -> str:
    """What a unit held for a CONTRACT result is held for: unreadable_reply for a reply that does not parse (the
    user's default of 2026-10-03), else the result's own reason."""
    if str(result.get("error_type") or "") in policy.UNREADABLE_REPLY_ERRORS:
        return "unreadable_reply"
    return str(result.get("reason") or "contract")


def _group(unit: Mapping[str, Any]) -> str:
    """The unit's download group: the units that share download objects."""
    return str(unit.get("download_group_id") or unit["unit_key"])


def _downloads_next(unit: Mapping[str, Any]) -> bool:
    """Whether the unit's next call to a repository is its download: it holds no raw data yet."""
    state = unit["resume_state"] if unit["state"] in ledger_module.WAITING_STATES else unit["state"]
    return state in ("pending", "class_settled", "handoff_ready")


def _fetched_bytes(manifest: Mapping[str, Any] | None) -> int:
    """The bytes of the objects a failed lease had fetched, as its record lists them (downloads)."""
    return sum(int(item.get("size_bytes") or 0) for item in (manifest or {}).get("downloads") or [] if isinstance(item, Mapping))


def download_transfer(manifest: Mapping[str, Any] | None) -> dict[str, Any]:
    """What a unit's lease moved through the accession's download store, as its unit manifest's download_cache records
    it: transferred_bytes, the objects it fetched, of them the ones it fetched again (refetched: the store had held
    an object for the URL and no longer did) and the ones it found there (cache_hits). {} for a lease that fetched
    without the store. A unit's downloaded_bytes are what its raw tree holds, the same for a unit that fetched a
    shared object and one that found it in the store, so only this shows a refetch."""
    cache = (manifest or {}).get("download_cache")
    if not isinstance(cache, Mapping):
        return {}
    objects = [item for item in cache.get("objects") or [] if isinstance(item, Mapping)]
    transferred = cache.get("transferred_bytes")
    return {"transfer": {
        "transferred_bytes": int(transferred if transferred is not None
                                 else sum(int(item.get("transferred_bytes") or 0) for item in objects)),
        "objects_fetched": sum(1 for item in objects if not item.get("cache_hit")),
        "objects_refetched": sum(1 for item in objects if item.get("action") == "refetched"),
        "cache_hits": sum(1 for item in objects if item.get("cache_hit")),
    }}


def thermo_raw_inputs(manifest: Mapping[str, Any] | None) -> int:
    """Thermo .raw inputs are files; a Waters .raw is a folder."""
    count = 0
    for item in (manifest or {}).get("input_candidates") or []:
        text = str(item)
        if text.casefold().endswith(".raw") and os.path.isfile(text):
            count += 1
    return count


class Runner:
    """Drives one campaign's units from the ledger. Rebuilt from the ledger alone after a crash."""

    # Consecutive polls of one job that raise before the job is given up (cancelled, and the unit's
    # attempt counted as failed); at the 30 s poll that is five minutes of a job nobody can read.
    POLL_ERROR_LIMIT = 10

    def __init__(
        self,
        ledger: ledger_module.Ledger,
        ports: Ports,
        *,
        resources: Mapping[str, Any] | None = None,
        stop: Callable[[], bool] | None = None,
    ) -> None:
        self.ledger = ledger
        self.ports = ports
        self.campaign = ledger.campaign()
        self.approval = ledger.approval()
        self.policy = policy.CampaignPolicy.from_dict(self.campaign["policy"])
        self.pins = self.campaign["pins"]
        self.profile = self.campaign["profile"]
        self.pins_automatic_rt = policy.automatic_rt_correction_pinned(self.campaign["policy"]) and bool(
            self.policy.automatic_rt_correction
        )
        self.libraries = dict((resources or {}).get("libraries") or {})
        self.redact = policy.redactor(self.libraries)
        self.directory = Path(self.campaign["manifest_path"]).parent
        self.stop = stop or (lambda: False)
        self._progress: dict[str, tuple[int, datetime]] = {}
        self._poll_errors: dict[str, int] = {}
        # Jobs this process has sent a cancel for. A cancel the ledger records and this process has not sent
        # (a crash between the two) is sent at the job's next poll.
        self._cancels_sent: set[str] = set()
        # Orphaned Consoles this process has tried to stop, and when: one that would not stop is tried again
        # only after busy_retry_seconds (a kill can wait ten seconds for the process), and recorded once.
        self._orphan_kills: dict[str, datetime] = {}
        self._orphans_recorded: set[tuple[str, bool]] = set()
        # Jobs whose poll had a reply this process could not read, said once each (_note_unreadable_poll).
        self._unreadable_polls: set[str] = set()
        # When this process last looked at the raw data held against the rules: never yet, so a runner that
        # starts (on an Interactive that may now delete them) looks first.
        self._held_checked_at: datetime | None = None
        # Whether this process has brought forward the recheck of every held unit (HELD_STATES): a runner that
        # starts makes each one's step again first (_held_units_recheck).
        self._held_units_rechecked = False
        # The approved manifest's units by unit key, kept once read from the approved bytes (_planned_units); None
        # until then. A read that failed is made again at the next call; _planned_transient says whether it may pass.
        self._planned: dict[str, dict[str, Any]] | None = None
        self._planned_problem = ""
        self._planned_transient = False
        # What the approval recorded of each curated unit in the ledger (its triage_recorded event), by unit key.
        self._approved: dict[str, dict[str, Any]] | None = None
        # What the approval recorded of each download-only unit (its download_only_planned event), by unit key.
        self._download_only_units: dict[str, dict[str, Any]] | None = None
        # What the approval recorded of each polarity-split child (its polarity_split_planned event), by unit key.
        self._polarity_split_units: dict[str, dict[str, Any]] | None = None
        self._separation_units: dict[str, dict[str, Any]] | None = None
        self._selection_classes: dict[str, dict[str, Any]] | None = None
        self._resource_retry_at = None
        self._resource_failures = 0
        self._resource_reason = ''
        self._resource_watch = {}
        self._uncommitted_console_jobs = set()
        self._resource_pause_recorded = False

    # ---- time and small helpers ------------------------------------------------------------------

    def now(self) -> datetime:
        return self.ports.clock.now()

    def stamp(self) -> str:
        return policy.iso(self.now())

    def _paused(self) -> str | None:
        runner = self.ledger.runner()
        return runner["pause_kind"] if runner["paused"] else None

    def _pause(self, kind: str, reason: str) -> None:
        self.ledger.pause(kind, str(self.redact(reason)), self.stamp())

    def _event(self, kind: str, detail: Mapping[str, Any], unit_key: str | None = None) -> None:
        self.ledger.event(kind, self.stamp(), self._event_detail(kind, detail), unit_key=unit_key)

    def _event_detail(self, kind: str, detail: Mapping[str, Any]) -> dict[str, Any]:
        """An event's detail as recorded: redacted, and for a decision-ledger kind (curated.DECISION_KINDS) with every
        absolute path made relative to the workspace root or reduced to <external>/<name>, since the decision ledger is
        released as it is and its hash chain forbids rewriting it later (WS0 decision 8)."""
        recorded = self.redact(dict(detail))
        if kind in curated.DECISION_KINDS:
            recorded = curated.portable(recorded, self.campaign["workspace_root"])
        return recorded

    def _workspace(self, unit: Mapping[str, Any]) -> Path:
        if unit.get("workspace"):
            return Path(unit["workspace"])
        root = Path(self.campaign["workspace_root"])
        # A child of a triaged unit (<unit_id>-<child_key>) and a reopened unit (<unit_key>@<campaign_id>) have
        # workspaces of their own, as the approval recorded them.
        return root / unit["repository"] / unit["accession"] / self._workspace_name(unit)

    def _workspace_name(self, unit: Mapping[str, Any]) -> str:
        """The name of the unit's workspace folder: as the approval recorded it in the ledger (triage_recorded), else
        as the approved manifest names it, else the Catalog unit id."""
        recorded = (self._approved_curated(unit) or {}).get("workspace_name")
        planned = ((self._planned_units() or {}).get(unit["unit_key"]) or {}).get("workspace_name")
        return str(recorded or planned or unit["catalog_unit_id"])

    # ---- the approved manifest and its curated selections -------------------------------------------------

    def _read_manifest_bytes(self, path: Path) -> bytes:
        return path.read_bytes()

    def _planned_units(self) -> dict[str, dict[str, Any]] | None:
        """The approved manifest's units by unit key, or None where the file is not the approved one (missing,
        unreadable, or hashing to another digest): a curated selection is read only from the bytes a person approved.

        Only a read of the approved bytes is kept for the life of the process; a failed read is made again at the next
        call, and one that may pass (an OSError other than a missing file: a lock held by a backup or a virus scan)
        sets _planned_transient, so the unit waits instead of stopping (_curated_guard)."""
        if self._planned is not None:
            return self._planned
        path = Path(self.campaign["manifest_path"])
        self._planned_transient = False
        try:
            data = self._read_manifest_bytes(path)
        except FileNotFoundError as error:
            self._planned_problem = f"the approved manifest {path} is not there: {error}"
            return None
        except OSError as error:
            self._planned_problem = f"the approved manifest {path} cannot be read now: {error}"
            self._planned_transient = True
            return None
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        if digest != self.campaign["manifest_digest"]:
            self._planned_problem = f"the manifest {path} hashes to {digest}, not the approved {self.campaign['manifest_digest']}"
            return None
        try:
            manifest = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            self._planned_problem = f"the approved manifest does not parse: {error}"
            return None
        self._planned = {
            str(item.get("unit_key") or item.get("unit_id")): dict(item)
            for item in (manifest.get("units") or []) if isinstance(item, Mapping)
        }
        self._planned_problem = ""
        return self._planned

    def _approved_curated(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """What the approval recorded of the unit's curated selection (its triage_recorded event, written in the
        approval's own transaction: the triage sha256, the selection sha256 and the workspace name), or None for a unit
        approved without one. Read from the ledger, so a manifest file that later cannot be read, or changed, can never
        turn a curated unit into a plain one (second review of PR #60, finding 1)."""
        if self._approved is None:
            self._approved = {str(event["unit_key"]): _loads(event["detail_json"])
                              for event in self.ledger.events("triage_recorded") if event["unit_key"]}
        return self._approved.get(unit["unit_key"])

    def _download_only(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """The unit's download_only block as the approval recorded it (download_only_planned, in the ledger), else as the
        approved manifest records it, or None for a unit that runs. The ledger first, so a manifest file that later
        cannot be read can never make a download-only unit a run unit."""
        if self._download_only_units is None:
            self._download_only_units = {str(event["unit_key"]): _loads(event["detail_json"])
                                         for event in self.ledger.events("download_only_planned") if event["unit_key"]}
        recorded = self._download_only_units.get(unit["unit_key"])
        if recorded is not None:
            return recorded
        planned = ((self._planned_units() or {}).get(unit["unit_key"]) or {}).get("download_only")
        return dict(planned) if isinstance(planned, Mapping) else None

    def _keep_download_only(self, unit: dict[str, Any], block: Mapping[str, Any]) -> bool:
        """End a downloaded download-only unit kept: no preflight, no Console, its raw data kept for a person's review
        (2026-11-19), with its reasons, raw directory and bytes in a download_only_kept event and its campaign record."""
        manifest = self._manifest(unit) or {}
        raw = str(manifest.get("raw_directory") or "")
        size = int(unit.get("downloaded_bytes") or 0)
        converted = (manifest.get("conversion_plan") or {}).get("outcome") if isinstance(manifest.get("conversion_plan"), Mapping) else None
        detail = {
            "standing": curated.DETERMINISTIC_CHECK, "reason": ledger_module.DOWNLOAD_ONLY_KEPT,
            "reasons": list(block.get("reasons") or []), "plan_reason": block.get("plan_reason"),
            "raw_directories": [raw] if raw else [], "downloaded_bytes": size,
            "raw_retention": "kept", "campaign_retention": self.campaign["raw_retention_policy"],
            # An Interactive whose campaign lease converts mzXML to mzML did so during the download; the conversion is
            # recorded, never taken as the reviewed conversion the decision of 2026-11-19 leaves for later.
            **({"interactive_conversion": converted} if converted else {}),
        }
        raw_detail = "download-only: kept for a person's review (2026-11-19); the campaign never deletes it"
        self._write_record(unit, ledger_module.KEPT, ledger_module.DOWNLOAD_ONLY_KEPT, "kept", raw_detail)
        self._event_once("download_only_kept", detail, unit["unit_key"])
        self._move(unit, ledger_module.KEPT, terminal_reason=ledger_module.DOWNLOAD_ONLY_KEPT,
                   terminal_detail=json.dumps({key: detail[key] for key in ("reasons", "plan_reason", "raw_directories",
                                                                            "downloaded_bytes")},
                                              ensure_ascii=False, sort_keys=True),
                   raw_disposition="kept", raw_detail=raw_detail, detail={"step": "download_only"})
        return True

    def _polarity_split(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """The unit's polarity split as the approval recorded it (polarity_split_planned, in the ledger: parent_unit_id,
        ion_mode, sibling_unit_key), else as the approved manifest records it, or None for a unit that is no child."""
        if self._polarity_split_units is None:
            self._polarity_split_units = {str(event["unit_key"]): _loads(event["detail_json"])
                                          for event in self.ledger.events("polarity_split_planned") if event["unit_key"]}
        found = self._polarity_split_units.get(unit["unit_key"])
        if found is None:
            planned = ((self._planned_units() or {}).get(unit["unit_key"]) or {}).get("polarity_split")
            found = dict(planned) if isinstance(planned, Mapping) else None
        return found

    def _store_unit_id(self, unit: Mapping[str, Any]) -> str:
        """The id a unit's claims in the download store carry: Interactive (0.5.70) keys a polarity-split child by its
        run key, <unit_id>-pos or <unit_id>-neg (its analysis_unit_id), so each child holds claims of its own and a
        sibling's release never takes them; any other unit by its Catalog unit id."""
        return str(unit["unit_key"]) if self._polarity_split(unit) else str(unit["catalog_unit_id"])

    def _polarity_siblings(self, unit: Mapping[str, Any], other: Mapping[str, Any]) -> bool:
        """Whether two units are the two polarity-split children of one parent (2026-11-19), or two partner units run
        at their own opposite polarities naming each other (2026-11-20)."""
        mine, theirs = self._polarity_split(unit), self._polarity_split(other)
        if not (mine and theirs and mine.get("ion_mode") != theirs.get("ion_mode")):
            return False
        partners = (mine.get("partner_unit_id") == str(other["catalog_unit_id"])
                    and theirs.get("partner_unit_id") == str(unit["catalog_unit_id"])
                    and str(unit["catalog_unit_id"]) != str(other["catalog_unit_id"]))
        return bool(partners or (mine.get("parent_unit_id") == theirs.get("parent_unit_id")
                                 and str(unit["catalog_unit_id"]) == str(other["catalog_unit_id"])))

    def _is_curated(self, unit: Mapping[str, Any]) -> bool:
        return self._approved_curated(unit) is not None or self._selection(unit) is not None

    # Where a unit stopped by its manifest has no raw data yet, and ends; past these it is held with its raw data.
    _BEFORE_DOWNLOAD = frozenset({"pending", "class_settled", "handoff_ready"})

    def _curated_guard(self, unit: dict[str, Any], *, every_unit: bool = False) -> bool:
        """Before a step that reads the unit's curated selection: True where the unit was moved because the approved
        manifest cannot give the selection the approval recorded. A read that may pass waits (waiting_retry, back to
        this step after poll_seconds, nothing counted). Otherwise a unit with no raw data yet ends stopped_policy_drift
        (manifest_digest_changed), and one past its download is held with its raw data (contract_held,
        manifest_digest_changed) until the approved bytes are back. `every_unit` stops a plain unit too (the handoff,
        where whether a unit is curated is first acted on)."""
        planned = self._planned_units()
        expected = self._approved_curated(unit)
        if planned is not None:
            if expected is None:
                return False
            chosen = (planned.get(unit["unit_key"]) or {}).get("curated_selection")
            found = chosen.get("triage_sha256") if isinstance(chosen, Mapping) else None
            if found == expected.get("triage_sha256"):
                return False
            problem = (f"the approval recorded triage {expected.get('triage_sha256')} for {unit['unit_key']}; the approved "
                       f"manifest names {found or 'no curated selection'}")
        elif expected is None and not every_unit:
            return False
        elif self._planned_transient:
            due = self.now() + timedelta(seconds=float(self.policy.poll_seconds))
            self._move(unit, "waiting_retry", resume_state=unit["state"], next_attempt_at=policy.iso(due),
                       detail={"manifest_unreadable": self._planned_problem})
            return True
        else:
            problem = self._planned_problem
        if unit["state"] in self._BEFORE_DOWNLOAD:
            return self._curated_stop(unit, "manifest_digest_changed", {"detail": problem}, step=unit["state"],
                                      is_curated=expected is not None)
        return self._contract_hold(unit, step=unit["state"], problem="manifest_digest_changed", resume_state=unit["state"],
                                   detail={"detail": problem, "triage_sha256": (expected or {}).get("triage_sha256")})

    def _selection(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """The unit's curated_selection as the approved manifest records it, or None for a unit planned without one."""
        chosen = ((self._planned_units() or {}).get(unit["unit_key"]) or {}).get("curated_selection")
        return dict(chosen) if isinstance(chosen, Mapping) else None

    def _triage_copy(self, unit: Mapping[str, Any]) -> Path:
        """handoffs\\<unit_key>\\<unit_id>.json: the layout Interactive looks for beside a triage it is given, with the
        record copy <unit_id>.record.json beside it (WS0 decision 2)."""
        return self.directory / "handoffs" / unit["unit_key"] / f"{unit['catalog_unit_id']}.json"

    def _relative(self, path: Any) -> str:
        """A path as a decision-ledger event holds it: relative to the workspace root (WS0 decision 8)."""
        return curated.portable_path(str(path), self.campaign["workspace_root"])

    def _check_triage(self, unit: Mapping[str, Any], selection: Mapping[str, Any], record: Mapping[str, Any]) -> dict[str, Any]:
        """Copy the unit's triage (and its decision record) beside its handoff copy and check each is what was approved,
        that the copy's Class is the approved one ratified under this campaign (curated.class_binding), and that the
        Catalog handoff taken now is the triaged one in the evidence the triage read (byte for byte, or in every value
        but what the Class decides, WS0 decision F): {"refused": bool, "hold": bool, "reason", ...}, with
        "resume_state" for a hold rechecked from another step. A handoff whose evidence changed is a hold for a person,
        never a pass on its rows (WS0 decision 7): Interactive binds the copy to the triaged bytes and would refuse it
        for good."""
        copy = self._triage_copy(unit)
        out: dict[str, Any] = {"triage_sha256": selection.get("triage_sha256"), "copy_path": self._relative(copy),
                               "selection_sha256": selection.get("selection_sha256")}
        source = Path(str(selection.get("triage_path") or ""))
        try:
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, copy)
        except OSError as error:
            return {**out, "refused": True, "hold": False, "reason": "triage_digest_changed",
                    "detail": f"the triage file cannot be copied: {type(error).__name__}"}
        found = curated.sha256_file(copy)
        if found != selection.get("triage_sha256"):
            return {**out, "refused": True, "hold": False, "reason": "triage_digest_changed", "found_sha256": found,
                    "detail": "the triage file is not the one the approved manifest names"}
        expected_record = selection.get("triage_record_sha256")
        if expected_record:
            record_copy = copy.with_name(f"{unit['catalog_unit_id']}.record.json")
            try:
                shutil.copyfile(curated.record_path(source), record_copy)
                found_record = curated.sha256_file(record_copy)
            except OSError as error:
                found_record = f"unreadable: {type(error).__name__}"
            if found_record != expected_record:
                return {**out, "refused": True, "hold": False, "reason": "triage_record_digest_changed",
                        "found_sha256": found_record,
                        "detail": "the triage's decision record is not the one the approved manifest names"}
            out["record_copy_path"] = self._relative(record_copy)
        # WS0 decision F: the Class binds through its own ratification, not through the triage. The copy's Class must be
        # the approved proposal, accepted and ratified under this campaign's approval (the record _state_pending's
        # boundary-3 save wrote); checked in every case, a byte-identical handoff included.
        # The bytes read are the ones copy_handoff hashed (copy_sha256), which the download start checks again
        # (_handoff_copy_change): what is checked here is what Interactive is given.
        try:
            data = Path(str(record.get("copy_path") or "")).read_bytes()
        except OSError as error:
            data = None
            taken = {"class_proposal": None, "_unreadable": type(error).__name__}
        if data is not None and curated.sha256_bytes(data) != str(record.get("copy_sha256") or ""):
            return {**out, "refused": True, "hold": True, "reason": HANDOFF_COPY_CHANGED, "resume_state": "class_settled",
                    "copy_sha256": record.get("copy_sha256"), "found_sha256": curated.sha256_bytes(data),
                    "detail": "the handoff copy changed between its copy and its check"}
        if data is not None:
            try:
                taken = json.loads(data.decode("utf-8-sig"))
            except (UnicodeDecodeError, ValueError) as error:
                taken = {"class_proposal": None, "_unreadable": type(error).__name__}
        bound = curated.class_binding(taken if isinstance(taken, Mapping) else {"class_proposal": None},
                                      unit_id=unit["catalog_unit_id"], approved_proposal_id=unit["approved_class_digest"],
                                      ratification=self._class_ratification(unit))
        out["class_binding"] = {key: value for key, value in bound.items() if key != "detail"}
        if not bound["bound"]:
            if bound["reason"] == "class_digest_changed":
                return {**out, "refused": True, "hold": False, "reason": "class_digest_changed",
                        "approved": unit["approved_class_digest"], "now": bound.get("now"), "detail": bound["detail"]}
            # The approved grouping, not (or no longer) ratified under this approval: held for a person; the recheck
            # settles the Class again (pending, boundary 3, with its digest check) and takes the handoff again.
            return {**out, "refused": True, "hold": True, "reason": "class_not_ratified", "resume_state": "pending",
                    "detail": bound["detail"]}
        original = str(record.get("original_sha256") or "")
        triaged = str(selection.get("catalog_handoff_sha256") or "")
        if triaged and original == triaged:
            return {**out, "refused": False, "hold": False, "handoff_identity": "handoff_identical",
                    "original_handoff_sha256": original}
        # WS0 decision F: the triage binds the evidence it read. Interactive compares the copy with the triaged bytes in
        # every value but the sidecar paths and what the Class decides (curated.HANDOFF_CLASS_KEYS: the class_proposal,
        # the Class-derived blocking_reasons codes, and the readiness keys where no other blocking reason changed); the
        # runner decides the same here, from the triaged bytes the triage directory keeps, and keeps those bytes beside
        # the copy (handoff.triaged.json) for original_handoff_path. A triage made before the Class was saved, or
        # before it was ratified, or under another campaign's ratification, passes on its evidence.
        source = None
        difference: dict[str, Any] | None = None
        if triaged:
            # A polarity-split child's triaged bytes are its parent's, beside the parent's triage (curated.triage_home).
            home, home_sha256, home_record_sha256 = curated.triage_home(selection)
            for candidate in curated.triaged_handoff_candidates(
                    home, unit["catalog_unit_id"], home_record_sha256, str(home_sha256 or "")):
                try:
                    if candidate.is_file() and curated.sha256_file(candidate) == triaged:
                        source = candidate
                        break
                except OSError:
                    continue
        if source is not None and record.get("original_copy_path"):
            difference = curated.handoff_difference(source, Path(str(record["original_copy_path"])))
            if difference["same"]:
                kept = copy.parent / "handoff.triaged.json"
                try:
                    shutil.copyfile(source, kept)
                    kept_sha = curated.sha256_file(kept)
                except OSError as error:
                    kept_sha = f"unreadable: {type(error).__name__}"
                if kept_sha == triaged:
                    record["triaged_copy_path"] = str(kept.resolve())
                    return {**out, "refused": False, "hold": False,
                            "handoff_identity": "class_only" if difference["class"]["differs"] else "values_identical",
                            "original_handoff_sha256": triaged, "catalog_handoff_sha256_now": original,
                            "triaged_handoff_source": self._relative(source), "triaged_copy_path": self._relative(kept),
                            "class": difference["class"]}
        rows = None
        try:
            rows = curated.rows_sha256(curated.handoff_rows(Path(str(record.get("copy_path") or ""))))
        except (OSError, ValueError):
            pass
        found = {"differing_keys": difference["differing_keys"], "sidecar": difference["sidecar"],
                 "class": difference["class"]} if difference is not None else {"triaged_bytes_found": False}
        return {**out, "refused": True, "hold": True, "reason": "triage_handoff_changed",
                "original_handoff_sha256": original, "triaged_handoff_sha256": triaged or None,
                "rows_identical": bool(rows and rows == selection.get("catalog_rows_sha256")), **found,
                "detail": "the Catalog handoff taken now is not the one the triage was made from in a value Interactive "
                          "compares (anything but the sidecar paths and what the Class decides: the class_proposal, "
                          "the Class-derived blocking_reasons codes and the readiness keys), or the triaged bytes are "
                          "not kept beside the triage (inputs\\<unit_id>\\handoff.json, or the decision record's "
                          "catalog_handoff input) to compare it with; Interactive binds the run to the triaged "
                          "handoff, so a person re-triages the unit or restores the handoff."}

    def _class_ratification(self, unit: Mapping[str, Any]) -> dict[str, Any]:
        """The ratification this campaign's boundary-3 save passes for the unit's approved Class (_state_pending), and
        so what the Class in its handoff copy must carry (curated.class_binding)."""
        return {
            "approval_id": self.approval["approval_id"],
            "manifest_digest": self.campaign["manifest_digest"],
            "authorization_sha256": self.campaign["authorization_sha256"],
            "campaign_id": self.campaign["campaign_id"],
            "proposal_id": unit["approved_class_digest"],
        }

    def _handoff_copy_record(self, unit: Mapping[str, Any]) -> dict[str, Any]:
        """What the unit's last handoff step recorded of its copy (ports.copy_handoff)."""
        for attempt in reversed(self.ledger.attempts(unit["unit_key"])):
            if attempt["step"] == "handoff" and attempt["outcome"] == "ok":
                return dict(_loads(attempt["detail_json"]).get("copy") or {})
        return {}

    def _handoff_copy_change(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """Whether the handoff copy the download passes (and the sidecars it names) still hash to what the handoff step
        recorded (ports.copy_handoff's copy_sha256 and each sidecar's), or what differs. The handoff step checked the
        Class in those bytes (curated.class_binding); a copy edited afterwards would reach Interactive with a Class
        nobody checked, so the download start holds the unit instead (handoff_copy_changed) and its recheck takes the
        handoff again. None where every file is as recorded."""
        recorded = self._handoff_copy_record(unit)
        path = Path(str(unit.get("handoff_path") or ""))
        expected = str(recorded.get("copy_sha256") or "")
        if not expected:
            return {"file": "handoff.json", "detail": "the handoff step recorded no sha256 of the handoff copy"}
        if str(recorded.get("copy_path") or "") and str(path) != str(recorded["copy_path"]):
            return {"file": "handoff.json", "detail": "the unit's handoff path is not the copy the handoff step recorded"}
        checks: list[tuple[str, Path, str]] = [("handoff.json", path, expected)]
        for key, name in (("file_manifest_path", "files.json"), ("sample_table_path", "samples.json"),
                          ("analysis_input_manifest_path", "inputs.json")):
            sidecar = (recorded.get("sidecars") or {}).get(key)
            if isinstance(sidecar, Mapping):
                checks.append((name, path.parent / name, str(sidecar.get("copy_sha256") or "")))
        for name, location, want in checks:
            try:
                found = curated.sha256_file(location)
            except OSError as error:
                found = f"unreadable: {type(error).__name__}"
            if found != want:
                return {"file": name, "copy_sha256": want, "found_sha256": found,
                        "detail": f"the handoff copy's {name} is not the one the handoff step recorded and checked"}
        return None

    def _curated_arguments(self, unit: Mapping[str, Any], selection: Mapping[str, Any]) -> dict[str, Any] | str:
        """The download's curated selection arguments (Interactive 0.5.69), or why the unit cannot pass them (a copy
        changed since the handoff)."""
        copy = self._triage_copy(unit)
        try:
            found = curated.sha256_file(copy)
        except OSError as error:
            return f"the triage copy {copy.name} cannot be read: {type(error).__name__}"
        if found != selection.get("triage_sha256"):
            return f"the triage copy {copy.name} hashes to {found}, not the approved {selection.get('triage_sha256')}"
        triaged = str(selection.get("catalog_handoff_sha256") or "")
        arguments: dict[str, Any] = {"curated_selection_path": str(copy), "original_handoff_sha256": triaged}
        # The triaged bytes for Interactive to compare the copy with: the Catalog's handoff as taken, where it is the
        # triaged one byte for byte; else the triaged bytes the handoff step kept (handoff.triaged.json, WS0 decision F,
        # where only what the Class decides differs).
        kept_record = self._handoff_copy_record(unit)
        kept = [str(kept_record.get(key) or "") for key in ("triaged_copy_path", "original_copy_path")]
        kept = [path for path in kept if path]
        if kept:
            chosen = ""
            for path in kept:
                try:
                    if curated.sha256_file(Path(path)) == triaged:
                        chosen = path
                        break
                except OSError:
                    continue
            if not chosen:
                return "no handoff kept at the handoff step hashes to the triaged handoff any more"
            arguments["original_handoff_path"] = chosen
        if selection.get("triage_record_sha256"):
            # The original record, where the inputs\ it binds are (Interactive resolves them beside the record).
            arguments["decision_record_path"] = str(curated.record_path(Path(str(selection.get("triage_path") or ""))))
        if isinstance(selection.get("validator"), Mapping):
            arguments["curated_selection_validator"] = dict(selection["validator"])
        if selection.get("child_key"):
            arguments["curated_selection_child_key"] = str(selection["child_key"])
        name = self._workspace_name(unit)
        if name and name != unit["catalog_unit_id"]:
            arguments["workspace_unit_key"] = name
        return arguments

    def _curated_stop(self, unit: dict[str, Any], reason: str, detail: Mapping[str, Any], *, step: str,
                      is_curated: bool = True, **move: Any) -> bool:
        """End a unit with no raw data as stopped_policy_drift for `reason`, and, for a curated unit, record why in the
        decision ledger (terminal_refusal), so the released ledger never shows a triage approved and then nothing."""
        self._release_shared_claims(unit, "stopped_policy_drift")
        if "close_attempt" not in move:
            move["detail"] = {"step": step, **dict(detail)}
        self._move(unit, "stopped_policy_drift", terminal_reason=reason,
                   terminal_detail=json.dumps(dict(detail), ensure_ascii=False, sort_keys=True), **move)
        if is_curated:
            self._event("terminal_refusal", {"standing": curated.DETERMINISTIC_CHECK, "reason": "policy_drift",
                                             "reason_code": reason, "retryable": False, "source": "runner", "step": step},
                        unit["unit_key"])
        return True

    def _terminal_refusal(
        self, unit: dict[str, Any], refusal: Mapping[str, Any], detail: Mapping[str, Any], *, step: str = "download",
        attempt_id: int | None = None, job_id: str | None = None,
    ) -> bool:
        """Interactive refused the unit for good (policy.not_retryable): it ends failed, terminal reason
        attribution_refused, with no retry counted and its raw data discarded under boundary 5 as for every failure,
        unless the refusal holds them for a person (policy.RAW_HELD_REFUSALS)."""
        said = self.redact({**dict(detail), **dict(refusal), **({"job_id": job_id} if job_id else {})})
        record = ({"close_attempt": (attempt_id, "refused", False, said)} if attempt_id is not None
                  else {"new_attempt": {"step": step, "outcome": "refused", "counted": False, "detail": said}})
        terminal = {"reason": policy.ATTRIBUTION_REFUSED, "reason_code": refusal.get("reason_code"), "retryable": False,
                    "source": refusal.get("source"), "step": step}
        self._progress.pop(job_id or "", None)
        self._move(unit, "discarding", pending_terminal="failed",
                   terminal_detail=json.dumps(terminal, ensure_ascii=False, sort_keys=True),
                   detail={"step": step, policy.ATTRIBUTION_REFUSED: refusal.get("reason_code")}, **record)
        self._event("terminal_refusal", {"standing": curated.DETERMINISTIC_CHECK, **terminal,
                                         **({"rule": refusal["rule"]} if refusal.get("rule") else {})}, unit["unit_key"])
        return True

    def _manifest(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        return self.ports.interactive.read_manifest(unit.get("manifest_path") or "")

    def _unit_directory(self, unit: Mapping[str, Any]) -> Path:
        return self.directory / "units" / unit["unit_key"]

    def _authorization(self, unit: Mapping[str, Any]) -> str:
        return str(unit.get("authorization_copy") or self.campaign["authorization_path"])

    def _known_jobs(self, unit_key: str) -> set[str]:
        jobs = {row["job_id"] for row in self.ledger.attempts(unit_key) if row["job_id"]}
        jobs |= {row["job_id"] for row in self.ledger.console_runs(unit_key) if row["job_id"]}
        return jobs

    def _live(self, boundary: str) -> bool:
        return self.ledger.live_approval(boundary) is not None

    def _require(self, boundary: str) -> None:
        """Before a call that crosses a boundary, not only at the transition that records it: a revoked
        approval must stop the call itself, whatever the copy Interactive is given still says."""
        if not self._live(boundary):
            raise ledger_module.ApprovalMissing(f"No live approval covers boundary {boundary}.")

    def _move(self, unit: Mapping[str, Any], to_state: str, **kwargs: Any) -> dict[str, Any]:
        """A transition from the state this unit was read in, with everything it records redacted: its
        detail, the attempt it opens or closes (a job's error can quote a file) and the gate verdict (whose
        detail is the gate's own stderr tail)."""
        for key in ("detail", "terminal_detail", "raw_detail"):
            if kwargs.get(key) is not None:
                kwargs[key] = self.redact(kwargs[key])
        if kwargs.get("new_attempt") is not None:
            kwargs["new_attempt"] = self.redact(dict(kwargs["new_attempt"]))
        if kwargs.get("close_attempt") is not None:
            attempt_id, outcome, counted, detail = kwargs["close_attempt"]
            kwargs["close_attempt"] = (attempt_id, outcome, counted, self.redact(detail) if detail is not None else None)
        if kwargs.get("gate") is not None:
            point, verdict = kwargs["gate"]
            kwargs["gate"] = (point, self.redact(dict(verdict)))
        return self.ledger.transition(unit["unit_key"], to_state, self.stamp(), expect_from=unit["state"], **kwargs)

    # ---- the loop ----------------------------------------------------------------------------------

    def run(
        self, *, until_idle: bool = False, max_units: int | None = None, max_iterations: int | None = None
    ) -> dict[str, Any]:
        from .resource_guard import transient_resource_error
        reconciled=False
        terminal_before=None
        iterations = 0
        while not self.stop():
            iterations += 1
            try:
                if self._resource_retry_at is not None or self._paused()=='resource':
                    if not self._recover_resource_pause():
                        self._watch_resource_jobs()
                        if max_iterations is not None and iterations>=max_iterations:
                            break
                        self.ports.clock.sleep(min(float(self.policy.poll_seconds),30.0))
                        continue
                    reconciled=False
                if not reconciled:
                    self.reconcile()
                    self._uncommitted_console_jobs.clear()
                    reconciled=True
                if terminal_before is None:
                    terminal_before=len(self.ledger.units(ledger_module.TERMINAL_STATES))
                self._resource_watch={u['unit_key']:u for u in self.ledger.units(IN_FLIGHT)}
                progressed = self.iterate()
                if until_idle and self._resource_retry_at is None and self.idle():
                    break
                if max_units is not None and len(self.ledger.units(ledger_module.TERMINAL_STATES))-terminal_before>=max_units:
                    break
                if max_iterations is not None and iterations >= max_iterations:
                    break
                if not progressed:
                    self.ports.clock.sleep(self._sleep_seconds())
            except (MemoryError,sqlite3.OperationalError) as error:
                if not transient_resource_error(error):
                    raise
                self._enter_resource_pause(error)
                self._watch_resource_jobs()
                if max_iterations is not None and iterations>=max_iterations:
                    break
                self.ports.clock.sleep(min(float(self.policy.poll_seconds),30.0))
        try:
            return summary(self.ledger)
        except (MemoryError,sqlite3.OperationalError) as error:
            if not transient_resource_error(error):
                raise
            return {'campaign_id':self.campaign['campaign_id'],'paused':{'kind':'resource','reason':str(self.redact(str(error)))}}

    def _commit_capacity_ok(self):
        from .resource_guard import available_commit_bytes
        floor=float(self.policy.minimum_available_commit_gib)*1024**3
        if floor==0:
            return True
        try:
            available=(self.ports.available_commit or available_commit_bytes)()
        except OSError as error:
            raise MemoryError(f'Available commit probe could not be read: {error}') from error
        if available is None:
            return True  # GlobalMemoryStatusEx is Windows-only; no physical-RAM substitute is invented.
        if available<floor:
            raise MemoryError(f'Available commit {available} bytes is below policy floor {int(floor)} bytes')
        return True

    def _enter_resource_pause(self,error):
        from .resource_guard import BACKOFF_SECONDS,transient_resource_error
        self._resource_failures+=1
        delay=BACKOFF_SECONDS[min(self._resource_failures-1,len(BACKOFF_SECONDS)-1)]
        self._resource_reason=f'{type(error).__name__}: {self.redact(str(error))}'
        self._resource_retry_at=self.now()+timedelta(seconds=delay)
        self._resource_pause_recorded=False
        try:
            self._pause('resource',self._resource_reason)
            self._event('resource_wait',{'error':self._resource_reason,'retry_at':policy.iso(self._resource_retry_at),
                                        'minimum_available_commit_gib':self.policy.minimum_available_commit_gib})
            self._resource_pause_recorded=True
        except (MemoryError,sqlite3.OperationalError) as recording_error:
            if not transient_resource_error(recording_error):
                raise
            # A ledger unable to allocate cannot record its own failure yet. Keep it for the first safe write.

    def _watch_resource_jobs(self):
        from .resource_guard import transient_resource_error
        # The backend may have started a Console just before its ledger transition failed.
        for job_id in tuple(self._uncommitted_console_jobs):
            self._observe_resource_job(job_id)
        try:
            units=self.ledger.units(IN_FLIGHT)
            self._resource_watch={u['unit_key']:u for u in units}
        except (MemoryError,sqlite3.OperationalError) as error:
            if not transient_resource_error(error):
                raise
            units=list(self._resource_watch.values())
            if not units:
                try:
                    slot=self.ledger.slot()
                    if slot:
                        units=[self.ledger.unit(slot['unit_key'])]
                except (MemoryError,sqlite3.OperationalError) as error:
                    if not transient_resource_error(error):
                        raise
                    units=[]
        for unit in units:
            try:
                self._guard(self.ledger.unit(unit['unit_key']))
            except (MemoryError,sqlite3.OperationalError) as error:
                if not transient_resource_error(error):
                    raise
                job_id=unit.get(JOB_COLUMN.get(unit['state'],''))
                if job_id:
                    # Read-only observation while the ledger cannot commit; repeat it normally after recovery.
                    self._observe_resource_job(job_id)

    def _observe_resource_job(self, job_id):
        from .resource_guard import transient_resource_error
        try:
            self.ports.interactive.job(job_id)
        except (MemoryError, sqlite3.OperationalError) as error:
            if not transient_resource_error(error):
                raise
        except (OSError, TimeoutError):
            pass  # Retry observation; do not declare the live Console lost.

    def _recover_resource_pause(self):
        if self._resource_retry_at is not None and self.now()<self._resource_retry_at:
            return False
        self.ledger.units()  # Probe the failing full read before lifting the pause.
        self._commit_capacity_ok()
        if not self._resource_pause_recorded and self._resource_reason:
            self._pause('resource',self._resource_reason)
            self._event('resource_wait',{'error':self._resource_reason,'recorded_after_recovery':True})
        self.ledger.resume(self.stamp(),kinds=['resource'],detail={'resource_recovered':True})
        self._resource_retry_at=None
        self._resource_failures=0
        self._resource_reason=''
        return True

    def idle(self) -> bool:
        """Every unit has ended, or waits on a disk that could never hold it, or on space that nothing left
        in the campaign gives back: only units deferred for disk and the pending units held back behind them
        remain, and none of them can be taken now. The disk pause says why; run --until-idle returns
        (releasing the Catalog lock), and the campaign goes on once someone frees space and runs it again.

        A held unit (HELD_STATES) is not idle, nor is a split parent one of whose parts is held: its recheck
        comes by itself every held_recheck_seconds, so the runner stays and sleeps until it is due, as it
        does for a retry. Were it idle, run --until-idle would return and the rechecks every few hours that
        the user's rule of 2026-10-02 promises would wait for the next start. A unit that stays held keeps
        the runner going until a recheck gives what it lacked or an operator skips it.

        A unit Interactive's disposition holds (disposition_held, 2026-10-07) waits for nothing the runner can
        bring, so it is idle until an operator's recheck-held makes it due, and so is a split parent whose parts
        that have not ended are all held so."""
        for unit in self.ledger.units():
            if unit["state"] in ledger_module.TERMINAL_STATES or unit["state"] in ("deferred_disk", "pending"):
                continue
            if _waits_for_an_operator(unit, self.ledger):
                continue
            return False
        return self._next_candidate() is None

    def _sleep_seconds(self) -> float:
        wait = float(self.policy.poll_seconds)
        now = self.now()
        for unit in self.ledger.units(("waiting_retry",) + HELD_STATES):
            due = policy.parse_iso(unit["next_attempt_at"])
            # A retry already due waits for room in the hand, which the next poll looks for anyway.
            if due is not None and due > now:
                wait = min(wait, max(1.0, (due - now).total_seconds()))
        return wait

    def iterate(self) -> bool:
        progressed = self._requests()
        pause = self._paused()
        if pause == "pin" and not self._pin_differences():
            self.ledger.resume(self.stamp(), kinds=["pin"], detail={"pins": "match the approved manifest again"})
            pause = None
        elif pause in ledger_module.FAULT_PAUSES:
            paused_at = policy.parse_iso(self.ledger.runner().get("paused_at"))
            if paused_at is None or (self.now() - paused_at).total_seconds() >= self.policy.fault_recheck_seconds:
                if self._backend_ok():
                    self.ledger.resume(self.stamp(), kinds=list(ledger_module.FAULT_PAUSES), detail={"recheck": "retrying the step"})
                    pause = None
        elif pause == "disk" and not self._waiting_for_disk():
            self.ledger.resume(self.stamp(), kinds=["disk"], detail={"disk": "no unit waits for space any more"})
        # Jobs in flight are always watched: their end is recorded even while the campaign is paused.
        for unit in self.ledger.units(IN_FLIGHT):
            progressed |= self._guard(unit)
        if self._paused() in BLOCKING_PAUSES:
            return progressed
        progressed |= self._held_recheck()
        progressed |= self._held_units_recheck()
        for unit in self.ledger.units(("split_parent",)):
            progressed |= self._guard(unit)
        for unit in self._in_hand():
            if self._paused() in BLOCKING_PAUSES:
                return progressed
            current = self.ledger.unit(unit["unit_key"])
            if current["state"] not in IN_FLIGHT and current["state"] not in ledger_module.TERMINAL_STATES:
                progressed |= self._guard(current)
        while len(self._in_hand()) < 1 + self.policy.prefetch and self._paused() not in BLOCKING_PAUSES:
            candidate = self._next_candidate()
            if candidate is None:
                break
            if self._pin_check_failed():
                break
            before = candidate["state"]
            progressed |= self._guard(candidate)
            if self.ledger.unit(candidate["unit_key"])["state"] == before:
                break
        return progressed

    def _in_hand(self) -> list[dict[str, Any]]:
        return [
            unit for unit in self.ledger.units()
            if unit["state"] not in ledger_module.TERMINAL_STATES and unit["state"] not in IDLE
            and unit["state"] != "split_parent"
        ]

    def _next_candidate(self) -> dict[str, Any] | None:
        """The next unit to take into the hand, in the approved order.

        A unit deferred for disk, while it does not fit, holds back the pending units behind it: a short
        disk pauses new work, as the user's rule says. It does not hold back a retry or a split part: those
        already have their raw data on the volume, and their end is what gives the space back. A unit no
        volume could hold holds nothing back.

        While a streak of network failures is long enough to trip the outage breaker, a unit whose next
        step is a download from one of the streak's groups comes last: a unit of another group is the probe
        that tells an outage, which fails it too, from those groups' own objects failing, which it does
        not. Among them the one tried longest ago goes first, so an outage that lasts uses every unit's
        interruptions in turn rather than one unit's.
        """
        now = self.now()
        held_back = False
        suspected = self._suspected_outage()
        last: dict[str, Any] | None = None
        for unit in self.ledger.units(IDLE):
            state = unit["state"]
            candidate = False
            if state == "pending":
                candidate = not held_back
            elif state == "queued":
                candidate = True
            elif state == "waiting_retry" or state in HELD_STATES:
                # A held unit is due for its recheck as a retry is for its next attempt; no disk holds either
                # back here, and one whose step is a download meets the disk guard there (handoff_ready).
                due = policy.parse_iso(unit["next_attempt_at"])
                candidate = due is None or due <= now
            elif state == DISPOSITION_HELD:
                # Held by Interactive's disposition: due only once an operator's recheck-held set when.
                due = policy.parse_iso(unit["next_attempt_at"])
                candidate = due is not None and due <= now
            elif state == "deferred_disk":
                verdict = self._disk_verdict(unit)
                if verdict.never_fits:
                    continue
                candidate = verdict.admit
                held_back = held_back or not verdict.admit
            if not candidate:
                continue
            if suspected and _downloads_next(unit) and (unit["repository"], _group(unit)) in suspected:
                if last is None or str(unit["next_attempt_at"] or "") < str(last["next_attempt_at"] or ""):
                    last = unit
                continue
            return unit
        return last

    def _waiting_for_disk(self) -> bool:
        """Whether a unit still waits for space: deferred for it, or about to be looked at (handoff_ready),
        whose admission lifts the disk pause with its own record."""
        if self.ledger.units(("handoff_ready",)):
            return True
        return any(not self._disk_verdict(unit).never_fits for unit in self.ledger.units(("deferred_disk",)))

    def _guard(self, unit: dict[str, Any]) -> bool:
        """One step of one unit. A failure of the unit is recorded and the loop goes on."""
        try:
            return bool(self._step(unit))
        except ledger_module.ApprovalMissing as error:
            current = self.ledger.unit(unit["unit_key"])
            for attempt in self.ledger.open_attempts(unit["unit_key"]):
                self.ledger.close_attempt(attempt["attempt_id"], "refused", self.stamp(), detail={"approval": str(error)})
            if current["state"] in ledger_module.TERMINAL_STATES:
                return False
            self._release_shared_claims(current, "stopped_no_approval")
            self.ledger.transition(
                unit["unit_key"], "stopped_no_approval", self.stamp(), expect_from=current["state"],
                terminal_reason="approval_missing", terminal_detail=str(error),
                end_console_run=self._open_console_end(current, "stopped"),
            )
            return True
        except (MemoryError, ledger_module.LedgerError, sqlite3.Error):
            raise
        except Exception as error:  # noqa: BLE001 - a defect in one step fails that unit, not the campaign
            current = self.ledger.unit(unit["unit_key"])
            if current["state"] in ledger_module.TERMINAL_STATES:
                return False
            detail = {"state": current["state"], "error_type": type(error).__name__, "detail": str(error)}
            if current["state"] in IN_FLIGHT:
                # The job may still be running: its Console keeps the slot until its end is seen. Only a
                # poll that keeps failing gives the job up, cancelled first.
                errors = self._poll_errors.get(unit["unit_key"], 0) + 1
                self._poll_errors[unit["unit_key"]] = errors
                if errors == 1:
                    self._event("poll_error", detail, unit["unit_key"])
                if errors < self.POLL_ERROR_LIMIT:
                    return False
                self._poll_errors.pop(unit["unit_key"], None)
                self._cancel(current, current[JOB_COLUMN[current["state"]]], "poll_error")
                self._production_ended(current, "failed")
                restart = {"downloading": "handoff_ready", "diagnosing": "metadata_prepared", "running": "prepared"}
                self._fail(current, step=f"{current['state']}_poll", result={"ok": False, "reason": "exception", **detail},
                           retry_state=restart[current["state"]], console_run=self._open_console_end(current, "failed"))
                return True
            if current["state"] in END_STATES:
                for attempt in self.ledger.open_attempts(unit["unit_key"]):
                    self.ledger.close_attempt(attempt["attempt_id"], "failed", self.stamp(), detail=self.redact(detail))
                self._step_retry(current, step=f"{current['state']}_step", detail=detail)
                return True
            if current["state"] not in ledger_module.RESUMABLE_STATES:
                # A split parent, or a unit waiting its turn: looked at again next time, nothing to undo.
                self._event("step_error", detail, unit["unit_key"])
                return False
            opened = self.ledger.open_attempts(unit["unit_key"])
            for attempt in opened[:-1]:
                self.ledger.close_attempt(attempt["attempt_id"], "failed", self.stamp())
            self._fail(
                current, step=opened[-1]["step"] if opened else f"{current['state']}_step",
                attempt_id=opened[-1]["attempt_id"] if opened else None,
                result={"ok": False, "reason": "exception", "error_type": type(error).__name__, "detail": str(error)},
                retry_state=current["state"], console_run=self._open_console_end(current, "failed"),
            )
            return True

    def _step(self, unit: dict[str, Any]) -> bool:
        handler = getattr(self, "_state_" + unit["state"], None)
        if handler is None:
            return False
        result = handler(unit)
        self._poll_errors.pop(unit["unit_key"], None)
        return result

    # ---- failure, interruption, retry ---------------------------------------------------------------

    def _fail(
        self,
        unit: dict[str, Any],
        *,
        step: str,
        result: Any,
        retry_state: str,
        attempt_id: int | None = None,
        outcome: str = "failed",
        console_run: tuple[int, str] | None = None,
        job_id: str | None = None,
        gate: tuple[str, dict[str, Any]] | None = None,
    ) -> None:
        kind = policy.classify_result(result) if isinstance(result, Mapping) else policy.FAILED
        detail = self.redact(dict(result) if isinstance(result, Mapping) else {"result": repr(result)})
        if job_id:
            detail["job_id"] = job_id
        if unit.get("outputs_produced") and kind in (policy.FAILED, policy.BUSY):
            # A unit whose outputs exist is never failed (END_STATES): its step is tried again.
            self._step_retry(unit, step=step, detail=detail, attempt_id=attempt_id)
            return

        def attempt(result_outcome: str, counted: bool) -> dict[str, Any]:
            if attempt_id is not None:
                return {"close_attempt": (attempt_id, result_outcome, counted, detail)}
            return {"new_attempt": {"step": step, "outcome": result_outcome, "counted": counted, "detail": detail}}

        if kind == policy.REFUSED:
            self._release_shared_claims(unit, "stopped_no_approval")
            self._move(
                unit, "stopped_no_approval", terminal_reason="campaign_authorization_refused",
                terminal_detail=json.dumps(detail, ensure_ascii=False, sort_keys=True), detail={"step": step},
                end_console_run=console_run, gate=gate, **attempt("refused", False),
            )
            return
        if kind == policy.BUSY:
            due = self.now() + timedelta(seconds=float(self.policy.busy_retry_seconds))
            self._move(
                unit, "waiting_retry", resume_state=retry_state, next_attempt_at=policy.iso(due),
                detail={"step": step, "busy": True}, end_console_run=console_run, gate=gate, **attempt("busy", False),
            )
            return
        if kind == policy.CONTRACT:
            # A reply of another shape or one that does not parse (2026-10-03), a tool or parameter Interactive
            # lacks, an extractor it refuses: no fault of the unit's, and "stop" is per unit, so the unit is held
            # and the others go on.
            self._contract_hold(unit, step=step, problem=contract_problem(detail), detail=detail, resume_state=retry_state,
                                attempt_id=attempt_id, console_run=console_run, gate=gate)
            return
        if kind == policy.FAULT:
            # A backend that does not answer, which every unit would meet alike: the fourth pause of the whole
            # campaign (2026-10-03). Nothing counts, the unit stays where it is, and the step is made again when
            # the pause lifts by itself at the fault recheck. A Console run passed here ends as the caller says it
            # did: not started for a start, completed for a diagnostic whose estimate went unanswered.
            if attempt_id is not None:
                self.ledger.close_attempt(attempt_id, "fault", self.stamp(), detail=detail)
            if console_run is not None:
                self.ledger.end_console_run(console_run[0], console_run[1], self.stamp())
            self._pause("backend", f"{step} for unit {unit['unit_key']}: {detail.get('reason')}: {detail.get('detail') or ''}".rstrip(": "))
            return
        decision = policy.after_failure(int(unit["failures"]), self.now(), self.policy)
        if decision.state == "waiting_retry":
            self._move(
                unit, "waiting_retry", resume_state=retry_state, next_attempt_at=decision.next_attempt_at,
                failures=decision.failures, detail={"step": step, "failures": decision.failures},
                end_console_run=console_run, gate=gate, **attempt(outcome, True),
            )
            return
        # The first attempt and both retries failed: the unit ends as failed, and its raw data go.
        self._move(
            unit, "discarding", pending_terminal="failed", failures=decision.failures,
            terminal_detail=json.dumps({"reason": f"{step}_failed", "detail": detail}, ensure_ascii=False, sort_keys=True),
            detail={"step": step, "failures": decision.failures, "retries_exhausted": True},
            end_console_run=console_run, gate=gate, **attempt(outcome, True),
        )

    def _step_retry(
        self, unit: dict[str, Any], *, step: str, detail: Mapping[str, Any], attempt_id: int | None = None
    ) -> None:
        """A step of a unit's end (END_STATES) that went wrong: looked at again after the retry delays, then
        every longest delay, never counted and never ending the unit otherwise than it was going to end.

        An error there is the campaign's (a full disk, a file Windows holds, a gate report that could not
        be written), not the unit's: counted, it used to end a skipped unit as failed and a unit whose
        outputs were produced and whose raw data were released as failed with its raw data "kept".
        """
        state = unit["state"]
        tried = self.ledger.count_attempts(unit["unit_key"], step, ("failed",))
        delays = self.policy.retry_delays_seconds or (self.policy.fault_recheck_seconds,)
        due = self.now() + timedelta(seconds=float(delays[min(tried, len(delays) - 1)]))
        record = self.redact(dict(detail))
        extra: dict[str, Any] = (
            {"close_attempt": (attempt_id, "failed", False, record)} if attempt_id is not None
            else {"new_attempt": {"step": step, "outcome": "failed", "counted": False, "detail": record}}
        )
        keep = (
            {"pending_terminal": unit.get("pending_terminal"), "terminal_detail": unit.get("terminal_detail")}
            if state == "discarding" else {}
        )
        self._move(
            unit, "waiting_retry", resume_state=state, next_attempt_at=policy.iso(due),
            detail={"step": step, "step_error": True, "tried": tried + 1}, **keep, **extra,
        )

    def _interrupted(
        self,
        unit: dict[str, Any],
        *,
        step: str,
        retry_state: str,
        detail: Mapping[str, Any],
        attempt_id: int | None = None,
        console_run: tuple[int, str] | None = None,
    ) -> None:
        """A stop the unit did not cause (a reboot, a backend restart). Retried without counting, up to
        max_interruptions; past that it counts as a failure, so a unit that always kills its backend ends."""
        if policy.interruption_counts(int(unit["interruptions"]), self.policy):
            self._fail(
                unit, step=step, result={"ok": False, "reason": "interrupted", **dict(detail)},
                retry_state=retry_state, attempt_id=attempt_id, outcome="interrupted", console_run=console_run,
            )
            return
        record = self.redact(dict(detail))
        extra: dict[str, Any] = (
            {"close_attempt": (attempt_id, "interrupted", False, record)} if attempt_id is not None
            else {"new_attempt": {"step": step, "outcome": "interrupted", "counted": False, "detail": record}}
        )
        self._move(
            unit, retry_state, interruptions=int(unit["interruptions"]) + 1, detail={"step": step, "interrupted": True},
            end_console_run=console_run, **extra,
        )

    def _open_console_end(self, unit: Mapping[str, Any], outcome: str) -> tuple[int, str] | None:
        for kind in ("diagnostic", "production"):
            run = self.ledger.open_console_run_of(unit["unit_key"], kind)
            if run is not None:
                return (run["console_run_id"], outcome)
        return None

    # ---- resume -------------------------------------------------------------------------------------

    def reconcile(self) -> None:
        """Close what a stopped runner left open, adopting a start that happened after all."""
        for unit in self.ledger.units():
            if unit["state"] in ledger_module.TERMINAL_STATES:
                for attempt in self.ledger.open_attempts(unit["unit_key"]):
                    self.ledger.close_attempt(attempt["attempt_id"], "interrupted", self.stamp())
                continue
            for attempt in self.ledger.open_attempts(unit["unit_key"]):
                self._reconcile_attempt(self.ledger.unit(unit["unit_key"]), attempt)
        slot = self.ledger.slot()
        if slot is not None:
            owner = self.ledger.unit(slot["unit_key"])
            live_start = any(
                attempt["step"] in ("diagnostic_start", "run_start")
                for attempt in self.ledger.open_attempts(owner["unit_key"])
            )
            owns = owner["state"] in ("diagnosing", "running") and slot.get("job_id")
            if not owns and not live_start:
                self.ledger.end_console_run(slot["console_run_id"], "abandoned", self.stamp())
                self._event("console_slot_released", {"console_run_id": slot["console_run_id"]}, owner["unit_key"])

    def _reconcile_attempt(self, unit: dict[str, Any], attempt: Mapping[str, Any]) -> None:
        since = policy.parse_iso(attempt["started_at"]) or self.now()
        step = attempt["step"]
        if step == "download_start" and unit["state"] == "handoff_ready":
            job = started_download_job(self._manifest(unit), since, self._known_jobs(unit["unit_key"]))
            if job:
                self._move(
                    unit, "downloading", boundary="1", download_job_id=job,
                    close_attempt=(attempt["attempt_id"], "ok", False, {"job_id": job, "adopted": True}),
                    detail={"adopted_after_restart": True},
                )
                return
        if step in ("diagnostic_start", "run_start"):
            kind, target, column, console_kind = (
                ("tuning", "diagnosing", "diagnostic_job_id", "diagnostic") if step == "diagnostic_start"
                else ("run", "running", "run_job_id", "production")
            )
            wanted = "metadata_prepared" if step == "diagnostic_start" else "prepared"
            run = self.ledger.open_console_run_of(unit["unit_key"], console_kind)
            if unit["state"] == wanted:
                job = started_console_job(self._manifest(unit), kind, since, self._known_jobs(unit["unit_key"]))
                if job:
                    self._move(
                        unit, target, boundary="4", **{column: job},
                        close_attempt=(attempt["attempt_id"], "ok", False, {"job_id": job, "adopted": True}),
                        console_job=(run["console_run_id"], job) if run else None,
                        detail={"adopted_after_restart": True},
                    )
                    return
            self.ledger.close_attempt(attempt["attempt_id"], "interrupted", self.stamp())
            if run is not None and not run.get("job_id"):
                self.ledger.end_console_run(run["console_run_id"], "not_started", self.stamp())
            return
        self.ledger.close_attempt(attempt["attempt_id"], "interrupted", self.stamp())

    # ---- operator requests ------------------------------------------------------------------------

    def _requests(self) -> bool:
        handled = False
        for request in self.ledger.pending_requests():
            unit = self.ledger.unit(request["unit_key"])
            state = unit["state"]
            detail = self._request(request, unit, state)
            if self._is_curated(unit):
                self._person_answer(request, unit, state, detail)
            self.ledger.handle_request(request["request_id"], detail, self.stamp())
            handled = True
        return handled

    def _question_code(self, request: Mapping[str, Any]) -> str:
        """The question a request answers (its request_question event, written with it by Ledger.add_request), or ""."""
        for event in self.ledger.events("request_question"):
            detail = _loads(event["detail_json"])
            if detail.get("request_id") == request["request_id"]:
                return str(detail.get("question_code") or "")
        return ""

    def _person_answer(self, request: Mapping[str, Any], unit: Mapping[str, Any], before: str, result: str) -> None:
        """A request on a curated unit, recorded (WS0 decision 8). Only one that carries a question code and a named
        person is a person_answer: in the decision ledger (with what it did) and in the accession's review log with the
        fields section 2.4 names (by, question_code, answer verbatim, channel). Any other request is the operator's
        (operator_request), kept in the campaign's events and never presented as a person's answer."""
        after = self.ledger.unit(unit["unit_key"])["state"]
        code = self._question_code(request)
        by = str(request["requested_by"] or "").strip()
        acted = {"action": request["action"], "request_id": request["request_id"], "requested_at": request["at"],
                 "state_before": before, "state_after": after, "result": result}
        if not (code and by):
            self._event("operator_request", {"by": by, "reason": request["reason"], **acted}, unit["unit_key"])
            return
        answer = {"by": by, "question_code": code, "answer": request["reason"], "channel": curated.PERSON_ANSWER_CHANNEL}
        self._event("person_answer", {"standing": curated.PERSON_ANSWER, **answer, **acted}, unit["unit_key"])
        self._review_log(unit, self._selection(unit), "person_answer", **answer)

    def _request(self, request: Mapping[str, Any], unit: dict[str, Any], state: str) -> str:
        """Act on one operator request: what was done, for the request's record."""
        if request["action"] == "skip":
            if state in ledger_module.TERMINAL_STATES or state == "discarding":
                detail = f"not skipped: the unit is already {state}"
            elif state in END_STATES or (state == "waiting_retry" and unit["resume_state"] in END_STATES):
                # Already ending - failed, skipped or excluded, or with its outputs produced: what it ends as
                # is not relabelled.
                detail = f"not skipped: the unit is ending ({unit['pending_terminal'] or unit['resume_state'] or state})"
            elif state in IN_FLIGHT:
                self._cancel(unit, unit[JOB_COLUMN[state]], "skip")
                detail = "cancel requested; the unit is skipped when its job ends"
            elif state == "split_parent":
                detail = "not skipped: skip the split parts one by one"
            else:
                # An operator's skip of a unit Interactive's disposition holds is the explicit decision that
                # lifts the hold (the agreed contract of 2026-10-07): its discard, and its split parent's
                # release, pass release_disposition_hold, which nothing else here ever does. The unit need not
                # be disposition_held at that moment: a recheck whose preflight never answered moves it to
                # waiting_retry or contract_held while Interactive's hold stands (review r10-32 of PR #32).
                released = state == DISPOSITION_HELD or _held_by_disposition(unit)
                self._move(
                    unit, "discarding", pending_terminal="skipped",
                    terminal_detail=json.dumps({"reason": "operator_skip", "detail": request["reason"],
                                                **({RELEASE_HOLD: True} if released else {})}),
                    detail={"request_id": request["request_id"], **({RELEASE_HOLD: True} if released else {})},
                    end_console_run=self._open_console_end(unit, "skipped"),
                )
                detail = "skipped; the disposition hold is released (operator_skip)" if released else "skipped"
        elif request["action"] == "release_held":
            # Only the unit's raw data, under boundary 5, through Interactive's own deletion: the unit keeps
            # how it ended. A retry would run it again from its Class decision.
            if unit["raw_disposition"] != "held" or state not in ledger_module.TERMINAL_STATES:
                detail = f"nothing held: the unit is {state}, its raw data {unit['raw_disposition']}"
            elif self._pin_check_failed():
                detail = "not released: the pinned identities changed since the approval"
            else:
                raw, why = self._release_held(unit, by_operator=True)
                detail = f"released ({raw}): {why}" if raw in ("released", "discarded") else f"still held: {why}"
        elif request["action"] == "recheck_held":
            # The step a held unit was held at, made again now: for gate_held, the before-production gate; for
            # disposition_held, the preflight, which only this request (or a retry) brings.
            if state in HELD_STATES or state == DISPOSITION_HELD:
                detail = self._bring_recheck_forward(unit, "operator", request["request_id"])
            else:
                detail = f"nothing held for a recheck: the unit is {state}"
        else:
            if state == "waiting_retry":
                self._move(unit, "waiting_retry", resume_state=unit["resume_state"], next_attempt_at=self.stamp(),
                           pending_terminal=unit.get("pending_terminal"), terminal_detail=unit.get("terminal_detail"),
                           detail={"request_id": request["request_id"]})
                detail = "retry brought forward"
            elif state in HELD_STATES or state == DISPOSITION_HELD:
                detail = self._bring_recheck_forward(unit, "operator", request["request_id"])
            elif state == "deferred_disk":
                self._move(unit, unit["resume_state"] or "handoff_ready", detail={"request_id": request["request_id"]})
                detail = "disk deferral lifted"
            elif state in ("failed", "excluded", "skipped", "stopped_no_approval", "stopped_policy_drift") and unit["role"] == "run":
                self._move(
                    unit, "pending", failures=0, interruptions=0, outputs_produced=0,
                    detail={"request_id": request["request_id"], "retry_of": state},
                )
                detail = "the unit starts again from its Class decision"
            else:
                detail = f"not retried: nothing to retry in state {state}"
        return detail

    # ---- pins, backend, disk --------------------------------------------------------------------------

    def _pin_differences(self) -> list[str]:
        try:
            current = self.ports.pins.current()
        except (MemoryError, sqlite3.OperationalError):
            raise
        except Exception as error:  # noqa: BLE001 - an unreadable pin is a changed pin
            return [f"unreadable: {type(error).__name__}: {error}"]
        return policy.pin_differences(self.pins, current)

    def _pin_check_failed(self) -> bool:
        differences = self._pin_differences()
        if not differences:
            return False
        reason = "Pinned identities changed since the approval: " + ", ".join(differences)
        if self._paused() != "pin":
            self._event("pin_changed", {"differences": differences})
        self._pause("pin", reason)
        return True

    def _backend_ok(self) -> bool:
        if self.ports.backend is None:
            return True
        result = self.ports.backend.ensure()
        # The backend's process id, creation time and how it was started (ports.BackendSupervisor): through WMI,
        # outside the runner's job, or as the runner's child; for a backend found running, what is knowable of it.
        if not result.get("ok"):
            self._event("backend_unavailable", {key: result[key] for key in (
                "detail", "pid", "process_created_at", "method", "start_failures", "retry_at", "origin") if result.get(key) is not None})
        elif result.get("started"):
            self._event("backend_started", {key: result[key] for key in (
                "pid", "process_created_at", "launcher_pid", "method", "in_job", "seconds", "wmi_failure") if result.get(key) is not None})
        elif result.get("origin_new"):
            self._event("backend_reused", {"pid": result.get("pid"), "origin": result.get("origin")})
        return bool(result.get("ok"))

    def _observations(self) -> list[float]:
        values = []
        for unit in self.ledger.units(("done", INVALIDATED_AFTER_DONE)):
            if unit["peak_workspace_bytes"] and unit["downloaded_bytes"]:
                values.append(unit["peak_workspace_bytes"] / unit["downloaded_bytes"])
        return values

    def _disk_verdict(self, unit: Mapping[str, Any]) -> policy.DiskVerdict:
        held = self._held_bytes(unit)
        need = policy.disk_need(
            int(unit["known_bytes"] or 0), bool(unit["size_known"]), bool(unit["has_archive"]),
            self.policy.disk, self._observations(), held_bytes=held,
        )
        free, total = self.ports.disk.usage(self.campaign["workspace_root"])
        return policy.disk_verdict(need, free, total, self.policy.disk, held=held)

    def _held_bytes(self, unit: Mapping[str, Any]) -> int:
        """What the unit already has on the volume before its download: its own raw tree, the partial files a
        failed or cancelled lease keeps for the resume included. A split part's raw data are its parent's."""
        if unit.get("role") == "split_part" or not unit.get("workspace"):
            return 0
        raw = Path(str(unit["workspace"])) / "raw"
        return int(self.ports.disk.tree_bytes(str(raw))) if raw.is_dir() else 0

    # ---- the steps, one per state -----------------------------------------------------------------

    def _state_pending(self, unit: dict[str, Any]) -> bool:
        """Settle the unit's Class as the approved manifest pinned it (boundary 3)."""
        purpose = self.campaign["analysis_purpose"]
        attempt = self.ledger.open_attempt(unit["unit_key"], "class", self.stamp(), tool="msdial_catalog_save_class_proposal")
        decision = self.ports.catalog.class_decision(unit["catalog_unit_id"], purpose)
        block = self._class_from_selection(unit)
        now = str(decision.get("proposal_id") or "") if block is None else curated.class_from_selection_id(
            unit_id=unit["catalog_unit_id"], purpose=purpose, catalog_proposal_id=str(decision.get("proposal_id") or ""),
            selection_sha256=str(block.get("selection_sha256") or ""))
        if now != unit["approved_class_digest"]:
            # A grouping nobody approved: nothing is saved under the approval, and the download the unit's siblings
            # claimed for it is released (_curated_stop). A curated unit's stop is a terminal_refusal in the decision
            # ledger as every other drift stop is (WS0 low, 2026-11-17).
            drift = {"approved": unit["approved_class_digest"], "now": now or None,
                     **({"catalog_proposal_id": decision.get("proposal_id")} if block is not None else {})}
            return self._curated_stop(unit, "class_digest_changed", drift, step="class",
                                      is_curated=self._is_curated(unit), close_attempt=(attempt, "refused", False, drift))
        self._require("3")
        if block is not None:
            # The approved Class is the campaign's own (every file in the one Class All: the selection keeps no sample
            # the Catalog's Class names). The Catalog cannot save it and is not asked to: the handoff copy carries it,
            # ratified under this approval, from the next step.
            self._move(unit, "class_settled", boundary="3", class_kind=str(block["kind"]),
                       close_attempt=(attempt, "ok", False, {
                           "proposal_id": now, "kind": block["kind"], "reason": block["reason"], "saved_in_catalog": False,
                           "catalog_proposal_id": decision.get("proposal_id")}))
            return True
        ratification = self._class_ratification(unit)
        result = self.ports.catalog.save_class(
            unit_id=unit["catalog_unit_id"], purpose=purpose, kind=decision["kind"], ratification=ratification
        )
        if result.get("ok") is False:
            self._fail(unit, step="class", result=result, retry_state="pending", attempt_id=attempt)
            return True
        self._move(
            unit, "class_settled", boundary="3", class_proposal_id=result["proposal_id"], class_kind=decision["kind"],
            close_attempt=(attempt, "ok", False, {"proposal_id": result["proposal_id"], "kind": decision["kind"]}),
        )
        return True

    def _state_class_settled(self, unit: dict[str, Any]) -> bool:
        """Take the Catalog's handoff and keep the campaign's own copy of it; for a unit planned from a triage file,
        copy the triage beside it and check both against what was approved."""
        # The approved manifest must be readable for every unit here, curated or not: whether a unit runs a curated
        # selection is first acted on at this step.
        if self._curated_guard(unit, every_unit=True):
            return True
        attempt = self.ledger.open_attempt(unit["unit_key"], "handoff", self.stamp(), tool="msdial_catalog_reanalysis_handoff")
        block = self._class_from_selection(unit)
        result = self.ports.catalog.handoff(unit_id=unit["catalog_unit_id"],
                                            class_proposal_id="" if block is not None else unit["class_proposal_id"])
        if result.get("ok") is False:
            self._fail(unit, step="handoff", result=result, retry_state="class_settled", attempt_id=attempt)
            return True
        directory = self.directory / "handoffs" / unit["unit_key"]
        if block is None:
            record = self.ports.catalog.copy_handoff(result, directory)
        else:
            proposal = curated.selection_class_proposal(
                block, unit_id=unit["catalog_unit_id"], purpose=self.campaign["analysis_purpose"],
                sample_ids=[row.get("sample_id") for row in curated.handoff_rows(Path(str(result["handoff_path"])))
                            if str(row.get("sample_id") or "").strip()],
                ratification=self._class_ratification(unit), at=self.stamp())
            record = self.ports.catalog.copy_handoff(result, directory, proposal)
        selection = self._selection(unit)
        checked: dict[str, Any] | None = None
        if selection is not None:
            checked = self._check_triage(unit, selection, record)
            self._event("triage_checked", {"standing": curated.DETERMINISTIC_CHECK,
                                           "verdict": ("held" if checked["hold"] else "refused") if checked["refused"] else "pass",
                                           **{key: value for key, value in checked.items()
                                              if key not in ("refused", "hold", "resume_state")}},
                        unit["unit_key"])
            if checked["refused"] and checked["hold"]:
                # A handoff whose bytes changed since the triage: held for a person, with nothing downloaded; a
                # recheck takes the handoff again (WS0 decision 7).
                # A Class not ratified under this approval (WS0 decision F) is rechecked from its settling (pending).
                return self._contract_hold(unit, step="handoff", problem=checked["reason"],
                                           resume_state=str(checked.get("resume_state") or "class_settled"),
                                           attempt_id=attempt, detail={key: value for key, value in checked.items()
                                                                       if key not in ("refused", "hold", "resume_state")})
            if checked["refused"]:
                return self._curated_stop(unit, checked["reason"], {key: value for key, value in checked.items()
                                                                    if key not in ("refused", "hold")},
                                          step="handoff", close_attempt=(attempt, "refused", False,
                                                                         {"copy": record, "curated_selection": checked}))
        workspace = self._workspace(unit)
        copy = workspace / "provenance" / "campaign-authorization.json"
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.campaign["authorization_path"], copy)
        self._move(
            unit, "handoff_ready", handoff_path=record["copy_path"], workspace=str(workspace),
            manifest_path=str(workspace / "provenance" / "run-manifest.json"), authorization_copy=str(copy),
            close_attempt=(attempt, "ok", False, {"copy": record, "catalog_blocking_reasons": list(result.get("blocking_reasons") or []),
                                                  **({"curated_selection": checked} if checked is not None else {})}),
        )
        return True

    def _state_handoff_ready(self, unit: dict[str, Any]) -> bool:
        """The disk guard, then the download (boundary 1)."""
        if self._curated_guard(unit):
            return True
        verdict = self._disk_verdict(unit)
        values = {"volume": self.campaign["workspace_root"], "free": verdict.free, "reserve": verdict.reserve,
                  "need": verdict.need, "unit_key": unit["unit_key"]}
        if verdict.never_fits:
            # No per-unit size limit: the unit is not ended, it waits, and the campaign goes on.
            self.ledger.disk_event("never_fits", self.stamp(), **values)
            self._move(unit, "deferred_disk", resume_state="handoff_ready", detail={"disk": verdict.as_dict()})
            return True
        if not verdict.admit:
            # Out of the hand, so a retry that already holds raw data can run and give the space back.
            return self._defer_for_disk(
                unit, reason=f"Unit {unit['unit_key']} needs {max(0, verdict.need - verdict.held)} bytes above the reserve "
                             f"({verdict.need} in all, {verdict.held} already on the volume); {verdict.free} are free."
            )
        if self._paused() == "disk":
            self.ledger.resume(self.stamp(), kinds=["disk"], detail={"unit_key": unit["unit_key"]})
            self.ledger.disk_event("resume", self.stamp(), **values)
        self.ledger.disk_event("admit", self.stamp(), **values)
        _free, total = self.ports.disk.usage(self.campaign["workspace_root"])
        bound = policy.download_bound_gb(total, self.policy.disk)
        arguments = {
            "repository": unit["repository"], "accession": unit["accession"],
            "workspace_root": self.campaign["workspace_root"], "maximum_gb": bound,
            "raw_retention_policy": self.campaign["raw_retention_policy"], "handoff_path": unit["handoff_path"],
            "analysis_purpose": self.campaign["analysis_purpose"], "authorization_path": self._authorization(unit),
        }
        selection = self._selection(unit)
        if selection is not None:
            changed = self._handoff_copy_change(unit)
            if changed is not None:
                # The Class was checked in the bytes recorded at the handoff step: a copy changed since is never passed.
                # Held, nothing downloaded; the recheck takes the handoff again and checks it again.
                return self._contract_hold(unit, step="download_start", problem=HANDOFF_COPY_CHANGED,
                                           resume_state="class_settled", detail=changed)
            extra = self._curated_arguments(unit, selection)
            if isinstance(extra, str):
                return self._curated_stop(unit, "triage_digest_changed", {"detail": extra}, step="download_start")
            arguments.update(extra)
        self._require("1")
        self._claim_shared_downloads(unit)
        attempt = self.ledger.open_attempt(
            unit["unit_key"], "download_start", self.stamp(), tool="msdial_download_repository_raw",
            arguments=self.redact(arguments),
        )
        started_at = policy.parse_iso(self.ledger.attempts(unit["unit_key"])[-1]["started_at"]) or self.now()
        result = self.ports.interactive.download(**arguments)
        if result.get("ok") is not False and result.get("job_id"):
            self._move(
                unit, "downloading", boundary="1", download_job_id=result["job_id"],
                close_attempt=(attempt, "ok", False, {"job_id": result["job_id"]}),
            )
            return True
        job = started_download_job(self._manifest(unit), started_at, self._known_jobs(unit["unit_key"]))
        if job:
            self._move(
                unit, "downloading", boundary="1", download_job_id=job,
                close_attempt=(attempt, "ok", False, {"job_id": job, "adopted": True, "reply": self.redact(result)}),
            )
            return True
        if result.get("reason") == "blocked":
            blockers = list(result.get("blocking_reasons") or [])
            if "size_limit:exceeded" in blockers:
                # Interactive's own figure (a shared bundle's declared bytes, say) is above what the volume
                # could hold above its reserve: the unit needs more than the plan knew. It waits for a disk
                # that holds it, and Interactive is not asked again meanwhile.
                required = int(result.get("required_download_bytes") or 0)
                return self._defer_for_disk(
                    unit, known_bytes=max(int(unit["known_bytes"] or 0), required, int(bound * 1000**3) + 1),
                    reason=f"Unit {unit['unit_key']}: Interactive needs {required} bytes, above the {bound:.1f} GB the volume holds.",
                    close_attempt=(attempt, "blocked", False, {"blocking_reasons": blockers, "required_download_bytes": required}),
                )
            # Interactive refused the unit before any byte: its decision, recorded and not retried.
            self._move(
                unit, "discarding", pending_terminal="excluded",
                terminal_detail=json.dumps({"reason": "download_blocked", "blocking_reasons": blockers}),
                close_attempt=(attempt, "blocked", False, {"blocking_reasons": blockers}),
            )
            return True
        refusal = policy.not_retryable(result)
        if refusal is not None:
            # A curated selection (or another unit's inputs) Interactive refused before any byte: never retried.
            return self._terminal_refusal(unit, refusal, result, attempt_id=attempt)
        return self._download_failed(unit, result=result, attempt_id=attempt)

    def _defer_for_disk(
        self, unit: dict[str, Any], *, reason: str, known_bytes: int | None = None, **record: Any
    ) -> bool:
        """Take a unit the disk cannot hold now out of the hand, to be admitted again once it fits.

        A unit that kept the hand while it waited could wait for ever: the retry of a unit whose raw data
        take the space could then never run and give it back. `record` is the attempt that ended here.
        """
        fields = {} if known_bytes is None else {"known_bytes": int(known_bytes)}
        verdict = self._disk_verdict({**unit, **fields})
        self._move(unit, "deferred_disk", resume_state="handoff_ready", detail={"disk": verdict.as_dict()}, **fields, **record)
        values = {"volume": self.campaign["workspace_root"], "free": verdict.free, "reserve": verdict.reserve,
                  "need": verdict.need, "unit_key": unit["unit_key"]}
        if verdict.never_fits:
            self.ledger.disk_event("never_fits", self.stamp(), **values)
        elif not verdict.admit:
            if self._paused() != "disk":
                self.ledger.disk_event("pause", self.stamp(), **values)
            self._pause("disk", reason)
        return True

    # ---- downloads several units share (2026-10-24) -----------------------------------------------------

    def _group_members(self, unit: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The other units of the unit's download group that download for themselves: a split part's raw data are
        its parent's, so it neither claims nor downloads."""
        group = _group(unit)
        return [item for item in self.ledger.units() if item["unit_key"] != unit["unit_key"]
                and item["role"] != "split_part" and _group(item) == group]

    def _claim_shared_downloads(self, unit: Mapping[str, Any]) -> None:
        """Before a unit of a download group several units share downloads, claim the group's objects in the
        accession's download store for every other unit of it that will still download (a run unit whose next call
        to a repository is its download, _downloads_next), as a batch approval's pre-claim does
        (InteractivePort.pre_claim). The URLs are the Catalog's (CatalogPort.download_objects), which are the ones
        each unit's lease fetches. A unit that has downloaded holds its lease's own claim, and one that has ended
        claims nothing. Made again before every download of the group, so a unit retried after it ended is claimed
        again; a live claim is kept as it is.

        A pending claim keeps an object through the release of the unit that fetched it: without one the first
        unit's cleanup let the store collect the object before the next sibling claimed it, and each sibling fetched
        it again (MPST000012's four units fetched its one 14.78 GB tar four times). A unit of a group of one claims
        nothing here. A claim that cannot be made never stops the download: it is an event, and the siblings then
        fetch for themselves, as they did before."""
        siblings = [item for item in self._group_members(unit) if item["role"] == "run" and _downloads_next(item)]
        if not siblings:
            return
        names = [str(item["catalog_unit_id"]) for item in siblings]
        listed = self.ports.catalog.download_objects(list(dict.fromkeys(names)))
        result: Mapping[str, Any] = listed
        if listed.get("ok") is not False:
            urls = listed.get("units") or {}
            units = [
                {"analysis_unit_id": self._store_unit_id(item), "repository": item["repository"],
                 "accession": item["accession"], "objects": [{"url": url} for url in urls.get(name) or []]}
                for name, item in zip(names, siblings) if urls.get(name)
            ]
            if not units:
                return
            result = self.ports.interactive.pre_claim(workspace_root=self.campaign["workspace_root"], units=units)
        if result.get("ok") is False:
            self._event_once(SHARED_DOWNLOAD_NOT_CLAIMED, {
                "siblings": names, "reason": result.get("reason"), "detail": result.get("detail")}, unit["unit_key"])
            return
        self._event_once(SHARED_DOWNLOAD_CLAIMED, {"claimed": list(result.get("claimed") or [])}, unit["unit_key"])

    def _release_shared_claims(self, unit: Mapping[str, Any], ending: str) -> None:
        """Release what a unit of a shared download group claimed in its accession's store and will never read, as
        it ends without validated outputs (`ending`: excluded, skipped, failed, stopped_no_approval or
        stopped_policy_drift): a sibling's pre-claim (_claim_shared_downloads), or its own lease's claim on an object
        it never linked (InteractivePort.release_claims), with the store's reason, failed_terminal for a failure and
        excluded for the rest. Under a campaign that deletes raw data with boundary 5 live, the approval goes with
        it, and the store then collects an object no other unit still claims; otherwise the claims are released and
        nothing is deleted. A claim its lease materialized stays for Interactive's cleanup or discard, which release
        it with the unit's raw tree. A unit of a group of one releases nothing here. Nor does one whose raw data are held
        for a person: its lease stopped before it linked the store's files, so the claim is what keeps them. What cannot
        be released is an event, and never changes how the unit ends."""
        if unit["role"] != "run" or policy.raw_held_for_person(unit) or not self._group_members(unit):
            return
        # A download-only unit's raw data are never deleted by the campaign: its claims go without the approval.
        deletes = (self.campaign["raw_retention_policy"] == "delete_after_validated_output" and self._live("5")
                   and self._download_only(unit) is None)
        reason = "failed_terminal" if ending == "failed" else "excluded"
        result = self.ports.interactive.release_claims(
            workspace_root=self.campaign["workspace_root"], repository=unit["repository"], accession=unit["accession"],
            unit_id=self._store_unit_id(unit), reason=reason,
            authorization_path=self._authorization(unit) if deletes else "",
        )
        if result.get("ok") is False:
            self._event_once(SHARED_DOWNLOAD_NOT_RELEASED, {
                "ending": ending, "reason": result.get("reason"), "detail": result.get("detail")}, unit["unit_key"])
        elif result.get("released") or result.get("collected"):
            self._event(SHARED_DOWNLOAD_RELEASED, {
                "ending": ending, "release_reason": reason, "approval_passed": deletes,
                **{key: result.get(key) for key in ("released", "collected", "kept", "refused")}}, unit["unit_key"])

    def _event_once(self, kind: str, detail: Mapping[str, Any], unit_key: str) -> bool:
        """An event, unless the unit already has one of this kind that says the same: a step made again after a crash
        or a retry writes it once. True where it was written now."""
        recorded = json.loads(json.dumps(self._event_detail(kind, detail)))
        if not any(row["unit_key"] == unit_key and _loads(row["detail_json"]) == recorded for row in self.ledger.events(kind)):
            self._event(kind, detail, unit_key)
            return True
        return False

    def _download_failed(
        self, unit: dict[str, Any], *, result: dict[str, Any], outcome: str = "failed",
        attempt_id: int | None = None, job_id: str | None = None,
    ) -> bool:
        """A download that failed: the unit's failure, unless it completes a repository outage.

        The unit that trips the breaker leaves the hand uncounted, using an interruption, until the fault
        recheck, which tries a unit of another download group first (_next_candidate). So a group whose own
        objects keep failing cannot hold the campaign: the probe's success ends the streak, and the group's
        next failures count. Past its interruptions a unit's failure counts here too, so even a unit that
        meets an outage at every recheck ends.
        """
        if policy.classify_result(result) == policy.FAILED and policy.network_failure(result, outcome):
            result = {**result, "network": True}
            groups = self._outage_streaks().get(unit["repository"], set()) | {_group(unit)}
            if (
                self.policy.outage_units and len(groups) >= self.policy.outage_units
                and not policy.interruption_counts(int(unit["interruptions"]), self.policy)
            ):
                detail = self.redact({**result, "outage_groups": sorted(groups), **({"job_id": job_id} if job_id else {})})
                due = self.now() + timedelta(seconds=float(self.policy.fault_recheck_seconds))
                self._move(
                    unit, "waiting_retry", resume_state="handoff_ready", next_attempt_at=policy.iso(due),
                    interruptions=int(unit["interruptions"]) + 1, detail={"outage": True},
                    **({"close_attempt": (attempt_id, "fault", False, detail)} if attempt_id is not None
                       else {"new_attempt": {"step": "download", "outcome": "fault", "counted": False, "detail": detail}}),
                )
                self._pause(
                    "outage",
                    f"Downloads from {unit['repository']} failed on the network for {len(groups)} different download "
                    f"groups in a row (last unit {unit['unit_key']}): a repository outage, not unit failures. At the "
                    "fault recheck a unit of another download group is tried first; this one waits, uncounted.",
                )
                return True
        self._fail(unit, step="download", result=result, retry_state="handoff_ready", attempt_id=attempt_id,
                   outcome=outcome, job_id=job_id)
        return True

    def _outage_streaks(self) -> dict[str, set[str]]:
        """For each repository, the download groups whose downloads failed on the network since its last
        download that finished. A failure of any other kind ends that repository's run: bytes arrived, so
        its server worked. Another repository's downloads say nothing about this one's server.

        A group that failed on the network before that download too, and has not downloaded since, is left
        out: its failure outlived the server's working, so it is the group's own, and it does not make the
        next run look like an outage (the probe's verdict, _next_candidate, stands)."""
        units = {unit["unit_key"]: unit for unit in self.ledger.units()}
        streaks: dict[str, set[str]] = {}
        persistent: dict[str, set[str]] = {}
        recovered: dict[str, set[str]] = {}
        ended: set[str] = set()
        for row in self.ledger.recent_attempts(("download", "download_start")):
            unit = units.get(row["unit_key"])
            if unit is None:
                continue
            repository, group, outcome = unit["repository"], _group(unit), row["outcome"]
            if outcome == "blocked" and row["step"] == "download" and _loads(row["detail_json"]).get("excluded"):
                # Interactive excluded the unit after its fetch and extraction (_download_excluded): the server
                # delivered every byte, as for a download that finished.
                outcome = "ok"
            if outcome == "ok":
                if row["step"] == "download":
                    ended.add(repository)
                    recovered.setdefault(repository, set()).add(group)
                continue
            if outcome not in ("failed", "stalled", "fault"):
                continue
            network = bool(_loads(row["detail_json"]).get("network"))
            if repository not in ended:
                if network:
                    streaks.setdefault(repository, set()).add(group)
                else:
                    ended.add(repository)
            elif network and group not in recovered.get(repository, set()):
                persistent.setdefault(repository, set()).add(group)
        return {repository: groups - persistent.get(repository, set()) for repository, groups in streaks.items()}

    def _suspected_outage(self) -> set[tuple[str, str]]:
        """(repository, download group) of every streak long enough to trip the breaker."""
        if not self.policy.outage_units:
            return set()
        return {
            (repository, group) for repository, groups in self._outage_streaks().items()
            if len(groups) >= self.policy.outage_units for group in groups
        }

    def _cancel(self, unit: Mapping[str, Any], job_id: str | None, reason: str) -> None:
        """Stop a job, with why recorded first: a resumed runner reads the reason from the record, and a
        cancel recorded and never sent (a crash between the two) is sent at the job's next poll
        (_resend_cancel). msdial_cancel_job answers a finished job without acting, so sending twice is safe."""
        if not job_id:
            return
        recorded = any(
            _loads(event["detail_json"]).get("job_id") == job_id and _loads(event["detail_json"]).get("reason") == reason
            for event in self.ledger.events("cancel_requested")
        )
        if not recorded:
            self._event("cancel_requested", {"job_id": job_id, "reason": reason}, unit["unit_key"])
        self._send_cancel(job_id, reason)

    def _send_cancel(self, job_id: str, reason: str) -> None:
        if job_id in self._cancels_sent:
            return
        result = self.ports.interactive.cancel(job_id, reason)
        if isinstance(result, Mapping) and result.get("ok") is not False:
            self._cancels_sent.add(job_id)

    def _resend_cancel(self, job_id: str | None) -> None:
        if job_id and job_id not in self._cancels_sent:
            reason = self._cancel_reason(job_id)
            if reason:
                self._send_cancel(job_id, reason)

    def _cancel_reason(self, job_id: str) -> str:
        reason = ""
        for event in self.ledger.events("cancel_requested"):
            detail = _loads(event["detail_json"])
            if detail.get("job_id") == job_id:
                reason = str(detail.get("reason") or "")
        return reason

    def _state_downloading(self, unit: dict[str, Any]) -> bool:
        job_id = unit["download_job_id"]
        job = self.ports.interactive.job(job_id)
        if job.get("ok") is False:
            kind = policy.classify_result(job)
            if kind == policy.FAULT:
                self._pause("backend", f"The campaign backend did not answer for download job {job_id}.")
                return False
            if kind == policy.CONTRACT:
                self._note_unreadable_poll(unit, job)
            return self._download_lost(unit, unreadable=job if kind == policy.CONTRACT else None)
        status = str(job.get("status") or "")
        if status == WAITING_FOR_SHARED:
            self._resend_cancel(job_id)
            self._progress.pop(job_id, None)
            return False
        if status in ("queued", "running"):
            self._resend_cancel(job_id)
            self._watch_download(unit, job)
            return False
        if status == "completed":
            manifest_path = str((job.get("result") or {}).get("manifest_path") or unit["manifest_path"])
            return self._downloaded(unit, manifest_path)
        reason = self._cancel_reason(job_id)
        detail = {"job_id": job_id, "status": status, "error": job.get("error"), "stop_reason": job.get("stop_reason")}
        # The lease's own record first; else the one the job itself carries. Interactive 0.5.40 (the contract of
        # 2026-10-15) passes the failed lease's download_failure, its disposition among it, on to the job verbatim
        # under that name, in the full record and in the summary alike; "failure" is read after it only as an older
        # spelling. The job's copy matters where the manifest has none: a write of it the lease could not make, a
        # manifest that cannot be read (review of 2026-10-15: reading "failure" alone missed every real job's).
        carried = job.get("download_failure") if isinstance(job.get("download_failure"), Mapping) else job.get("failure")
        failure = self._lease_failure(unit, job_id) or (dict(carried) if isinstance(carried, Mapping) else {})
        if failure:
            detail["failure"] = failure
        return self._download_ended(unit, status, reason, detail)

    def _lease_failure(self, unit: Mapping[str, Any], job_id: str) -> dict[str, Any]:
        """The download_failure this job's lease wrote into the unit manifest, or {}.

        The job's own record carries only str(error): what the failure was (error_type, retryable, the
        attempts, an archive's reason code) is written to the manifest alone, and the job's text alone
        reads a stalled or cut-short transfer, or a volume that ran short while an archive expanded, as the
        unit's own failure. A record of another job's lease is not this one's."""
        manifest = self._manifest(unit) or {}
        if manifest.get("status") != "download_failed" or (manifest.get("lease_owner") or {}).get("job_id") != job_id:
            return {}
        failure = manifest.get("download_failure")
        return dict(failure) if isinstance(failure, Mapping) else {}

    def _downloaded(self, unit: dict[str, Any], manifest_path: str) -> bool:
        manifest = self.ports.interactive.read_manifest(manifest_path) or {}
        raw = str(manifest.get("raw_directory") or "")
        size = self.ports.disk.tree_bytes(raw) if raw else 0
        self._progress.pop(unit["download_job_id"] or "", None)
        # A download that finished, which ends its repository's run of network failures (_outage_streaks). bytes is
        # what the unit's raw tree holds; what its lease moved over the network is the transfer (download_transfer),
        # which shows a shared object fetched again where the tree's bytes cannot.
        finished = {"step": "download", "outcome": "ok", "counted": False,
                    "detail": {"job_id": unit["download_job_id"], "bytes": size, **download_transfer(manifest)}}
        if self._cancel_reason(unit["download_job_id"] or "") == "skip":
            self._move(
                unit, "discarding", pending_terminal="skipped", manifest_path=manifest_path, downloaded_bytes=size,
                terminal_detail=json.dumps({"reason": "operator_skip"}), raw_disposition="present", new_attempt=finished,
            )
            return True
        self._move(unit, "downloaded", manifest_path=manifest_path, downloaded_bytes=size, raw_disposition="present",
                   new_attempt=finished)
        return True

    def _download_ended(self, unit: dict[str, Any], status: str, reason: str, detail: dict[str, Any]) -> bool:
        exclusion = policy.download_exclusion(detail)
        if exclusion is not None and reason != "skip":
            # Before the disk and the failure readings: an exclusion is made at the attribute stage, after the fetch
            # and the extraction, so a download made again would end the same way. An operator's skip still ends
            # the unit as skipped, as the skip request said it would.
            return self._download_excluded(unit, exclusion, detail)
        refusal = policy.not_retryable(detail) if reason != "skip" else None
        if refusal is not None:
            # The attribution coverage gate or a curated selection check refused the unit after the fetch: the same
            # handoff, triage and code give the same answer, so it ends with no retry counted (B5).
            return self._terminal_refusal(unit, refusal, detail, job_id=unit["download_job_id"])
        if reason == "disk":
            # Cancelled because the disk ran short: nothing the unit did. It resumes from its .part file. A size
            # known only as a lower bound is at least what arrived, kept even should the partial file go.
            held = self._held_bytes(unit)
            return self._defer_for_disk(
                unit, reason=f"Download of unit {unit['unit_key']} was stopped because free space ran below the floor.",
                known_bytes=max(int(unit["known_bytes"] or 0), held) if not unit["size_known"] else None,
                new_attempt={"step": "download", "outcome": "cancelled", "counted": False, "detail": {**detail, "held_bytes": held}},
            )
        if reason == "skip":
            self._move(
                unit, "discarding", pending_terminal="skipped", terminal_detail=json.dumps({"reason": "operator_skip"}),
                new_attempt={"step": "download", "outcome": "cancelled", "counted": False, "detail": detail},
            )
            return True
        if status == "interrupted":
            self._interrupted(unit, step="download", retry_state="handoff_ready", detail=detail)
            return True
        needed = policy.lease_size_limit(detail)
        if needed is not None:
            # The lease reached maximum_gb, the volume above its reserve: a disk that cannot hold the unit,
            # never its failure. Its partial files stay for a resume.
            return self._defer_for_disk(
                unit, known_bytes=max(int(unit["known_bytes"] or 0), needed),
                reason=f"Unit {unit['unit_key']}'s download reached the disk bound; it needs at least {needed} bytes.",
                new_attempt={"step": "download", "outcome": "blocked", "counted": False, "detail": detail},
            )
        expands = policy.extraction_disk_short(detail)
        if expands is not None:
            # Interactive's extraction guard stopped because the volume ran short as an archive expanded: a
            # short disk, never the unit's failure. The unit needs at least the archive's expansion, and more
            # than it holds plus what was free then, so it is not admitted again into the same shortage.
            held = self._held_bytes(unit)
            free, _total = self.ports.disk.usage(self.campaign["workspace_root"])
            floor = policy.known_bytes_for_need(held + free + 1, bool(unit["has_archive"]), self.policy.disk, self._observations())
            return self._defer_for_disk(
                unit, known_bytes=max(int(unit["known_bytes"] or 0), expands, floor),
                reason=f"Unit {unit['unit_key']}'s archive did not fit as it expanded ({expands or 'unstated'} bytes); "
                       f"{free} bytes were free.",
                new_attempt={"step": "download", "outcome": "blocked", "counted": False, "detail": detail},
            )
        outcome = "stalled" if reason == "stalled" else "failed"
        return self._download_failed(unit, result={"ok": False, "reason": outcome, **detail}, outcome=outcome,
                                     job_id=unit["download_job_id"])

    def _download_excluded(self, unit: dict[str, Any], exclusion: Mapping[str, Any], detail: Mapping[str, Any]) -> bool:
        """Interactive excluded the unit at its download's attribute stage (policy.download_exclusion, the contract
        of 2026-10-15): every declared analysis input it lacks is a declared archive whose files MS-DIAL opens none
        of. Interactive's decision, as a blocked download is, never the unit's failure: nothing is counted, it is
        not retried, and it ends excluded through the discard, which deletes its raw data under boundary 5 as for
        every exclusion. The ledger keeps the reason and the inputs as Interactive gave them (redacted, as every
        detail is). The attempt is "blocked", uncounted, as for a download Interactive blocks: an "excluded"
        outcome would need a new ledger schema, which a runner of the schema before it then refuses to open."""
        self._progress.pop(unit["download_job_id"] or "", None)
        terminal = {"reason": exclusion["reason"], "inputs": list(exclusion.get("inputs") or [])}
        self._move(
            unit, "discarding", pending_terminal="excluded",
            terminal_detail=json.dumps(terminal, ensure_ascii=False, sort_keys=True),
            detail={"step": "download", "excluded": exclusion["reason"]},
            new_attempt={"step": "download", "outcome": "blocked", "counted": False,
                         "detail": {**dict(detail), "excluded": exclusion["reason"]}},
        )
        return True

    def _download_lost(self, unit: dict[str, Any], unreadable: Mapping[str, Any] | None = None) -> bool:
        """The backend no longer knows the job, or (`unreadable`) its reply to the poll cannot be read: the unit
        manifest says what became of the lease. A lease still alive is waited for. Where the manifest says how
        the download ended, that is its end; where a lost job would be read as interrupted, a reply that could
        not be read holds the unit instead (_unreadable_hold), since it says nothing of the job."""
        manifest = self._manifest(unit)
        detail = {"job_id": unit["download_job_id"],
                  "job": "its poll's reply could not be read" if unreadable is not None else "not in the backend's registry"}
        if manifest is None:
            if unreadable is not None:
                return self._unreadable_hold(unit, unreadable)
            self._interrupted(unit, step="download", retry_state="handoff_ready", detail=detail)
            return True
        status = str(manifest.get("status") or "")
        if status == "downloading":
            if self.ports.interactive.lease_state(manifest) == "gone":
                if unreadable is not None:
                    return self._unreadable_hold(unit, unreadable)
                self._interrupted(unit, step="download", retry_state="handoff_ready", detail={**detail, "lease": "gone"})
                return True
            return False
        if status == "download_failed":
            owner = str((manifest.get("lease_owner") or {}).get("job_id") or "")
            if owner and owner != str(unit["download_job_id"] or ""):
                # Another job's lease wrote this record (review of 2026-10-15), as _lease_failure reads it: a unit
                # retried after its download failed or was excluded, its new job lost (or its poll unreadable)
                # before that job's lease wrote the manifest. The record says nothing of this job, so it is neither
                # this job's failure nor its exclusion; the lost job is an interruption, and an unreadable reply,
                # whose job may still run, holds the unit.
                if unreadable is not None:
                    return self._unreadable_hold(unit, unreadable)
                self._interrupted(unit, step="download", retry_state="handoff_ready",
                                  detail={**detail, "status": status, "lease": f"a record of job {owner}'s lease"})
                return True
            failure = manifest.get("download_failure") or {}
            reason = self._cancel_reason(unit["download_job_id"] or "")
            return self._download_ended(unit, "failed", reason, {**detail, "failure": failure})
        if status in UNFINISHED_LEASE:
            if unreadable is not None:
                return self._unreadable_hold(unit, unreadable)
            self._interrupted(unit, step="download", retry_state="handoff_ready", detail={**detail, "status": status})
            return True
        return self._downloaded(unit, str(unit["manifest_path"]))

    def _watch_download(self, unit: dict[str, Any], job: Mapping[str, Any]) -> None:
        """Stall detection, and the free-space floor for a unit whose size was not known."""
        job_id = unit["download_job_id"]
        now = self.now()
        received = int(job.get("received") or 0)
        previous = self._progress.get(job_id)
        if previous is None or previous[0] != received:
            self._progress[job_id] = (received, now)
        last = self._progress[job_id][1]
        manifest = self._manifest(unit)
        beat = policy.parse_iso((manifest or {}).get("download_progress_at"))
        if beat is not None and beat > last:
            last = beat
        fetched = policy.fetch_completed(manifest)
        if policy.download_stalled(last, now, self.policy.download_stall_seconds, fetched):
            self._cancel(unit, job_id, "stalled")
            return
        if not fetched:
            free, total = self.ports.disk.usage(self.campaign["workspace_root"])
            if free < self.policy.disk.download_floor_bytes:
                self.ledger.disk_event(
                    "cancel_download", self.stamp(), volume=self.campaign["workspace_root"], free=free, total=total,
                    reserve=self.policy.disk.download_floor_bytes, unit_key=unit["unit_key"],
                )
                self._cancel(unit, job_id, "disk")

    def _applied_block(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """The curated selection block Interactive recorded in the unit manifest: project.repository_metadata, where
        0.5.69 writes it (WS0 decision 4), else the top-level repository_metadata an earlier draft used."""
        manifest = self._manifest(unit) or {}
        project = manifest.get("project") if isinstance(manifest.get("project"), Mapping) else {}
        for metadata in (project.get("repository_metadata"), manifest.get("repository_metadata")):
            block = metadata.get("curated_selection") if isinstance(metadata, Mapping) else None
            if isinstance(block, Mapping):
                return dict(block)
        return None

    def _applied_selection(self, unit: Mapping[str, Any], selection: Mapping[str, Any]) -> dict[str, Any] | None:
        """The curated selection Interactive recorded in the unit manifest, where it is the approved one, else None."""
        applied = self._applied_block(unit)
        if applied is None:
            return None
        recorded = applied.get("triage_sha256") or applied.get("sha256")
        return applied if recorded == selection.get("triage_sha256") else None

    def _review_log(self, unit: Mapping[str, Any], selection: Mapping[str, Any] | None, kind: str, **fields: Any) -> None:
        """Append an entry to the review log of the unit's accession (<triage dir>\\<accession>\\review-log.jsonl, hash
        chained), beside its triage, with only the fields section 2.4 names for the kind (curated.REVIEW_LOG_KINDS). The
        ledger's event is the record; a log that cannot be written is an event, and changes nothing the unit does."""
        if not selection or not selection.get("triage_path"):
            self._event("review_log_not_appended", {"kind": kind, "detail": "the approved manifest names no triage file"},
                        unit["unit_key"])
            return
        try:
            # A polarity-split child's entries go to its parent's accession, under the parent's decision id.
            home, home_sha256, _record = curated.triage_home(selection)
            curated.append_review_log(home.parent, kind, home_sha256, self.stamp(), **self.redact(dict(fields)))
        except (OSError, curated.TriageError) as error:
            self._event("review_log_not_appended", {"kind": kind, "detail": f"{type(error).__name__}: {error}"}, unit["unit_key"])

    # The summary fields of a reconciliation's disagreements (doc section 6: header disagreements by field).
    _DISAGREEMENT_FIELDS = ("ion_mode", "acquisition_mode", "not_in_selection", "header_unread_for_inferred_row")

    def _reconciliation(self, unit: Mapping[str, Any], record: Mapping[str, Any], selection: Mapping[str, Any]) -> bool:
        """A header_reconciliation event: Interactive's comparison of each admitted input's header with the triage, from
        the disposition record or the unit manifest, read in Interactive 0.5.69's shape (WS0 decision 3): {verdict,
        inspected, agree, disagree, files: [{file, member_path, row_index, basis, outcome, ion_mode: {triage,
        triage_basis, header, result}, acquisition_mode: {...}, result, reasons}]}; "not_recorded" where it gave none.
        The event copies the items (doc section 6) and counts the disagreements by field; nothing goes to the review
        log, which holds no gate or header verdict (section 2.4). True where Interactive compared at least one file."""
        manifest = self._manifest(unit) or {}
        disposition = manifest.get("campaign_disposition") if isinstance(manifest.get("campaign_disposition"), Mapping) else {}
        block = (record.get("curated_selection_reconciliation")
                 or disposition.get("curated_selection_reconciliation")
                 or manifest.get("curated_selection_reconciliation"))
        block = block if isinstance(block, Mapping) else {}
        files = [dict(item) for item in block.get("files") or [] if isinstance(item, Mapping)]
        disagree = [item for item in files if str(item.get("result") or "") == "disagree"]
        by_field: dict[str, int] = {}
        for item in disagree:
            reasons = [str(code) for code in item.get("reasons") or [item.get("reason")] if code]
            for code in reasons:
                name = "ion_mode" if code == "polarity" else code
                by_field[name] = by_field.get(name, 0) + 1
        verdict = str(block.get("verdict") or "") if files else "not_recorded"
        self._event_once("header_reconciliation", {
            "standing": curated.DETERMINISTIC_CHECK,
            "schema": block.get("schema"), "verdict": verdict, "reason": block.get("reason") or "",
            "triage_sha256": block.get("triage_sha256") or selection.get("triage_sha256"),
            "analysis_unit_key": block.get("analysis_unit_key"),
            "inspected": block.get("inspected", len(files)), "agree": block.get("agree"),
            "disagree": block.get("disagree", len(disagree)),
            "disagreements_by_field": {name: by_field[name] for name in self._DISAGREEMENT_FIELDS if name in by_field},
            "kept_rows_not_inspected": list(block.get("kept_rows_not_inspected") or []),
            "files": files,
        }, unit["unit_key"])
        return bool(files) and verdict in ("agree", "disagree")

    def _state_downloaded(self, unit: dict[str, Any]) -> bool:
        """The raw-header preflight; then Interactive's campaign_disposition says what the unit does. A download-only
        unit ends kept here instead, before any preflight."""
        held = self._download_only(unit)
        if held is not None:
            return self._keep_download_only(unit, held)
        if self._curated_guard(unit):
            return True
        selection = self._selection(unit)
        if selection is not None:
            applied = self._applied_selection(unit, selection)
            if applied is None:
                return self._contract_hold(unit, step="preflight", problem="curated_selection_not_recorded", detail={
                    "detail": "the unit manifest records no curated selection with the approved triage sha256; Interactive did "
                              "not apply it, so the unit is not preflighted on whatever it downloaded",
                    "triage_sha256": selection.get("triage_sha256")})
            planned = selection.get("selection_sha256")
            recorded = applied.get("selection_sha256")
            equal = bool(planned) and planned == recorded
            self._event_once("curated_selection_applied", {
                "standing": curated.ACCEPTED_DECISION, "checked_by": "runner", "triage_sha256": selection.get("triage_sha256"),
                "child_key": selection.get("child_key"),
                "selection_canonical_form": applied.get("selection_canonical_form"),
                "plan_selection_sha256": planned, "interactive_selection_sha256": recorded, "selection_sha256_equal": equal,
                "recorded": {key: applied.get(key) for key in ("manifest_digest", "standing", "child_key", "analysis_unit_key",
                                                                "catalog_handoff_verification", "triage_record_sha256")
                             if key in applied},
                # WS0 decision F: what the Class decides, which Interactive left out of its comparison, both sides of it.
                **({"handoff_class": dict(applied["original_handoff"]["class"])}
                   if isinstance(applied.get("original_handoff"), Mapping)
                   and isinstance(applied["original_handoff"].get("class"), Mapping) else {}),
                "rows_kept": applied.get("rows_kept_count", len(applied.get("rows_kept") or [])
                                         if isinstance(applied.get("rows_kept"), list) else applied.get("rows_kept")),
                "rows_dropped": applied.get("rows_dropped_count", len(applied.get("rows_dropped") or [])
                                            if isinstance(applied.get("rows_dropped"), list) else applied.get("rows_dropped")),
            }, unit["unit_key"])
            if not equal:
                # Section 2.5: the selection Interactive applied must be the one the person approved (the same
                # msdial-selection-canonical.v1 value); a unit whose two differ is held, not run.
                return self._contract_hold(unit, step="preflight", problem="curated_selection_selection_mismatch", detail={
                    "detail": "the selection_sha256 Interactive recorded is not the one the approved manifest names",
                    "plan_selection_sha256": planned, "interactive_selection_sha256": recorded,
                    "triage_sha256": selection.get("triage_sha256")})
        extractor = str((self.pins.get("extractor") or {}).get("path") or "")
        attempt = self.ledger.open_attempt(unit["unit_key"], "preflight", self.stamp(), tool="msdial_repository_raw_metadata_preflight")
        # The pinned Console, the one that will run the unit: Interactive 0.5.34 decides a multi-energy AIF unit
        # for it (run as AIF with MsdialWorkbench #825, held without).
        console = str((self.pins.get("console") or {}).get("path") or "")
        result = self.ports.interactive.preflight(
            manifest_path=unit["manifest_path"], extractor_path=extractor, authorization_path=self._authorization(unit),
            console_path=console,
        )
        if result.get("ok") is False:
            # An extractor Interactive refuses as unverified or unpinned (0.5.17) is no failure of this unit:
            # _fail holds it (contract_held).
            self._fail(unit, step="preflight", result=result, retry_state="downloaded", attempt_id=attempt)
            return True
        if result.get("extractor_found") is False:
            if self._pin_check_failed():
                # The pinned binary is gone or changed: the pin pause, which lifts once it matches again.
                self.ledger.close_attempt(attempt, "fault", self.stamp(), detail={"extractor_found": False})
                return False
            return self._contract_hold(
                unit, step="preflight", problem="extractor_not_found", attempt_id=attempt,
                detail={"extractor_found": False, "detail": "Interactive did not find the pinned raw-metadata extractor."},
            )
        # A record the runner cannot read or act on holds the unit (contract_held), never the campaign: "stop"
        # is per unit (2026-10-02). Its recheck makes the preflight again, which for a large unit takes hours,
        # every held_recheck_seconds while the record stays as it is.
        held = dict(result.get("preflight_held") or {})
        try:
            disposition = policy.read_disposition(self._manifest(unit) or {})
            if disposition is not None and not disposition.applied:
                # Recorded as advice (the unit was no campaign unit as it was decided): classify_preflight
                # decides it again under the approval and applies it, without reading a header again.
                classified = self.ports.interactive.classify(
                    manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit),
                    console_path=console,
                )
                if classified.get("ok") is False:
                    self._fail(unit, step="classify", result=classified, retry_state="downloaded", attempt_id=attempt)
                    return True
                held = held or dict(classified.get("held") or {})
                disposition = policy.read_disposition(self._manifest(unit) or {})
        except policy.DispositionError as error:
            return self._contract_hold(unit, step="preflight", problem="disposition_malformed", attempt_id=attempt,
                                       detail={"detail": str(error)})
        if (disposition is None or not disposition.applied) and held:
            return self._preflight_held(unit, held, attempt)
        if disposition is None:
            return self._contract_hold(
                unit, step="preflight", problem="no_disposition", attempt_id=attempt,
                detail={"detail": "Interactive wrote no campaign_disposition after the preflight; this runner reads "
                                  "that decision and makes none of its own (classify_preflight, plan item 11)."},
            )
        if not disposition.applied:
            return self._contract_hold(
                unit, step="preflight", problem="disposition_not_applied", attempt_id=attempt,
                detail={"detail": "The campaign_disposition is not applied, even by classify_preflight under the "
                                  "approval; the runner acts only on an applied disposition."},
            )
        pinned = str((self.pins.get("extractor") or {}).get("binary_sha256") or "")
        if (pinned and disposition.extractor.get("sha256") != pinned) or disposition.extractor.get("pinned") is False:
            # The pinned binary is where it was (the pin check found no difference before the unit started),
            # so Interactive ran another one, or reused verdicts another one made, or no longer counts the
            # build among its PINNED_BUILDS.
            self._event("contract_broken", {"extractor_sha256": disposition.extractor.get("sha256"), "pinned_sha256": pinned},
                        unit["unit_key"])
            return self._contract_hold(
                unit, step="preflight", problem="disposition_from_another_extractor", attempt_id=attempt,
                detail={"extractor": disposition.extractor,
                        "detail": f"Classified by extractor {str(disposition.extractor.get('sha256'))[:12]}, "
                                  f"not the pinned {pinned[:12]}."},
            )
        record = disposition.as_dict()
        if selection is not None:
            recorded = self._reconciliation(unit, record, selection)
            if not recorded and not disposition.held and disposition.disposition in ("run", "split"):
                # The approved summary says the headers are reconciled against the triage after download and a
                # disagreement holds the unit: one Interactive did not reconcile is not run (second review, finding 3).
                return self._contract_hold(
                    unit, step="preflight", problem="curated_selection_reconciliation_not_recorded", attempt_id=attempt,
                    detail={"detail": "Interactive recorded no comparison of the admitted inputs' headers with the unit's "
                                      "triage (curated_selection_reconciliation), so a polarity or acquisition the triage "
                                      "got wrong would go unchecked; the unit is not run",
                            "triage_sha256": selection.get("triage_sha256"), "disposition": disposition.disposition})
        close = (attempt, "ok", False, {"disposition": disposition.disposition, "reasons": list(disposition.reasons),
                                        "warnings": list(disposition.warnings),
                                        **({"aif_multi_ce_run": dict(disposition.aif_multi_ce_run)}
                                           if disposition.aif_multi_ce_run is not None else {})})
        if disposition.held:
            return self._disposition_hold(unit, record, close)
        if _held_by_disposition(unit):
            # A recheck of a unit Interactive's disposition held, decided anew and no longer held: say what held
            # it and what now sends it on (for a multi-energy AIF unit, #825 in the pinned Console).
            probe = disposition.multi_energy_aif_console or {}
            self._event(DISPOSITION_HOLD_LIFTED, {
                "held_for": list(_loads(unit.get("disposition_json")).get("reasons") or []),
                "disposition": disposition.disposition,
                "aif_multi_ce_run": disposition.aif_multi_ce_run,
                "warnings": list(disposition.warnings),
                "console_multi_energy_aif": ({key: probe.get(key) for key in ("available", "probe", "assembly_sha256")}
                                             if probe else None),
            }, unit["unit_key"])
        if disposition.disposition == "run":
            # Inputs whose energy sets differ run as is, on record (2026-10-08): the transition says why it runs.
            differ = ({"energy_sets_differ": policy.AIF_CE_SETS_DIFFER_RECORDED}
                      if policy.energy_sets_differ(record) else None)
            self._move(unit, "preflighted", disposition_json=json.dumps(record, sort_keys=True), close_attempt=close,
                       **({"detail": differ} if differ else {}))
        elif disposition.disposition == "split":
            self._move(unit, "splitting", disposition_json=json.dumps(record, sort_keys=True), close_attempt=close)
        else:
            terminal = "skipped" if disposition.disposition == "skip" else "excluded"
            self._move(
                unit, "discarding", pending_terminal=terminal, disposition_json=json.dumps(record, sort_keys=True),
                terminal_detail=json.dumps({"reason": "preflight_" + disposition.disposition, "codes": list(disposition.reasons)}),
                close_attempt=close,
            )
        return True

    def _disposition_hold(self, unit: dict[str, Any], record: Mapping[str, Any], close: tuple) -> bool:
        """Interactive's disposition holds the unit (hold true; the AIF rule of 2026-10-07: a multi-collision-energy
        AIF unit waits for a patched Console). Not run, not skipped and not failed: its raw data are kept,
        nothing is counted, and it leaves the hand so the other units go on, with a warning in the ledger (the
        transition, a disposition_held event) and in the status export. No recheck is scheduled: only an
        operator's recheck-held makes the preflight again."""
        reasons = [str(item) for item in record.get("reasons") or []]
        self._move(
            unit, DISPOSITION_HELD, resume_state="downloaded", next_attempt_at=None,
            disposition_json=json.dumps(dict(record), sort_keys=True),
            detail={DISPOSITION_HELD: ", ".join(reasons) or "hold", "awaiting": policy.HOLD_FOR_CONSOLE
                    if policy.HOLD_FOR_CONSOLE in reasons else None,
                    **({"console_multi_energy_aif": record["multi_energy_aif_console"].get("probe")}
                       if isinstance(record.get("multi_energy_aif_console"), Mapping) else {})},
            close_attempt=close,
        )
        self._event(DISPOSITION_HELD, {"reasons": reasons, "warning": DISPOSITION_HELD_WARNING}, unit["unit_key"])
        return True

    def _state_disposition_held(self, unit: dict[str, Any]) -> bool:
        """Once an operator's recheck-held made it due, the unit goes back to downloaded, whose step makes the
        preflight again: Interactive's new disposition then sends it on, or holds it again."""
        due = policy.parse_iso(unit["next_attempt_at"])
        if due is None or due > self.now():
            return False
        self._move(unit, unit["resume_state"] or "downloaded", detail={"disposition_recheck": True})
        return True

    def _preflight_held(self, unit: dict[str, Any], held: Mapping[str, Any], attempt: int) -> bool:
        """Interactive read nothing and decided nothing: disposition_hold holds the unit (0.5.17), and it
        carries no applied disposition to act on. A run of its own that may still be going is waited for,
        uncounted; a unit split, finished or never preflighted cannot be run from here, which is the unit's
        failure - retried, and then its raw data go."""
        reason = str(held.get("reason") or "")
        result = {"ok": False, "reason": "unit_busy" if reason == "run_in_progress" else "preflight_held",
                  "held": dict(held)}
        self._fail(unit, step="preflight", result=result, retry_state="downloaded", attempt_id=attempt)
        return True

    def _state_splitting(self, unit: dict[str, Any]) -> bool:
        """Split a unit whose headers disagree, under the approval's "split"; the parts wait their turn."""
        self._require("split")
        refused = self._split_into_an_earlier_run(unit)
        if refused:
            self._fail(unit, step="split", result=refused, retry_state="splitting")
            return True
        attempt = self.ledger.open_attempt(unit["unit_key"], "split", self.stamp(), tool="msdial_split_repository_unit")
        result = self.ports.interactive.split(manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit))
        parts = list(result.get("parts") or [])
        if result.get("ok") is False or not parts or not (result.get("written") or result.get("already_split")):
            if result.get("ok") is not False:
                result = {"ok": False, "reason": "split_not_written", "blockers": result.get("blockers") or []}
            self._fail(unit, step="split", result=result, retry_state="splitting", attempt_id=attempt)
            return True
        new_units = []
        for part in parts:
            workspace = Path(str(part["workspace"]))
            copy = workspace / "provenance" / "campaign-authorization.json"
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.campaign["authorization_path"], copy)
            new_units.append({
                "unit_key": str(part["analysis_unit_id"]), "state": "queued", "resume_state": "downloaded",
                "catalog_unit_id": unit["catalog_unit_id"], "repository": unit["repository"],
                "accession": unit["accession"], "order_index": unit["order_index"], "role": "split_part",
                "parent_unit_key": unit["unit_key"], "download_group_id": unit["download_group_id"],
                "class_proposal_id": unit["class_proposal_id"], "class_kind": unit["class_kind"],
                # A part split by polarity (a unit whose record says Both, 2026-10-29) runs in its own polarity.
                "instrument": unit["instrument"],
                "ion_mode": str(part.get("polarity") or "") or unit["ion_mode"], "workspace": str(workspace),
                "manifest_path": str(part["manifest_path"]), "handoff_path": unit["handoff_path"],
                "authorization_copy": str(copy), "raw_disposition": "deferred_to_parent",
            })
        self._move(
            unit, "split_parent", boundary="split", role="split_parent", add_units=new_units,
            close_attempt=(attempt, "ok", False, {"parts": [item["unit_key"] for item in new_units]}),
        )
        return True

    def _split_into_an_earlier_run(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """Why a unit in a workspace of its own (a reopened one, <unit_key>@<campaign_id>) is not split, or None.

        Interactive puts each part beside the unit's workspace under the unit's name (<unit_key>-dda), so the parts of a
        reopened unit go where those of the run it replaces are, and that run's outputs are never changed. The preview
        says where they would go, before anything is written. A part another campaign made there holds the unit as a
        contract Interactive does not meet (policy.CONTRACT_REASONS): its raw data stay, for an Interactive that names
        parts after the workspace. Parts this campaign made are its own."""
        if self._workspace(unit).name == unit["unit_key"]:
            return None
        from .plan import campaign_of  # imported late, as plan.py imports from here

        preview = self.ports.interactive.split_preview(manifest_path=unit["manifest_path"])
        if preview.get("ok") is False:
            return dict(preview)
        if preview.get("already_split"):
            return None
        taken = []
        for part in preview.get("parts") or []:
            workspace = Path(str(part["workspace"]))
            made_by = campaign_of(workspace)
            if (made_by or (workspace / "provenance" / "run-manifest.json").is_file()) and made_by != self.campaign["campaign_id"]:
                taken.append(f"{workspace.name} (campaign {made_by or 'not on record'})")
        if not taken:
            return None
        return {"ok": False, "reason": "unsupported", "earlier_parts": taken, "detail": (
            f"Interactive would split this reopened unit into the workspaces of an earlier run: {', '.join(taken)}. "
            "Nothing is written; an Interactive that names a part's workspace after the unit's own is needed.")}

    def _state_split_parent(self, unit: dict[str, Any]) -> bool:
        """The single trigger for a split parent's raw data: once every part has ended."""
        parts = self._parts(unit)
        if not parts or any(item["state"] not in ledger_module.TERMINAL_STATES for item in parts):
            return False
        raw, detail, boundary = self._split_parent_raw(unit, parts)
        if raw == "held" and any(item["outputs_produced"] for item in parts):
            self._event("split_parent_release_held", {"detail": detail}, unit["unit_key"])
        reason = "parts_ended"
        self._write_record(unit, "split_done", reason, raw, detail)
        self._move(
            unit, "split_done", terminal_reason=reason, raw_disposition=raw, raw_detail=self.redact(detail),
            boundary=boundary, detail={"parts": [item["unit_key"] for item in parts]},
        )
        return True

    def _parts(self, unit: Mapping[str, Any]) -> list[dict[str, Any]]:
        return [item for item in self.ledger.units() if item["parent_unit_key"] == unit["unit_key"]]

    def _split_parent_raw(self, unit: Mapping[str, Any], parts: list[dict[str, Any]]) -> tuple[str, str, str | None]:
        """(raw disposition, detail, boundary crossed) for a split parent whose parts have all ended."""
        if self.campaign["raw_retention_policy"] != "delete_after_validated_output":
            return "kept", "the campaign keeps raw data", None
        if not self._live("5"):
            return "kept", "no live approval covers boundary 5", None
        # Interactive's release with release_disposition_hold lifts the hold of EVERY part its disposition holds
        # (cleanup_split_parent, _part_end), so it is passed only when every such part has its own operator's
        # skip (review r9-32 of PR #32). A held part without one - it ended failed or stopped while held - keeps
        # the parent's raw tree: nothing is asked of Interactive, and the parent waits for that part. Kept, not
        # held: only that part's release would change the answer, and no recheck can make it.
        waiting = _parts_still_held(parts)
        if waiting:
            self._event("split_parent_waits_for_held_part", {"parts": waiting}, unit["unit_key"])
            return ("kept", f"kept: waiting for part {', '.join(waiting)}, which Interactive's campaign disposition "
                    "holds and no operator's skip released", None)
        release = any(_held_by_disposition(item) for item in parts)
        if any(item["outputs_produced"] for item in parts):
            result = self.ports.interactive.release_split_parent(
                manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit),
                release_disposition_hold=release,
            )
            if result.get("ok") is not False and result.get("deleted"):
                return "released", "released after its parts' validated outputs", "5"
            raw = "kept" if policy.classify_result(result) == policy.REFUSED else "held"
            return raw, str(result.get("detail") or result.get("reason") or "not released"), None
        result = self.ports.interactive.discard(
            manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit),
            unit_id=unit["unit_key"], release_disposition_hold=release,
        )
        if result.get("ok") is not False and result.get("deleted"):
            return "discarded", "no part produced validated outputs", "5"
        raw = "kept" if policy.classify_result(result) == policy.REFUSED else "held"
        return raw, str(result.get("detail") or result.get("reason") or "not discarded"), None

    # States a unit of a download group is still on its way to its preflight in (where a waiting unit resumes).
    _BEFORE_PREFLIGHT = frozenset({"pending", "class_settled", "handoff_ready", "downloading", "downloaded"})

    # Interactive's cross-unit refusal codes and the rule each is (msdial_repository_cross_unit_check, 0.5.69).
    _CROSS_UNIT_RULES = {
        "cross_unit_polarity_contradiction": "P", "cross_unit_inputs_indistinguishable_chromatography": "C",
        "cross_unit_inputs_contained": "S", "cross_unit_duplicate_inputs": "D",
    }

    def _cross_unit_gate(self, unit: dict[str, Any]) -> bool | None:
        """For a unit with a curated selection in a download group of several such units: wait until every sibling still
        on its way is preflighted (the unit leaves the hand meanwhile, uncounted), then have Interactive's cross-unit
        check judge the group's manifests once (rules P, C, S and D) and end a refused unit with no retry. A group with a
        single surviving member is not sent to the tool, which compares two or more: the verdict is not_applicable,
        single_member (WS0 decision 6). The reply is read by its own keys (WS0 decision 3): units[i] is the i-th
        manifest sent, its verdict "passed" or "refused", its codes in reasons. None where the unit goes on."""
        if not self._is_curated(unit) or unit["role"] == "split_part":
            return None
        siblings = [item for item in self._group_members(unit) if self._is_curated(item)]
        group = _group(unit)
        verdict = None
        last = None
        passed: set[str] = set()
        for event in self.ledger.events("cross_unit_verdict"):
            detail = _loads(event["detail_json"])
            if detail.get("group") == group:
                last = detail
                passed |= set(detail.get("units") or []) - set(detail.get("refused") or {})
        if last is not None and unit["unit_key"] in (last.get("units") or []):
            verdict = last
        if verdict is None and not siblings:
            # The only curated unit of its download group (or of none): recorded as not applicable, once, so the
            # released ledger tells "nothing to compare with" from "never considered" (WS0 low, 2026-11-17).
            self._event("cross_unit_verdict", {
                "standing": curated.DETERMINISTIC_CHECK, "group": group, "units": [unit["unit_key"]],
                "verdict": "not_applicable", "reason": "single_member", "refused": {},
                "detail": "the only unit with a curated selection in its download group; nothing to compare with"},
                unit["unit_key"])
            return None
        if verdict is None:
            # The barrier (WS0 decision B, 2026-11-17): the group is judged only once every sibling has either a unit
            # manifest the check can read or has ended before its download. A sibling held before its download (at
            # its handoff, say) is waited for too, so it never reaches the check after a sibling has run; the units
            # wait uncounted until a person answers its hold (a recheck, a skip).
            waiting, held_before_download = [], []
            for item in siblings:
                if item["state"] in ledger_module.TERMINAL_STATES:
                    continue
                state = item["resume_state"] if item["state"] in ledger_module.WAITING_STATES else item["state"]
                held = item["state"] in ("contract_held", "gate_held", DISPOSITION_HELD)
                has_manifest = bool(item["manifest_path"]) and Path(str(item["manifest_path"])).is_file()
                if state in self._BEFORE_PREFLIGHT and not held:
                    waiting.append(item["unit_key"])
                elif held and not has_manifest:
                    waiting.append(item["unit_key"])
                    held_before_download.append(item["unit_key"])
            if waiting:
                due = self.now() + timedelta(seconds=float(self.policy.poll_seconds))
                self._move(unit, "waiting_retry", resume_state="preflighted", next_attempt_at=policy.iso(due),
                           detail={"waiting_for_group_preflight": sorted(waiting), "group": group,
                                   **({"held_before_download": sorted(held_before_download)} if held_before_download else {})})
                return True
            # The siblings that hold a unit manifest and did not end without outputs: the held ones among them, whose
            # files are the group's all the same. The units an earlier check of the group passed come first, then the
            # rest in plan order: under rule D (an identical input set is refused for every member after the first) a
            # unit that arrives late (a retry, or one held before its download) is the one refused, never a unit that
            # already ran (second review of PR #60, finding 2).
            others = [item for item in siblings if item["manifest_path"] and Path(str(item["manifest_path"])).is_file()
                      and (item["state"] not in ledger_module.TERMINAL_STATES or item["state"] in self._RAN_STATES)]
            # A polarity-split child's sibling reads the same files at the other polarity, as the decision of 2026-11-19
            # has it: the barrier above waited for it, so both hold their raw data before either runs, but the two are
            # never compared (rule D would refuse the second for its identical inputs).
            # Nor are two children compared with each other when a third unit of the group is checked.
            polarity, compared = [], [unit]
            for item in others:
                if any(self._polarity_siblings(member, item) for member in compared):
                    polarity.append(item["unit_key"])
                else:
                    compared.append(item)
            others = compared[1:]
            if not others:
                verdict = {"standing": curated.DETERMINISTIC_CHECK, "group": group, "units": [unit["unit_key"]],
                           "verdict": "not_applicable", "reason": "polarity_split_sibling" if polarity else "single_member",
                           "refused": {},
                           "detail": (f"compared with no unit: its only sibling with inputs is a polarity-split sibling "
                                      f"({', '.join(polarity)}) on the same files at the other polarity (2026-11-19)")
                           if polarity else "every sibling ended before its manifest held inputs; nothing to compare with"}
                self._event("cross_unit_verdict", verdict, unit["unit_key"])
                return None
            members = sorted([unit] + others, key=lambda item: (item["unit_key"] not in passed, item["order_index"], item["unit_key"]))
            paths = [str(item["manifest_path"]) for item in members]
            attempt = self.ledger.open_attempt(unit["unit_key"], "cross_unit_check", self.stamp(),
                                               tool="msdial_repository_cross_unit_check", arguments={"manifest_paths": paths})
            result = self.ports.interactive.cross_unit_check(manifest_paths=paths)
            if result.get("ok") is False:
                self._fail(unit, step="cross_unit_check", result=result, retry_state="preflighted", attempt_id=attempt)
                return True
            replies = [item for item in result.get("units") or [] if isinstance(item, Mapping)]
            if len(replies) != len(members) or result.get("verdict") not in ("passed", "refused") or any(
                    item.get("verdict") not in ("passed", "refused") for item in replies):
                # A reply this runner cannot read is never a pass: the unit is held until Interactive answers in the
                # agreed shape.
                return self._contract_hold(unit, step="cross_unit_check", problem="cross_unit_reply_unreadable",
                                           resume_state="preflighted", attempt_id=attempt,
                                           detail={"verdict": result.get("verdict"), "units": len(replies), "sent": len(paths)})
            key_of = {}
            for position, (item, member) in enumerate(zip(replies, members)):
                index = item.get("index")
                owner = members[index] if isinstance(index, int) and 0 <= index < len(members) else member
                key_of[position] = owner["unit_key"]
                if item.get("analysis_unit_id"):
                    key_of[str(item["analysis_unit_id"])] = owner["unit_key"]
            refused: dict[str, dict[str, Any]] = {}
            units_said = []
            for position, item in enumerate(replies):
                key = key_of[position]
                reasons = [str(code) for code in item.get("reasons") or [] if code] or (
                    [str(item["reason"])] if item.get("reason") else [])
                units_said.append({"unit_key": key, "verdict": item["verdict"], "reasons": reasons,
                                   "warnings": list(item.get("warnings") or []),
                                   "prior_refusal_stands": bool(item.get("prior_refusal_stands"))})
                if item["verdict"] != "refused":
                    continue
                code = reasons[0] if reasons else "cross_unit_refused"
                against = [key_of.get(str(other), str(other)) for other in item.get("refused_against") or []]
                refused[key] = {"reason_code": code, "reasons": reasons, "rule": self._CROSS_UNIT_RULES.get(code),
                                "with": against[0] if against else None, "refused_against": against,
                                **({"prior_refusal_stands": True} if item.get("prior_refusal_stands") else {})}
            # A unit an earlier check passed may already have run. The units new to this check, whose arrival changed
            # the verdict, are refused with it; and the passed unit is never left silently done (WS0 decision B): one
            # that is done is invalidated now (invalidated_after_done: terminal, its outputs kept and flagged invalid,
            # for a person), one still on its way when it would be done (_late_refusal).
            late = sorted(key for key in refused if key in passed)
            if late:
                partner = refused[late[0]]
                for item in members:
                    if item["unit_key"] not in passed and item["unit_key"] not in refused:
                        refused[item["unit_key"]] = {"reason_code": partner["reason_code"], "reasons": partner["reasons"],
                                                     "rule": partner["rule"], "with": late[0], "refused_against": [late[0]],
                                                     "partner_already_passed": True}
            verdict = {"standing": curated.DETERMINISTIC_CHECK, "group": group,
                       "manifest_paths": [self._relative(path) for path in paths],
                       "units": [item["unit_key"] for item in members], "verdict": "refused" if refused else "passed",
                       "refused": refused, "unit_verdicts": units_said,
                       **({"refused_after_pass": late} if late else {}),
                       "interactive": {"verdict": result.get("verdict"), "rule": result.get("rule"),
                                       "schema": result.get("schema"), "overlaps": list(result.get("overlaps") or []),
                                       "version": self.pins.get("interactive", {}).get("version")
                                       if isinstance(self.pins.get("interactive"), Mapping) else None}}
            self.ledger.close_attempt(attempt, "ok", self.stamp(), detail=self.redact({"verdict": verdict["verdict"], "refused": refused}))
            self._event("cross_unit_verdict", verdict, unit["unit_key"])
            for key in late:
                other = self.ledger.unit(key)
                if other["state"] == "done":
                    self._invalidate_after_done(other, refused[key])
        mine = (verdict.get("refused") or {}).get(unit["unit_key"])
        if mine:
            return self._terminal_refusal(unit, {**mine, "retryable": False, "source": "cross_unit_check"}, mine,
                                          step="cross_unit_check")
        return None

    # The ended states of a unit that ran: their inputs stay the group's, and a later check is made against them.
    _RAN_STATES = frozenset({"done", INVALIDATED_AFTER_DONE})

    def _late_refusal(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """The refusal of a check of the unit's download group made after an earlier check passed the unit (WS0
        decision B), or None. Only a curated unit is ever checked."""
        if not self._is_curated(unit) or unit.get("role") == "split_part":
            return None
        group = _group(unit)
        key = unit["unit_key"]
        passed = False
        for event in self.ledger.events("cross_unit_verdict"):
            detail = _loads(event["detail_json"])
            if detail.get("group") != group or key not in (detail.get("units") or []):
                continue
            refusal = (detail.get("refused") or {}).get(key)
            if refusal and passed:
                return dict(refusal)
            if not refusal:
                passed = True
        return None

    def _invalidate_after_done(self, unit: Mapping[str, Any], refusal: Mapping[str, Any], **move: Any) -> bool:
        """End a unit that ran, and that a later cross-unit check refused, as invalidated_after_done (WS0 decision B):
        terminal, its outputs and raw data left as they are (never deleted here), its campaign record and the Catalog's
        run record saying the outputs are not valid, a terminal_refusal in the decision ledger, and the question
        INVALIDATION_QUESTION for a person (withdraw the outputs, or re-triage and reopen the unit)."""
        terminal = {"reason": policy.ATTRIBUTION_REFUSED, "reason_code": refusal.get("reason_code"),
                    "rule": refusal.get("rule"), "retryable": False, "source": "cross_unit_check",
                    "step": "cross_unit_check", "invalidated_after_done": True, "outputs": "kept_flagged_invalid",
                    "question_code": INVALIDATION_QUESTION, "refused_against": list(refusal.get("refused_against") or [])}
        exit_code = move.get("gate_exit_final", unit.get("gate_exit_final"))
        self._record_run(unit, INVALIDATED_AFTER_DONE, exit_code)
        self._write_record(unit, INVALIDATED_AFTER_DONE, policy.ATTRIBUTION_REFUSED, unit["raw_disposition"],
                           unit["raw_detail"] or "", final_exit=exit_code, invalidation=terminal)
        self._move(unit, INVALIDATED_AFTER_DONE, terminal_reason=policy.ATTRIBUTION_REFUSED,
                   terminal_detail=json.dumps(terminal, ensure_ascii=False, sort_keys=True),
                   detail={"step": "cross_unit_check", INVALIDATED_AFTER_DONE: refusal.get("reason_code")}, **move)
        self._event("terminal_refusal", {"standing": curated.DETERMINISTIC_CHECK, **terminal}, unit["unit_key"])
        return True

    def _state_preflighted(self, unit: dict[str, Any]) -> bool:
        """The analysis CSV and the reviewed metadata, with the approved Class applied (boundary 3). A DDA unit
        deposited as both .wiff2 and .wiff is first switched to its .wiff (_wiff_first), once. A unit with a curated
        selection first passes the cross-unit check of its download group (_cross_unit_gate)."""
        if self._curated_guard(unit):
            return True
        gated = self._cross_unit_gate(unit)
        if gated is not None:
            return gated
        self._require("3")
        self._wiff_first(unit)
        attempt = self.ledger.open_attempt(unit["unit_key"], "prepare_metadata", self.stamp(), tool="msdial_prepare_repository_reanalysis")
        result = self.ports.interactive.prepare_metadata(manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit))
        if result.get("ok") is False or not result.get("prepared"):
            if result.get("ok") is not False:
                result = {"ok": False, "reason": "not_prepared", "detail": result.get("message")}
            self._fail(unit, step="prepare_metadata", result=result, retry_state="preflighted", attempt_id=attempt)
            return True
        seed = dict((result.get("preview") or {}).get("answer_seed") or {})
        directory = self._unit_directory(unit)
        directory.mkdir(parents=True, exist_ok=True)
        _write_json(directory / "answer-seed.json", seed)
        # What the CSV's analytical order was taken from, as Interactive recorded it with the CSV: read by
        # blank_interpolation, since a Blank's RT model may be interpolated only by a recorded injection order.
        order_source = policy.analytical_order_source((result.get("preview") or {}).get("analytical_order"))
        self._move(
            unit, "metadata_prepared", boundary="3", input_path=str(result["input_path"]),
            close_attempt=(attempt, "ok", False, {"input_path": result["input_path"],
                                                  "analytical_order_source": order_source}),
        )
        return True

    def answers(self, unit: Mapping[str, Any], minimum_peak_height: float | None = None) -> dict[str, Any]:
        """Interactive's answer seed, then the approved profile, then what the campaign pinned."""
        seed = _loads((self._unit_directory(unit) / "answer-seed.json").read_text(encoding="utf-8"))
        answers = _merge(seed, dict(self.profile.get("answers") or {}))
        ion_mode = str(seed.get("ion_mode") or unit.get("ion_mode") or "")
        answers = _merge(answers, dict((self.profile.get("by_ion_mode") or {}).get(ion_mode) or {}))
        # What Interactive seeded about the unit itself is not the profile's to change.
        answers["workflow_overrides"] = _merge(
            dict(answers.get("workflow_overrides") or {}), dict(seed.get("workflow_overrides") or {})
        )
        answers = resolve_library_references(answers, self.libraries)
        answers["console_path"] = str((self.pins.get("console") or {}).get("path") or "")
        answers["smoothing_method"] = "TimeBasedLinearWeightedMovingAverage"
        answers["target_peak_count_min"] = int(self.policy.peak_count_min)
        answers["target_peak_count_max"] = int(self.policy.peak_count_max)
        if self.pins_automatic_rt:
            answers["execute_automatic_rt_correction"] = not self.automatic_rt_fallback(unit["unit_key"])
            answers["automatic_rt_correction_maximum_anchors"] = int(self.policy.automatic_rt_correction_maximum_anchors)
            answers[policy.AUTOMATIC_RT_BLANK_ANSWER] = self.blank_interpolation(unit["unit_key"])
        if minimum_peak_height is not None:
            answers["minimum_peak_height"] = float(minimum_peak_height)
        return answers

    def analytical_order_source(self, unit_key: str) -> str | None:
        """What the unit's analysis CSV took its analytical order from, as its last prepared metadata recorded it
        (policy.analytical_order_source); None where nothing recorded it."""
        prepared = [item for item in self.ledger.attempts(unit_key)
                    if item["step"] == "prepare_metadata" and item["outcome"] == "ok"]
        return _loads(prepared[-1]["detail_json"]).get("analytical_order_source") if prepared else None

    def blank_interpolation(self, unit_key: str) -> bool:
        """Whether the unit's Blank files take an RT model interpolated by analytical order (Interactive's default),
        or keep their measured RTs: interpolated only by an order the raw headers record or the repository's
        sample table declares (policy.blank_interpolation_allowed). Interactive warns of the other case only in a
        plan the runner does not stop on, so the runner decides it here."""
        return policy.blank_interpolation_allowed(self.analytical_order_source(unit_key))

    def _automatic_rt_selection_failed(self, unit_key: str) -> bool:
        """Whether a production run of the unit failed because its Console could not select anchors."""
        return any(item["step"] == "run" and _loads(item["detail_json"]).get(AUTOMATIC_RT_FAILED) is True
                   for item in self.ledger.attempts(unit_key))

    def automatic_rt_fallback(self, unit_key: str) -> bool:
        """Whether the unit's production runs go on without the automatic RT correction the campaign pins: a run
        of it failed for want of anchors, and the policy falls back."""
        return bool(self.pins_automatic_rt and self.policy.automatic_rt_correction_fallback
                    and self._automatic_rt_selection_failed(unit_key))

    def _automatic_rt_failed(self, job: Mapping[str, Any]) -> bool:
        """Whether a production run that ended failed did so because its Console could not select anchors: the
        Console's line is in the job's error or log tail, or else in the job's whole kept log, read once."""
        def said(lines: Iterable[Any]) -> bool:
            return any(policy.AUTOMATIC_RT_FAILED_LINE in str(line) for line in lines)
        if said([job.get("error") or "", *(job.get("log_tail") or [])]):
            return True
        reader = getattr(self.ports.interactive, "job_log", None)
        job_id = str(job.get("id") or job.get("job_id") or "")
        if reader is None or not job_id:
            return False
        try:
            return said(reader(job_id) or [])
        except (MemoryError, sqlite3.OperationalError):
            raise
        except Exception:  # noqa: BLE001 - a log that cannot be read leaves the failure an ordinary one
            return False

    def _console_start(self, unit: dict[str, Any], kind: str) -> bool:
        """One Console start, recorded before the call (the Console run and its attempt) and adopted
        from the unit manifest when the reply is lost."""
        diagnostic = kind == "tuning"
        try:
            self._commit_capacity_ok()
        except (MemoryError,OSError) as error:
            self._enter_resource_pause(error)
            return False
        held = self._download_only(unit)
        if held is not None:
            # Never reached through the states; should a unit get here all the same, no Console starts for it.
            return self._keep_download_only(unit, held)
        slot = self.ledger.slot()
        if slot is not None and slot["unit_key"] != unit["unit_key"]:
            return False
        if self._pin_check_failed():
            return False
        self._require("4")
        console_kind, step, target, column = (
            ("diagnostic", "diagnostic_start", "diagnosing", "diagnostic_job_id") if diagnostic
            else ("production", "run_start", "running", "run_job_id")
        )
        timeout = self.policy.diagnostic_timeout_seconds if diagnostic else self.policy.console_timeout_seconds
        idle = self.policy.diagnostic_idle_timeout_seconds if diagnostic else self.policy.console_idle_timeout_seconds
        answers = self.answers(unit, None if diagnostic else unit["minimum_peak_height"])
        console_sha = str((self.pins.get("console") or {}).get("binary_sha256") or "0" * 64)
        run = self.ledger.open_console_run_of(unit["unit_key"], console_kind)
        run_id = run["console_run_id"] if run else self.ledger.open_console_run(
            unit["unit_key"], console_kind, console_sha, timeout, idle, self.stamp()
        )
        if self._orphan_console(unit) is not None:
            # A Console of this unit still runs that no job of the backend owns. The unit waits for it in the
            # hand, holding the Console slot, so no other Console starts beside it either.
            return False
        attempt = self.ledger.open_attempt(
            unit["unit_key"], step, self.stamp(), tool="msdial_start_peak_count_diagnostic" if diagnostic else "msdial_start_guided_analysis",
            arguments=self.redact({"input_path": unit["input_path"], "answers": answers}),
        )
        since = policy.parse_iso(self.ledger.attempts(unit["unit_key"])[-1]["started_at"]) or self.now()
        call = self.ports.interactive.start_diagnostic if diagnostic else self.ports.interactive.start_run
        result = call(
            input_path=unit["input_path"], answers=answers, authorization_path=self._authorization(unit),
            timeout_seconds=timeout, idle_timeout_seconds=idle,
        )
        job = str(result.get("job_id") or "") if result.get("ok") is not False and result.get("started", True) else ""
        if not job and result.get("reason") == "unit_busy":
            busy = str(result.get("live_job_id") or "")
            # Adopted only while the backend runs it. A job it reports ended or interrupted is an orphan's,
            # named from the manifest's run attempt: adopted, it read as interrupted again and again until
            # the unit failed and its raw data were discarded under that Console. The busy unit waits
            # instead, and its next start looks for the orphan first.
            if busy and self._job_live(busy):
                job = busy
        if not job:
            job = started_console_job(self._manifest(unit), kind, since, self._known_jobs(unit["unit_key"]))
        if job:
            self._uncommitted_console_jobs.add(job)
            self._move(
                unit, target, boundary="4", **{column: job}, console_job=(run_id, job),
                close_attempt=(attempt, "ok", False, {"job_id": job}),
            )
            self._uncommitted_console_jobs.discard(job)
            return True
        if result.get("ok") is not False:
            result = {"ok": False, "reason": "not_started", "detail": result.get("message") or result.get("error")}
        exclusion = policy.console_start_exclusion(result)
        if exclusion is not None:
            # Refused for the unit's own data (a .wiff without its .wiff.scan, MPST000063): a retry meets the same
            # files, so the unit ends excluded through the discard, as an exclusion at its download does, nothing
            # counted (policy.console_start_exclusion, 2026-10-29).
            self._move(
                unit, "discarding", pending_terminal="excluded",
                terminal_detail=json.dumps({"reason": exclusion["reason"], "step": step, "detail": exclusion["detail"]},
                                           ensure_ascii=False, sort_keys=True),
                detail={"step": step, "excluded": exclusion["reason"]},
                end_console_run=(run_id, "not_started"),
                close_attempt=(attempt, "blocked", False, {**self.redact(dict(result)), "excluded": exclusion["reason"]}),
            )
            return True
        self._fail(
            unit, step=step.replace("_start", ""), result=result,
            retry_state="metadata_prepared" if diagnostic else "prepared",
            attempt_id=attempt, console_run=(run_id, "not_started"),
        )
        return True

    def _state_metadata_prepared(self, unit: dict[str, Any]) -> bool:
        if self._stale_after_wiff_fallback(unit):
            return True
        return self._console_start(unit, "tuning")

    def _console_ended(
        self, unit: dict[str, Any], job: Mapping[str, Any], *, step: str, retry_state: str
    ) -> bool:
        """A Console job that ended other than completed: a timeout, a cancel, a crash, a failure.

        An interrupted job is the backend's restart, not its Console's end: the Console may run on, and
        nothing is retried, skipped or discarded until it has been waited for or stopped.
        """
        if job.get("status") == "interrupted" and self._orphan_console(unit) is not None:
            return False
        run = self._open_console_end(unit, "failed")
        exit_code = job.get("exit_code")
        detail = {"job_id": job.get("id") or job.get("job_id"), "status": job.get("status"), "exit_code": exit_code,
                  "error": job.get("error"), "stop_reason": job.get("stop_reason")}
        job_id = unit[JOB_COLUMN[unit["state"]]]
        if self._cancel_reason(job_id) == "skip":
            self._production_ended(unit, "cancelled")
            self._move(
                unit, "discarding", pending_terminal="skipped", terminal_detail=json.dumps({"reason": "operator_skip"}),
                end_console_run=(run[0], "cancelled") if run else None,
                new_attempt={"step": step, "outcome": "cancelled", "counted": False, "detail": detail},
            )
            return True
        if job.get("status") == "interrupted":
            self._production_ended(unit, "interrupted")
            self._interrupted(unit, step=step, retry_state=retry_state, detail=detail,
                              console_run=(run[0], "interrupted") if run else None)
            return True
        outcome = "timeout" if exit_code == -3 else "cancelled" if exit_code == -4 else "failed"
        if step == "run" and outcome == "failed" and self.pins_automatic_rt and self._automatic_rt_failed(job):
            # Read by automatic_rt_fallback: the unit's next attempts run without the correction, if the policy says.
            detail[AUTOMATIC_RT_FAILED] = True
        self._production_ended(unit, {"timeout": "timed_out"}.get(outcome, outcome))
        switched = self._wiff_fallback(unit, job_id=str(job_id or ""), step=step, outcome=outcome)
        if switched:
            # The attempt that failed on the .wiff2 counts as any failed attempt; the unit's next attempts run on the
            # .wiff, from its metadata preparation, since the analysis CSV, the threshold and the run bundle all read
            # the input list (the user's decision of 2026-10-31).
            detail[WIFF_FALLBACK] = policy.wiff_fallback_summary(switched)
            retry_state = policy.WIFF_FALLBACK_RESUME_STATE
        self._fail(unit, step=step, result={"ok": False, "reason": outcome, **detail}, retry_state=retry_state,
                   outcome=outcome, console_run=(run[0], outcome) if run else None, job_id=job_id)
        return True

    def _wiff_fallback(self, unit: dict[str, Any], *, job_id: str, step: str, outcome: str) -> dict[str, Any] | None:
        """After a Console job of the unit failed or timed out, Interactive's switch of its inputs from their .wiff2 to
        the .wiff beside them (policy.WIFF_FALLBACK_RULE, the user's decision of 2026-10-31): the record the switch
        wrote into the unit manifest, or None where the unit stays on its inputs and is retried as before.

        Asked only where it can matter: the job failed or timed out (a cancel or an interruption is no reader's), the
        unit analyses a .wiff2, and the unit has an attempt left after this one (policy.after_failure), so a switch
        is never recorded for a run that will not happen. Interactive decides the rest - DDA only, every .wiff2 with
        its .wiff and the .wiff's .wiff.scan beside it, each .wiff's own header read with the pinned extractor (sent as
        the preflight is sent it) giving one DDA sample in the unit's polarity, once per unit - and refuses otherwise;
        a refusal, and an Interactive without the tool (unsupported), leave the retry exactly as it was. Each ask is an
        attempt of its own (WIFF_FALLBACK_STEP, never counted), and a switch is said in a WIFF_FALLBACK event, once.

        A switch whose reply was lost, or that a crash left without the transition that follows it, is found in the
        unit manifest: an encoding_fallback whose failed jobs name this job is the switch this failure made, and is
        adopted as made, so the unit never resumes on a CSV and threshold of the .wiff2 after its inputs changed. An
        adoption that finds the switch already recorded says nothing again."""
        if outcome not in policy.WIFF_FALLBACK_OUTCOMES or not job_id:
            return None
        manifest = self._manifest(unit) or {}
        recorded = policy.wiff_fallback_record(manifest)
        if recorded and job_id in _failed_job_ids(recorded):
            if not self._wiff_fallback_attempted(unit["unit_key"]):
                summary = policy.wiff_fallback_summary(recorded)
                adopted = self.ledger.open_attempt(unit["unit_key"], WIFF_FALLBACK_STEP, self.stamp(),
                                                   tool="msdial_switch_repository_unit_to_wiff")
                self.ledger.close_attempt(adopted, "ok", self.stamp(), detail=self.redact({
                    "job_id": job_id, "step": step, "switched": True, "adopted": True, WIFF_FALLBACK: summary}))
                self._event(WIFF_FALLBACK, {**summary, "step": step, "adopted": True}, unit["unit_key"])
            return recorded
        if manifest.get(policy.WIFF_FALLBACK_FIELD) is not None or not policy.analyses_wiff2(manifest):
            return None
        if policy.after_failure(int(unit["failures"]), self.now(), self.policy).state != "waiting_retry":
            return None
        if not self._live("4"):
            return None
        switch = getattr(self.ports.interactive, "switch_to_wiff", None)
        attempt = self.ledger.open_attempt(unit["unit_key"], WIFF_FALLBACK_STEP, self.stamp(),
                                           tool="msdial_switch_repository_unit_to_wiff",
                                           arguments={"failed_job_ids": [job_id]})
        if switch is None:
            result: dict[str, Any] = {"ok": False, "reason": "unsupported",
                                      "detail": "Interactive has no msdial_switch_repository_unit_to_wiff (0.5.55)."}
        else:
            try:
                result = dict(switch(manifest_path=unit["manifest_path"], failed_job_ids=[job_id],
                                     authorization_path=self._authorization(unit),
                                     extractor_path=str((self.pins.get("extractor") or {}).get("path") or "")) or {})
            except (MemoryError, sqlite3.OperationalError):
                raise
            except Exception as error:  # noqa: BLE001 - a switch that raises is no switch; the retry goes on as before
                result = {"ok": False, "reason": "exception", "error_type": type(error).__name__, "detail": str(error)}
        record = policy.wiff_fallback_record({policy.WIFF_FALLBACK_FIELD: result.get(policy.WIFF_FALLBACK_FIELD)})
        if not (result.get("ok") is not False and result.get("switched") is True and record):
            # Read again: a switch that was made and whose reply was lost is on record in the manifest.
            again = policy.wiff_fallback_record(self._manifest(unit))
            if not (again and job_id in _failed_job_ids(again)):
                self.ledger.close_attempt(attempt, "blocked", self.stamp(), detail=self.redact({
                    "job_id": job_id, "step": step, "switched": False, "reason": result.get("reason"),
                    "detail": result.get("detail")}))
                return None
            record = again
        summary = policy.wiff_fallback_summary(record)
        self.ledger.close_attempt(attempt, "ok", self.stamp(), detail=self.redact({
            "job_id": job_id, "step": step, "switched": True, WIFF_FALLBACK: summary}))
        self._event(WIFF_FALLBACK, {**summary, "step": step}, unit["unit_key"])
        return record

    def _wiff_first(self, unit: dict[str, Any]) -> dict[str, Any] | None:
        """Before the unit's metadata is prepared, Interactive's switch of its inputs from their .wiff2 to the .wiff
        beside them under policy.WIFF_FIRST_RULE (the user's decision of 2026-11-04): the record the switch wrote, or
        None where the unit stays on its inputs.

        Asked once per unit (any WIFF_FIRST_STEP attempt), and only where the campaign policy has wiff_first_for_dda,
        the unit's input candidates name a .wiff2, its manifest records no switch under either rule, and boundary 4 is
        live. Interactive decides the rest, as for the fallback, and refuses otherwise; a refusal, an Interactive
        without the rule, and an error leave the unit on its .wiff2. A switch whose reply was lost is read from the
        unit manifest and adopted."""
        if not self.policy.wiff_first_for_dda or self._wiff_first_attempted(unit["unit_key"]):
            return None
        manifest = self._manifest(unit) or {}
        if manifest.get(policy.WIFF_FALLBACK_FIELD) is not None or not policy.analyses_wiff2(manifest):
            return None
        if not self._live("4"):
            return None
        switch = getattr(self.ports.interactive, "switch_to_wiff", None)
        attempt = self.ledger.open_attempt(unit["unit_key"], WIFF_FIRST_STEP, self.stamp(),
                                           tool="msdial_switch_repository_unit_to_wiff",
                                           arguments={"rule": policy.WIFF_FIRST_RULE})
        if switch is None:
            result: dict[str, Any] = {"ok": False, "reason": "unsupported",
                                      "detail": "Interactive has no msdial_switch_repository_unit_to_wiff (0.5.55)."}
        else:
            try:
                result = dict(switch(manifest_path=unit["manifest_path"], failed_job_ids=[],
                                     authorization_path=self._authorization(unit),
                                     extractor_path=str((self.pins.get("extractor") or {}).get("path") or ""),
                                     rule=policy.WIFF_FIRST_RULE) or {})
            except (MemoryError, sqlite3.OperationalError):
                raise
            except Exception as error:  # noqa: BLE001 - a switch that raises is no switch; the unit runs on its .wiff2
                result = {"ok": False, "reason": "exception", "error_type": type(error).__name__, "detail": str(error)}
        record = policy.wiff_fallback_record({policy.WIFF_FALLBACK_FIELD: result.get(policy.WIFF_FALLBACK_FIELD)})
        if not (result.get("ok") is not False and result.get("switched") is True
                and record.get("rule") == policy.WIFF_FIRST_RULE):
            # Read again: a switch that was made and whose reply was lost is on record in the manifest.
            again = policy.wiff_fallback_record(self._manifest(unit))
            if again.get("rule") != policy.WIFF_FIRST_RULE:
                self.ledger.close_attempt(attempt, "blocked", self.stamp(), detail=self.redact({
                    "rule": policy.WIFF_FIRST_RULE, "switched": False, "reason": result.get("reason"),
                    "detail": result.get("detail")}))
                return None
            record = again
        summary = policy.wiff_fallback_summary(record)
        self.ledger.close_attempt(attempt, "ok", self.stamp(), detail=self.redact({"switched": True, WIFF_FIRST: summary}))
        self._event(WIFF_FIRST, summary, unit["unit_key"])
        return record

    def _wiff_first_attempted(self, unit_key: str) -> bool:
        """Whether the ledger records the one ask for the unit's switch before its metadata (WIFF_FIRST_STEP)."""
        return any(item["step"] == WIFF_FIRST_STEP for item in self.ledger.attempts(unit_key))

    def _wiff_fallback_attempted(self, unit_key: str) -> bool:
        """Whether the ledger already records the unit's switch (a WIFF_FALLBACK_STEP attempt that switched)."""
        return any(item["step"] == WIFF_FALLBACK_STEP and item["outcome"] == "ok" for item in self.ledger.attempts(unit_key))

    def wiff_fallback_of(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """What the unit's switch from its .wiff2 to its .wiff was (policy.wiff_fallback_summary, with the boundary-4
        crossing it was made under), read from the unit manifest, the record Interactive wrote; where the manifest
        cannot be read, as the ledger's last WIFF_FALLBACK_STEP attempt that switched recorded it. None for a unit
        that never switched."""
        record = policy.wiff_fallback_record(self._manifest(unit))
        if record:
            return policy.wiff_fallback_summary(record, self._manifest(unit))
        for item in reversed(self.ledger.attempts(unit["unit_key"])):
            if item["step"] == WIFF_FALLBACK_STEP and item["outcome"] == "ok":
                return _loads(item["detail_json"]).get(WIFF_FALLBACK) or None
        return None

    def _stale_after_wiff_fallback(self, unit: dict[str, Any]) -> bool:
        """Send a unit back to its metadata preparation where its inputs were switched after its metadata was last
        prepared: the analysis CSV, the threshold and the run bundle it would start from name the .wiff2. Whichever
        path brought it to metadata_prepared or prepared - a retry, an interruption, a Console the backend lost, a
        crash between the switch and the transition after it - it never starts a Console on them."""
        record = policy.wiff_fallback_record(self._manifest(unit))
        switched = policy.parse_iso(record.get("switched_at")) if record else None
        if switched is None:
            return False
        prepared = [policy.parse_iso(item["ended_at"]) for item in self.ledger.attempts(unit["unit_key"])
                    if item["step"] == "prepare_metadata" and item["outcome"] == "ok"]
        prepared = [moment for moment in prepared if moment is not None]
        if prepared and max(prepared) >= switched:
            return False
        self._move(unit, policy.WIFF_FALLBACK_RESUME_STATE,
                   detail={WIFF_FALLBACK: "inputs switched after the metadata was prepared", "switched_at": record.get("switched_at")})
        return True

    def _console_lost(
        self, unit: dict[str, Any], *, step: str, retry_state: str, unreadable: Mapping[str, Any] | None = None
    ) -> bool:
        """The backend no longer knows the job, or (`unreadable`) its reply to the poll cannot be read: an orphaned
        Console is waited for or stopped first. A lost job is then read as interrupted; a reply that could not be
        read says nothing of the job, so it holds the unit instead (_unreadable_hold), and nothing is started
        again until a recheck reads how the job ended."""
        if self._orphan_console(unit) is not None:
            return False
        if unreadable is not None:
            return self._unreadable_hold(unit, unreadable, console_run=self._open_console_end(unit, "unknown"))
        job_id = unit[JOB_COLUMN[unit["state"]]]
        run = self._open_console_end(unit, "interrupted")
        self._production_ended(unit, "interrupted")
        self._interrupted(unit, step=step, retry_state=retry_state, detail={"job_id": job_id, "job": "lost"}, console_run=run)
        return True

    def _note_unreadable_poll(self, unit: Mapping[str, Any], reply: Mapping[str, Any]) -> None:
        """Say once, per job, that its poll's reply could not be read: until the unit is held for it, it waits for
        the job's Console or lease, and the ledger shows why."""
        job_id = str(unit[JOB_COLUMN[unit["state"]]] or "")
        if job_id in self._unreadable_polls:
            return
        self._unreadable_polls.add(job_id)
        self._event("poll_unreadable", {"job_id": job_id, "state": unit["state"], "contract": contract_problem(reply),
                                        "reason": reply.get("reason"), "error_type": reply.get("error_type"),
                                        "detail": reply.get("detail")}, unit["unit_key"])

    def _unreadable_hold(
        self, unit: dict[str, Any], reply: Mapping[str, Any], console_run: tuple[int, str] | None = None
    ) -> bool:
        """Hold a unit whose job poll had a reply the runner cannot read, once neither its Console nor its lease
        runs any more (the user's default of 2026-10-03: an unreadable reply holds the unit, as a missing gate
        report does). It is not read as the job's end, so nothing is interrupted, counted or started again: the
        unit is held at the poll's own state, and the recheck polls the same job, whose reply then says how it
        ended."""
        state = unit["state"]
        job_id = unit[JOB_COLUMN[state]]
        self._unreadable_polls.discard(str(job_id or ""))
        return self._contract_hold(unit, step=f"{state}_poll", problem=contract_problem(reply),
                                   detail={**dict(reply), "job_id": job_id}, resume_state=state, console_run=console_run)

    def _job_live(self, job_id: str) -> bool:
        """Whether the backend runs this job now."""
        job = self.ports.interactive.job(job_id)
        return job.get("ok") is not False and str(job.get("status") or "") in ("queued", "running")

    def _orphan_console(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """The run attempt of a Console of this unit that may still be running although no job of the
        backend runs it, or None.

        On Windows a Console Interactive started is not stopped with its backend (no job object), so a
        backend restart leaves it reading the unit's raw data: the restarted backend reports its job
        interrupted, or no longer knows it, and its single-flight refuses another Console on the unit. One
        whose backend is gone is stopped here (kill_orphan); one whose backend still runs, or cannot be
        read, is waited for, and so is one that would not stop. A job of this backend that is still running
        is no orphan: a start adopts it from Interactive's unit_busy reply.
        """
        interactive = self.ports.interactive
        attempt = interactive.live_attempt(unit.get("manifest_path") or "")
        if attempt is None:
            return None
        job_id = str(attempt.get("job_id") or "")
        if job_id and self._job_live(job_id):
            return None
        if interactive.backend_alive(attempt) is not False:
            return attempt
        tried = self._orphan_kills.get(job_id)
        if tried is not None and (self.now() - tried).total_seconds() < self.policy.busy_retry_seconds:
            return attempt
        self._orphan_kills[job_id] = self.now()
        killed = bool(interactive.kill_orphan(attempt))
        if (job_id, killed) not in self._orphans_recorded:
            self._orphans_recorded.add((job_id, killed))
            self._event("orphan_killed", {"job_id": job_id, "console_pid": attempt.get("console_pid"), "killed": killed},
                        unit["unit_key"])
        return interactive.live_attempt(unit.get("manifest_path") or "")

    def _state_diagnosing(self, unit: dict[str, Any]) -> bool:
        """The diagnostic's poll, then its estimate. Neither call going unanswered is the unit's failure (the user's
        defaults of 2026-10-03): a backend that does not answer pauses the campaign, and a reply the runner cannot
        read holds the unit (_estimate_unanswered, _console_lost). While the campaign is paused for the backend, a
        diagnostic that has ended waits for the fault recheck before its estimate is asked for again."""
        job_id = unit["diagnostic_job_id"]
        job = self.ports.interactive.job(job_id)
        if job.get("ok") is False:
            kind = policy.classify_result(job)
            if kind == policy.FAULT:
                self._pause("backend", f"The campaign backend did not answer for diagnostic job {job_id}.")
                return False
            if kind == policy.CONTRACT:
                self._note_unreadable_poll(unit, job)
                if self._orphan_console(unit) is not None:
                    return False
            if self._paused() == "backend":
                return False
            # The job is not known, or its reply not read: the diagnostic's output may still give the estimate.
            estimate = self._estimate(unit)
            if estimate is not None and estimate.get("ok") is not False:
                return self._diagnosed(unit, estimate)
            if estimate is not None and policy.classify_result(estimate) in (policy.FAULT, policy.CONTRACT, policy.BUSY):
                if self._orphan_console(unit) is not None:
                    return False
                return self._estimate_unanswered(unit, estimate, completed=False)
            return self._console_lost(unit, step="diagnostic", retry_state="metadata_prepared",
                                      unreadable=job if kind == policy.CONTRACT else None)
        status = str(job.get("status") or "")
        if status in ("queued", "running"):
            self._resend_cancel(job_id)
            return False
        if status != "completed":
            return self._console_ended(unit, job, step="diagnostic", retry_state="metadata_prepared")
        if self._paused() == "backend":
            return False
        estimate = self._estimate(unit)
        if estimate is None:
            run = self._open_console_end(unit, "completed")
            self._fail(unit, step="estimate", result={"ok": False, "reason": "estimate_unavailable"},
                       retry_state="metadata_prepared", console_run=run)
            return True
        if estimate.get("ok") is False:
            return self._estimate_unanswered(unit, estimate, completed=True)
        return self._diagnosed(unit, estimate)

    def _estimate_unanswered(self, unit: dict[str, Any], reply: Mapping[str, Any], *, completed: bool) -> bool:
        """The estimate call ended without an estimate (ok:false), after a diagnostic that completed or whose job
        is no longer known.

        A backend that does not answer (FAULT: a refused connection, a timeout, a reset) pauses the whole
        campaign and counts nothing: the unit stays diagnosing, a completed diagnostic's Console run ends as
        completed, and the estimate is asked for again once the fault recheck lifts the pause. A reply the runner
        cannot read (CONTRACT) holds the unit at diagnosing, and a busy one has it wait there, so the recheck asks
        the same diagnostic for its estimate rather than running another. Any other refusal is the estimate's
        failure, counted, and the diagnostic is run again, as an estimate that is not ready is."""
        kind = policy.classify_result(reply)
        if kind == policy.FAULT:
            run = self._open_console_end(unit, "completed") if completed else None
            self._fail(unit, step="estimate", result=reply, retry_state="diagnosing", console_run=run)
            return False
        run = self._open_console_end(unit, "completed" if completed else "interrupted")
        self._fail(unit, step="estimate", result=reply, console_run=run,
                   retry_state="metadata_prepared" if kind == policy.FAILED else "diagnosing")
        return True

    def _estimate(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """The stepped threshold from the diagnostic, with the campaign's step rule applied: {"estimate",
        "representative", "step", "family"}, the step being policy.estimate_step's record of the step the
        estimate used, the family step it searched first and whether and why it fell back (the user's rule of
        2026-10-06), and "family" the instrument family Interactive read, with its source. None where
        Interactive answered that no estimate is ready; its ok:false reply where a call did not give one, for the
        caller to classify (a backend that does not answer is not the unit's failure). An estimate whose step the
        rule does not give is a reply the runner cannot read (reason malformed): the unit is held, not run at a
        step nobody chose.

        INTERACTIVE DECIDES THE STEP (0.5.28, msdial-interactive-app#61). It reads the instrument family from
        the representative file (its vendor format or mzML header; the repository's declared instrument only
        over a format default), always searches that family's step first, and only records a requested step,
        never searching it. So the runner asks once, with no step, and reads the estimate against the family
        step of the family the estimate itself records (policy.family_step): it never asks again at a step of
        its own, which would come back unsearched and hold the unit for a step nobody searched (a multi-
        platform study's "Q Exactive; TripleTOF 6600" on a SCIEX .wiff; review of #61, 2026-10-07). Where the
        Catalog's instrument text would give another step, a note says so, and the unit runs at
        Interactive's.

        An Interactive before 0.5.28 records threshold_step alone, the step it was asked for, and labelled every
        mzML QTOF: for it alone the runner asks again at policy.threshold_step's step, which that build
        searches."""
        arguments = {"job_id": unit["diagnostic_job_id"], "manifest_path": unit["manifest_path"],
                     "minimum": self.policy.peak_count_min, "maximum": self.policy.peak_count_max}
        first = self.ports.interactive.estimate(**arguments, step=0)
        if first.get("ok") is False:
            return dict(first)
        if not first.get("ready"):
            return None
        representative = dict(first.get("representative") or {})
        estimate = dict(first.get("estimate") or {})
        if "coarse_threshold_step" not in estimate:
            asked = policy.threshold_step(
                unit["instrument"], str(representative.get("instrument_family") or ""),
                thermo_raw_inputs(self._manifest(unit)),
            )
            if int(estimate.get("threshold_step") or 0) != asked:
                second = self.ports.interactive.estimate(**arguments, step=asked)
                if second.get("ok") is False:
                    return dict(second)
                if not second.get("ready"):
                    return None
                estimate = dict(second.get("estimate") or {})
        family = {"instrument_family": str(estimate["instrument_family"] if "instrument_family" in estimate
                                           else representative.get("instrument_family") or ""),
                  "instrument_family_source": str(representative.get("instrument_family_source") or "")}
        if "coarse_threshold_step" in estimate:
            step = policy.family_step(family["instrument_family"])
            catalog = policy.threshold_step(unit["instrument"])
            if catalog != step:
                family["note"] = (
                    f"Interactive searched the {family['instrument_family'] or 'unrecorded'} family's step {step}"
                    + (f" (from {family['instrument_family_source']})" if family["instrument_family_source"] else "")
                    + f", where the Catalog's instrument text ({unit['instrument']}) would give {catalog}; the "
                    "family Interactive read from the file decides.")
        else:
            step = asked
        used = policy.estimate_step(estimate, step)
        if isinstance(used, str):
            return {"ok": False, "reason": "malformed", "detail": f"The peak-height estimate's step is not one the "
                    f"step rule gives: {used}.", "estimate": estimate}
        return {"estimate": estimate, "representative": representative, "step": used, "family": family}

    def _diagnosed(self, unit: dict[str, Any], estimate: Mapping[str, Any]) -> bool:
        values = estimate["estimate"]
        representative = estimate["representative"]
        self._move(
            unit, "diagnosed", minimum_peak_height=float(values.get("minimum_peak_height") or 0),
            diagnostic_peak_count=int(values.get("diagnostic_peak_count") or 0),
            threshold_step=int(estimate["step"]["threshold_step"]),
            coarse_threshold_step=int(estimate["step"]["coarse_threshold_step"]),
            step_fallback=int(estimate["step"]["step_fallback"]),
            fallback_reason=estimate["step"]["fallback_reason"],
            representative_file=str(representative.get("file_name") or representative.get("file_path") or ""),
            order_source=str(representative.get("selection_reason") or ""),
            end_console_run=self._open_console_end(unit, "completed"),
            detail={"estimate": dict(values), "representative_reason": representative.get("selection_reason"),
                    "instrument_family": dict(estimate.get("family") or {})},
        )
        return True

    def _state_diagnosed(self, unit: dict[str, Any]) -> bool:
        """The production plan, written without running; then the before-production gate.

        A FAIL there stops the run only for a check that breaks results (the user's rule of 2026-10-01):
        policy.BLOCKS_RUN_CHECKS, and any check the gate's report states blocks_run; and so does such a check
        left not evaluable where it is required (2026-10-02). Such a unit counts as failed, so it is retried
        twice and then its raw data go. Any other FAIL, a WARN and any other check left not evaluable are
        recorded, and the unit runs. A gate that gives no usable report holds the unit (_gate_hold).

        The pins are compared first (review 2): the method is written from the pinned Interactive, libraries and
        parameter template, so with one of them changed every unit alike would fail LIB-2 and lose its raw data,
        where the pin pause stops the campaign once and lifts when they match again.
        """
        if self._pin_check_failed():
            return False
        answers = self.answers(unit, unit["minimum_peak_height"])
        attempt = self.ledger.open_attempt(unit["unit_key"], "prepare_run", self.stamp(), tool="msdial_prepare_guided_analysis")
        result = self.ports.interactive.prepare_guided(input_path=unit["input_path"], answers=answers)
        if result.get("ok") is False:
            self._fail(unit, step="prepare_run", result=result, retry_state="diagnosed", attempt_id=attempt)
            return True
        # Interactive's plan warnings stop nothing (only its errors do), so the attempt keeps them: otherwise a
        # warning such as Blank interpolation on an inferred order would leave no trace once the unit ran.
        plan_warnings = self.redact({"plan_warnings": [
            str(item.get("message") or "") for item in ((result.get("plan") or {}).get("validation") or [])
            if isinstance(item, Mapping) and item.get("level") == "warning"
        ]})
        verdict = self._gate(unit, "before_production")
        problem = policy.gate_report_problem(verdict)
        if problem is not None:
            return self._gate_hold(unit, attempt, verdict, problem)
        mismatches = list(verdict.get("run_policy_mismatches") or [])
        if mismatches:
            # The gate's run_policy and this reader disagree: read the way that blocks, and said so.
            self._event("run_policy_mismatch", {"point": "before_production", "mismatches": mismatches}, unit["unit_key"])
        blocking = list(verdict.get("blocking_fail_ids") or [])
        unevaluated = list(verdict.get("blocking_unevaluated_ids") or [])
        if blocking or unevaluated:
            self._fail(
                unit, step="before_production_gate", attempt_id=attempt, retry_state="diagnosed",
                result={"ok": False, "reason": "gate_blocks_run", "blocking_fail_ids": blocking,
                        "blocking_unevaluated_ids": unevaluated, "run_policy_source": verdict.get("run_policy_source"),
                        **plan_warnings},
                gate=("before_production", verdict),
            )
            return True
        self._move(unit, "prepared", close_attempt=(attempt, "ok", False, plan_warnings), gate=("before_production", verdict))
        return True

    def _gate_hold(self, unit: dict[str, Any], attempt: int, verdict: dict[str, Any] | None, problem: str) -> bool:
        """The before-production gate gave no usable report (policy.gate_report_problem): the unit is held.

        The user's rule of 2026-10-02. Without a report the runner cannot tell whether a check that stops the
        run FAILed, so the unit does not run; nor is the gate's silence the unit's failure, so nothing is
        counted against it and its raw data are kept, where a counted failure would end, after its retries,
        in their deletion. It leaves the hand, so the other units go on, with a warning in the ledger (the
        transition, the attempt and a gate_held event) and in the status export. The gate is run again at
        the runner's next start, held_recheck_seconds after this try, and at an operator's recheck-held."""
        due = policy.iso(self.now() + timedelta(seconds=float(self.policy.held_recheck_seconds)))
        said = {"point": "before_production", "no_report": problem, "outcome": (verdict or {}).get("outcome"),
                "exit_code": (verdict or {}).get("exit_code"), "detail": (verdict or {}).get("detail")}
        self._move(
            unit, "gate_held", resume_state="diagnosed", next_attempt_at=due,
            detail={"gate_held": problem, "recheck_at": due},
            close_attempt=(attempt, "fault", False, said),
            gate=("before_production", verdict) if verdict else None,
        )
        self._event("gate_held", {**said, "warning": GATE_HELD_WARNING, "recheck_at": due}, unit["unit_key"])
        return True

    def _contract_hold(
        self,
        unit: dict[str, Any],
        *,
        step: str,
        problem: str,
        detail: Mapping[str, Any],
        resume_state: str = "downloaded",
        attempt_id: int | None = None,
        console_run: tuple[int, str] | None = None,
        gate: tuple[str, dict[str, Any]] | None = None,
    ) -> bool:
        """Interactive gave a reply or a record for this unit that the runner cannot read or act on: the unit is
        held (contract_held).

        "Stop" is per unit, never the runner's (the user's rule of 2026-10-02), so one unit's record pauses
        nothing; where an earlier runner paused the whole campaign until an operator resumed it, this one
        holds the unit as a missing gate report does (_gate_hold). It is not the unit's failure either,
        which would end in its raw data's deletion for a fault of the runner's: nothing is counted, its raw
        data are kept, and it leaves the hand, so the other units go on, with a warning in the ledger (the
        transition, the attempt and a contract_held event) and in the status export. The step it was held at
        is made again at the runner's next start, held_recheck_seconds after this try, and at an operator's
        recheck-held. A contract that breaks for every unit holds each one in turn, with its raw data, until
        the disk guard's pause."""
        due = policy.iso(self.now() + timedelta(seconds=float(self.policy.held_recheck_seconds)))
        said = self.redact({**dict(detail), "step": step, "contract": problem})
        record: dict[str, Any] = (
            {"close_attempt": (attempt_id, "fault", False, said)} if attempt_id is not None
            else {"new_attempt": {"step": step, "outcome": "fault", "counted": False, "detail": said}}
        )
        self._move(
            unit, "contract_held", resume_state=resume_state, next_attempt_at=due,
            detail={"contract_held": problem, "step": step, "recheck_at": due},
            end_console_run=console_run, gate=gate, **record,
        )
        self._event("contract_held", {**said, "warning": CONTRACT_HELD_WARNING, "recheck_at": due}, unit["unit_key"])
        return True

    def _state_gate_held(self, unit: dict[str, Any]) -> bool:
        """Once its recheck is due, a held unit goes back to diagnosed, whose step runs the gate again: a usable
        report then sends it on as any other, and none holds it again."""
        return self._recheck_due(unit, "gate_recheck", "diagnosed")

    def _state_contract_held(self, unit: dict[str, Any]) -> bool:
        """Once its recheck is due, a held unit goes back to the state it was held at, whose step is made again:
        a reply or a record the runner can read then sends it on as any other, and none holds it again."""
        return self._recheck_due(unit, "contract_recheck", "downloaded")

    def _recheck_due(self, unit: dict[str, Any], key: str, default: str) -> bool:
        due = policy.parse_iso(unit["next_attempt_at"])
        if due is not None and due > self.now():
            return False
        self._move(unit, unit["resume_state"] or default, detail={key: True})
        return True

    def _bring_recheck_forward(self, unit: Mapping[str, Any], source: str, request_id: int | None = None) -> str:
        """Make a held unit's recheck due now. Says what was done, for the operator's request."""
        gate = unit["state"] == "gate_held"
        kind = "gate" if gate else "disposition" if unit["state"] == DISPOSITION_HELD else "contract"
        detail: dict[str, Any] = {f"{kind}_recheck": source}
        if request_id is not None:
            detail["request_id"] = request_id
        self._move(unit, unit["state"], resume_state=unit["resume_state"] or ("diagnosed" if gate else "downloaded"),
                   next_attempt_at=self.stamp(), detail=detail)
        return f"{kind} recheck brought forward"

    def _held_units_recheck(self) -> bool:
        """When the runner starts, make the step of every held unit (HELD_STATES) again: their recheck is brought
        forward to now, and each is taken into the hand in its turn. Later rechecks come held_recheck_seconds
        after each try (_gate_hold, _contract_hold), so a hold the next start or a passing fault clears does
        not wait for an operator."""
        if self._held_units_rechecked:
            return False
        self._held_units_rechecked = True
        now = self.now()
        moved = False
        for unit in self.ledger.units(HELD_STATES):
            due = policy.parse_iso(unit["next_attempt_at"])
            if due is None or due > now:
                self._bring_recheck_forward(unit, "runner_start")
                moved = True
        return moved

    def _state_prepared(self, unit: dict[str, Any]) -> bool:
        if self._stale_after_wiff_fallback(unit):
            return True
        return self._console_start(unit, "run")

    def _state_running(self, unit: dict[str, Any]) -> bool:
        job_id = unit["run_job_id"]
        job = self.ports.interactive.job(job_id)
        if job.get("ok") is False:
            kind = policy.classify_result(job)
            if kind == policy.FAULT:
                self._pause("backend", f"The campaign backend did not answer for run job {job_id}.")
                return False
            if kind == policy.CONTRACT:
                # The reply cannot be read: the Console is waited for first, keeping the slot, and only then is the
                # manifest read, so a run that ends meanwhile is found finalized there rather than started again.
                self._note_unreadable_poll(unit, job)
                if self._orphan_console(unit) is not None:
                    return False
            manifest = self._manifest(unit) or {}
            if policy.outputs_produced(manifest) and (manifest.get("finalized_run") or {}).get("job_id") == job_id:
                return self._run_done(unit)
            return self._console_lost(unit, step="run", retry_state="prepared",
                                      unreadable=job if kind == policy.CONTRACT else None)
        status = str(job.get("status") or "")
        if status in ("queued", "running"):
            self._resend_cancel(job_id)
            return False
        if status != "completed":
            return self._console_ended(unit, job, step="run", retry_state="prepared")
        if not policy.outputs_produced(self._manifest(unit)):
            run = self._open_console_end(unit, "completed")
            self._production_ended(unit, "outputs_not_validated")
            self._fail(unit, step="run", result={"ok": False, "reason": "outputs_not_validated", "job_id": job_id},
                       retry_state="prepared", console_run=run, job_id=job_id)
            return True
        return self._run_done(unit)

    def _run_done(self, unit: dict[str, Any]) -> bool:
        self._production_ended(unit, "outputs_produced")
        size = self.ports.disk.tree_bytes(str(self._workspace(unit)))
        self._move(
            unit, "run_done", outputs_produced=1, peak_workspace_bytes=size,
            end_console_run=self._open_console_end(unit, "completed"),
        )
        return True

    def _state_run_done(self, unit: dict[str, Any]) -> bool:
        """QA, publication and the data-mining handoff. None of them fails the unit; each is recorded."""
        qa = self.ports.interactive.qa(manifest_path=unit["manifest_path"])
        qa_ok = qa.get("ok") is not False
        publication = self.ports.interactive.publication(manifest_path=unit["manifest_path"], run_qa=qa_ok)
        if publication.get("ok") is False and qa_ok:
            publication = self.ports.interactive.publication(manifest_path=unit["manifest_path"], run_qa=False)
        handoff = self.ports.interactive.data_handoff(job_id=unit["run_job_id"])
        outcomes = {name: ("ok" if value.get("ok") is not False else str(value.get("reason") or "failed"))
                    for name, value in (("qa", qa), ("publication", publication), ("handoff", handoff))}
        self._move(
            unit, "published", detail=outcomes,
            new_attempt={"step": "publish", "outcome": "ok" if set(outcomes.values()) == {"ok"} else "failed",
                         "counted": False, "detail": outcomes},
        )
        return True

    def _gate(self, unit: Mapping[str, Any], point: str) -> dict[str, Any] | None:
        """The gate's verdict at one point, or None where the policy runs no gate there.

        A gate the runner could not start - no workspace to run it on, or a port that raised - is a verdict
        too, with no report (policy.gate_report_problem): before production it holds the unit, after the
        run it is recorded, and in neither case is it the unit's failure."""
        if point not in self.policy.gate_points:
            return None
        workspace = self._workspace(unit)
        not_started = {"stage": "before-production" if point == "before_production" else "all", "strict": True,
                       "gate_commit": str((self.pins.get("gate") or {}).get("commit") or ""), "outcome": "error",
                       "not_started": True, "report_parsed": False}
        if not workspace.is_dir():
            return {**not_started, "detail": "The unit's workspace is not a directory, so the gate was not started."}
        number = len(self.ledger.gate_verdicts(unit["unit_key"])) + 1
        report = self.directory / "gate" / unit["unit_key"] / f"{number:02d}-{point}.json"
        try:
            return dict(self.ports.gate.run(str(workspace), point, report))
        except (MemoryError, ledger_module.LedgerError, sqlite3.Error):
            raise
        except Exception as error:  # noqa: BLE001 - a gate that could not run gives no report; it fails no unit
            return {**not_started, "detail": f"The gate could not be run: {type(error).__name__}: {error}"}

    def _after_run_gate(self, unit: Mapping[str, Any], point: str) -> dict[str, Any] | None:
        """The gate at a point after the run (pre_cleanup, final). A missing report is only recorded (the
        user's rule of 2026-10-02): the verdict is kept with what became of it and an event says so, and the
        unit ends as it was going to end, its raw data going by the deletion rule whatever the gate said."""
        verdict = self._gate(unit, point)
        problem = policy.gate_report_problem(verdict) if verdict is not None else None
        if problem is not None:
            self._event("gate_no_report", {"point": point, "no_report": problem, "outcome": verdict.get("outcome"),
                                           "exit_code": verdict.get("exit_code"), "detail": verdict.get("detail")},
                        unit["unit_key"])
        return verdict

    def _state_published(self, unit: dict[str, Any]) -> bool:
        verdict = self._after_run_gate(unit, "pre_cleanup")
        exit_code = verdict.get("exit_code") if verdict else None
        self._move(unit, "gated", gate=("pre_cleanup", verdict) if verdict else None, gate_exit_pre=exit_code)
        return True

    def _state_gated(self, unit: dict[str, Any]) -> bool:
        """Delete the raw data now that the outputs are produced, whatever the gate said (boundary 5)."""
        gate_note = f"gate pre_cleanup exit {unit['gate_exit_pre']}"
        raw, detail, boundary = "kept", "", None
        if self.campaign["raw_retention_policy"] != "delete_after_validated_output":
            detail = "the campaign keeps raw data"
        elif unit["role"] == "split_part":
            raw, detail = "deferred_to_parent", "released with the split parent once every part has ended"
        elif not self._live("5"):
            detail = "no live approval covers boundary 5"
        else:
            manifest = self._manifest(unit) or {}
            if manifest.get("status") == policy.RAW_CLEANED_STATUS:
                raw, boundary, detail = "released", "5", f"deleted after validated outputs; {gate_note}"
            else:
                result = self.ports.interactive.cleanup(manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit))
                if result.get("ok") is not False and result.get("deleted"):
                    raw, boundary, detail = "released", "5", f"deleted after validated outputs; {gate_note}"
                elif policy.classify_result(result) == policy.REFUSED:
                    detail = f"deletion refused: {result.get('codes') or result.get('detail')}"
                elif policy.classify_result(result) == policy.CONTRACT:
                    # A cleanup this Interactive cannot make as called: the unit's raw data are held, looked at
                    # again at every start and every few hours (_held_recheck), and the campaign goes on.
                    raw = "held"
                    detail = f"not deleted: {result.get('reason')}: {result.get('detail')}"
                else:
                    tried = self.ledger.count_attempts(unit["unit_key"], "release", ("failed",))
                    record = {"step": "release", "outcome": "failed", "counted": False,
                              "detail": self.redact({"blockers": result.get("blockers"), "detail": result.get("detail")})}
                    if tried + 1 < self.policy.max_attempts:
                        delay = self.policy.retry_delays_seconds[min(tried, len(self.policy.retry_delays_seconds) - 1)]
                        self._move(unit, "waiting_retry", resume_state="gated", new_attempt=record,
                                   next_attempt_at=policy.iso(self.now() + timedelta(seconds=float(delay))))
                        return True
                    self.ledger.close_attempt(self.ledger.open_attempt(unit["unit_key"], "release", self.stamp()),
                                              "failed", self.stamp(), detail=record["detail"])
                    raw = "held"
                    detail = f"not deleted: {result.get('blockers') or result.get('detail') or result.get('reason')}"
        self._move(unit, "releasing", raw_disposition=raw, raw_detail=self.redact(detail), boundary=boundary)
        return True

    def _state_releasing(self, unit: dict[str, Any]) -> bool:
        """The final gate, the Catalog's run record and the unit's campaign record; then done."""
        verdict = self._after_run_gate(unit, "final")
        exit_code = verdict.get("exit_code") if verdict else None
        terms = policy.report_terms(bool(unit["outputs_produced"]), exit_code)
        reason = "completed" if policy.COMPLETED in terms else "outputs_produced"
        late = self._late_refusal(unit)
        if late is not None:
            # A cross-unit check refused this unit after it had passed and gone on (WS0 decision B): it is not done.
            return self._invalidate_after_done(unit, late, gate_exit_final=exit_code,
                                               gate=("final", verdict) if verdict else None)
        self._record_run(unit, "completed" if reason == "completed" else "outputs_produced", exit_code)
        self._write_record(unit, "done", reason, unit["raw_disposition"], unit["raw_detail"] or "", final_exit=exit_code)
        self._move(unit, "done", terminal_reason=reason, gate_exit_final=exit_code,
                   gate=("final", verdict) if verdict else None)
        return True

    def _state_discarding(self, unit: dict[str, Any]) -> bool:
        """End a unit that produced no validated output, deleting its raw data under boundary 5."""
        pending = unit["pending_terminal"]
        info = _loads(unit["terminal_detail"])
        reason = str(info.get("reason") or pending)
        raw, detail, boundary = self._discard_raw(unit)
        if raw == "wait":
            tried = self.ledger.count_attempts(unit["unit_key"], "discard", ("failed",))
            record = {"step": "discard", "outcome": "failed", "counted": False, "detail": {"detail": detail}}
            if tried + 1 < self.policy.max_attempts:
                delay = self.policy.retry_delays_seconds[min(tried, len(self.policy.retry_delays_seconds) - 1)]
                self._move(unit, "waiting_retry", resume_state="discarding", pending_terminal=pending,
                           terminal_detail=unit["terminal_detail"], new_attempt=record,
                           next_attempt_at=policy.iso(self.now() + timedelta(seconds=float(delay))))
                return True
            raw = "held"
        # What it claimed of a download its group shares and never read, so the store may collect what no sibling
        # still needs; before the end is committed, and made again (to no effect) should the runner stop before it.
        # Not where the refusal it ends on leaves the files to a person: its claim keeps them in the store.
        for_person = raw in ("held", "kept") and info.get("reason_code") in policy.RAW_HELD_REFUSALS
        if not for_person:
            self._release_shared_claims({**unit, "raw_disposition": raw, "raw_detail": detail}, pending)
        fetched = _fetched_bytes(self._manifest(unit)) if for_person and unit["downloaded_bytes"] is None else 0
        # The gate reads a unit manifest; a unit that never downloaded has none to read.
        verdict = self._after_run_gate(unit, "final") if unit["manifest_path"] and Path(unit["manifest_path"]).is_file() else None
        exit_code = verdict.get("exit_code") if verdict else None
        self._record_run(unit, pending, exit_code)
        self._write_record(unit, pending, reason, raw, detail, final_exit=exit_code)
        self._move(
            unit, pending, terminal_reason=reason, terminal_detail=json.dumps(info, ensure_ascii=False, sort_keys=True),
            raw_disposition=raw, raw_detail=self.redact(detail), boundary=boundary, gate_exit_final=exit_code,
            gate=("final", verdict) if verdict else None, **({"downloaded_bytes": fetched} if fetched else {}),
        )
        return True

    def _discard_raw(self, unit: Mapping[str, Any], *, by_operator: bool = False) -> tuple[str, str, str | None]:
        """(raw disposition, detail, boundary crossed) for a unit ending without validated output, or ("wait",
        ...) to try again. Each deletion is the one Interactive performs for the unit's state: its cleanup for
        outputs that validated, else its discard (InteractivePort.discard: the approval-taking one once plan
        item 14 lands, the fallback until then). A deletion this Interactive cannot make as called (a tool or
        parameter it lacks, a reply of another shape) leaves the raw data held, looked at again at every start
        and every few hours (_held_recheck): one unit's deletion pauses nothing, as "stop" is per unit.

        Raw data a refusal holds for a person (policy.RAW_HELD_REFUSALS) are deleted only `by_operator`, at a
        release-held, or as an operator's skip ends the unit. A unit retried since and ended before another download
        still holds them."""
        ending = unit["pending_terminal"] or unit["state"]
        manifest = self._manifest(unit) if unit["manifest_path"] else None
        if manifest is None:
            return "none", "no raw data were downloaded", None
        if self._download_only(unit) is not None:
            return "kept", f"download-only: the unit {ending}, its raw data kept for review (2026-11-19)", None
        release = _releases_hold(unit)
        if unit["role"] == "split_part":
            if release:
                return self._release_part_hold(unit)
            return self._end_part(unit, manifest)
        if self.campaign["raw_retention_policy"] != "delete_after_validated_output":
            return "kept", "the campaign keeps raw data", None
        status = manifest.get("status")
        if status == "discarded":
            return "discarded", "deleted", "5"
        if status == policy.RAW_CLEANED_STATUS:
            return "released", "deleted by the cleanup of its validated outputs", "5"
        refusal = _loads(unit["terminal_detail"]).get("reason_code")
        refusal = refusal if refusal in policy.RAW_HELD_REFUSALS else policy.raw_held_for_person(unit)
        if refusal and ending != "skipped" and not by_operator:
            return "held", policy.raw_held_detail(refusal), None
        if not self._live("5"):
            return "kept", "no live approval covers boundary 5", None
        if policy.outputs_produced(manifest):
            # The run validated although its job ended otherwise: Interactive deletes such raw data only by
            # the normal cleanup, and discards only what produced no validated output.
            result = self.ports.interactive.cleanup(manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit))
            if result.get("ok") is not False and result.get("deleted"):
                return "released", f"deleted: the unit {ending}, its outputs validated", "5"
            if policy.classify_result(result) == policy.REFUSED:
                return "kept", f"deletion refused: {result.get('codes') or result.get('detail')}", None
            if policy.classify_result(result) == policy.CONTRACT:
                return "held", f"not deleted: {result.get('reason')}: {result.get('detail')}", None
            return "wait", str(result.get("blockers") or result.get("detail") or result.get("reason") or "not deleted"), None
        result = self.ports.interactive.discard(
            manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit),
            unit_id=unit["unit_key"], parent_unit_id=unit["parent_unit_key"] or "",
            release_disposition_hold=release,
        )
        if result.get("ok") is not False and result.get("deleted"):
            return "discarded", f"deleted: the unit {ending}" + (
                ", its disposition hold released by the operator's skip" if release else ""), "5"
        if policy.classify_result(result) == policy.REFUSED:
            return "kept", f"deletion refused: {result.get('codes') or result.get('detail')}", None
        if policy.classify_result(result) == policy.CONTRACT:
            return "held", f"not deleted: {result.get('reason')}: {result.get('detail')}", None
        blockers = [str(code) for code in result.get("blockers") or []]
        detail = str(result.get("detail") or result.get("reason") or "not deleted")
        if policy.DISPOSITION_HELD_BLOCKER in blockers and not release:
            # Interactive's disposition holds the unit, and no operator released it: its raw data are kept by
            # that decision, not held for a recheck, which would ask for the same refused discard forever.
            return "kept", f"kept: Interactive's campaign disposition holds the unit ({detail})", None
        if policy.discard_blocked_for_good(blockers):
            # A failed run that left an mzTab-M: Interactive discards no such unit's raw data, and asking
            # again changes nothing. Nothing here works around that by touching the unit's output: the raw
            # data are held, counted apart, until Interactive's own discard deletes them (plan item 14).
            return "held", f"not deleted ({', '.join(blockers)}): {detail}", None
        return "wait", detail, None

    def _end_part(self, unit: Mapping[str, Any], manifest: Mapping[str, Any]) -> tuple[str, str, str | None]:
        """A split part ending without validated output: its own discard, under boundary 5, records in Interactive
        that the part has ended, deleting nothing (its raw data are its parent's).

        Interactive counts a part as ended only from the part's own record: validated, skipped or excluded at its
        preflight, discarded, or run_failed after all its runs. A part whose diagnostic failed, or that stopped
        before its run, stays preflight_passed there, and its parent's release waited for it for good (V4,
        MPST000063, 2026-10-29). A part Interactive already records as ended is left as it is, and so is a part
        its disposition holds: only an operator's skip ends that one (_release_part_hold)."""
        detail = "deleted with the split parent once every part has ended"
        if self.campaign["raw_retention_policy"] != "delete_after_validated_output":
            return "deferred_to_parent", "the campaign keeps raw data", None
        if str(manifest.get("status") or "") in PART_ENDED_STATUSES or _held_by_disposition(unit):
            return "deferred_to_parent", detail, None
        if not self._live("5"):
            return ("deferred_to_parent", "no live approval covers boundary 5; the part's end is not recorded in "
                    "Interactive, so its parent's release waits for it", None)
        result = self.ports.interactive.discard(
            manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit),
            unit_id=unit["unit_key"], parent_unit_id=unit["parent_unit_key"] or "",
        )
        if result.get("ok") is not False and (result.get("part_ended") or result.get("deleted")):
            return "deferred_to_parent", f"the part's end recorded; {detail}", "5"
        if policy.classify_result(result) in (policy.REFUSED, policy.CONTRACT):
            # Not recorded, and asking again changes nothing: the parent's release then holds its raw data.
            return ("deferred_to_parent", f"the part's end was not recorded ({result.get('codes') or result.get('reason')}: "
                    f"{result.get('detail')}); its parent's release waits for it", None)
        return "wait", str(result.get("blockers") or result.get("detail") or result.get("reason") or "not recorded"), None

    def _release_part_hold(self, unit: Mapping[str, Any]) -> tuple[str, str, str | None]:
        """An operator's skip of a split part Interactive's disposition holds: the part's own discard, with
        release_disposition_hold, records that it has ended (deleting nothing; its raw data are its parent's),
        so the parent's release no longer waits for it. Until it is released, a held part keeps its parent's raw
        data. Under the campaign's retention and a live boundary 5 only, as any deletion."""
        if self.campaign["raw_retention_policy"] != "delete_after_validated_output":
            return "deferred_to_parent", "the campaign keeps raw data", None
        if not self._live("5"):
            return ("deferred_to_parent", "no live approval covers boundary 5; the parent's release passes the "
                    "operator's release of the part's disposition hold", None)
        result = self.ports.interactive.discard(
            manifest_path=unit["manifest_path"], authorization_path=self._authorization(unit),
            unit_id=unit["unit_key"], parent_unit_id=unit["parent_unit_key"] or "", release_disposition_hold=True,
        )
        if result.get("ok") is not False and (result.get("part_ended") or result.get("deleted")):
            return ("deferred_to_parent", "the part's disposition hold released by the operator's skip; its raw data "
                    "go with the split parent's once every part has ended", "5")
        if policy.classify_result(result) == policy.REFUSED:
            return "kept", f"hold release refused: {result.get('codes') or result.get('detail')}", None
        if policy.classify_result(result) == policy.CONTRACT:
            return ("deferred_to_parent", f"the part's hold was not released here ({result.get('reason')}: "
                    f"{result.get('detail')}); the parent's release passes the operator's release", None)
        return "wait", str(result.get("blockers") or result.get("detail") or result.get("reason") or "not released"), None

    def _held_recheck(self) -> bool:
        """Look again at every unit whose raw data are held, when the runner starts and every
        held_recheck_seconds after.

        Held raw data are ones the rules delete and Interactive would not: a failed run that left an mzTab-M,
        a split parent whose release Interactive does not have yet, a deletion a finalisation hold or a
        Console kept refusing, a cleanup or discard this Interactive cannot make as called. Their units have ended, and nothing else looks at an ended unit again, so
        raw data held once stayed for good, counted as used space by the disk guard, even after Interactive
        could delete them. A runner started on such an Interactive, or a hold that has since cleared, now
        releases them; their units end as they ended. Raw data held for a person (policy.raw_held_for_person) are not
        looked at here: only the operator's release-held deletes them."""
        now = self.now()
        if self._held_checked_at is not None and (now - self._held_checked_at).total_seconds() < self.policy.held_recheck_seconds:
            return False
        held = [unit for unit in self.ledger.units(ledger_module.TERMINAL_STATES)
                if unit["raw_disposition"] == "held" and not policy.raw_held_for_person(unit)]
        if held and self._pin_check_failed():
            return False
        self._held_checked_at = now
        released = False
        for unit in held:
            try:
                raw, _detail = self._release_held(unit)
            except (MemoryError, sqlite3.Error):
                raise
            except Exception as error:  # noqa: BLE001 - an ended unit's raw data are looked at again next time
                self._event("held_recheck_error", {"error_type": type(error).__name__, "detail": str(error)}, unit["unit_key"])
                continue
            released |= raw in ("released", "discarded")
        return released

    def _release_held(self, unit: Mapping[str, Any], *, by_operator: bool = False) -> tuple[str, str]:
        """Delete one ended unit's held raw data under boundary 5, with Interactive's own deletion for its
        state, and record what became of them without changing how the unit ended. Raw data held for a person go only
        `by_operator`."""
        if self.campaign["raw_retention_policy"] != "delete_after_validated_output":
            return "held", "the campaign keeps raw data"
        if not self._live("5"):
            return "held", "no live approval covers boundary 5"
        if unit["role"] == "split_parent":
            raw, detail, boundary = self._split_parent_raw(unit, self._parts(unit))
        else:
            raw, detail, boundary = self._discard_raw(unit, by_operator=by_operator)
        if raw not in ("released", "discarded"):
            return "held", detail
        if policy.raw_held_for_person(unit):
            # The claims its end left alone for that person: Interactive's discard releases those it finds by the unit's
            # workspace, and this the ones of a workspace under another name.
            self._release_shared_claims({**unit, "raw_disposition": raw, "raw_detail": detail}, str(unit["state"]))
        current = self._move(unit, unit["state"], raw_disposition=raw, raw_detail=self.redact(f"held, then {detail}"),
                             boundary=boundary, detail={"held_released": raw})
        self._write_record(current, current["state"], str(current["terminal_reason"]), raw, str(current["raw_detail"]),
                           final_exit=current["gate_exit_final"])
        return raw, detail

    def _state_waiting_retry(self, unit: dict[str, Any]) -> bool:
        due = policy.parse_iso(unit["next_attempt_at"])
        if due is not None and due > self.now():
            return False
        self._move(unit, unit["resume_state"], pending_terminal=unit["pending_terminal"] if unit["resume_state"] == "discarding" else None,
                   terminal_detail=unit["terminal_detail"] if unit["resume_state"] == "discarding" else None,
                   detail={"woke": True})
        return True

    def _state_queued(self, unit: dict[str, Any]) -> bool:
        self._move(unit, unit["resume_state"], detail={"turn": True})
        return True

    def _state_deferred_disk(self, unit: dict[str, Any]) -> bool:
        verdict = self._disk_verdict(unit)
        if verdict.never_fits or not verdict.admit:
            return False
        self._move(unit, unit["resume_state"] or "handoff_ready", detail={"disk": verdict.as_dict()})
        return True

    # ---- records --------------------------------------------------------------------------------------

    def _separation_provenance(self, unit: Mapping[str, Any]) -> dict[str, Any]:
        key = unit.get("parent_unit_key") or unit["unit_key"]
        field = person_separation.FIELD
        # Approval records the frozen request even if the manifest later becomes unreadable.
        if self._separation_units is None:
            self._separation_units = {
                event["unit_key"]: _loads(event["detail_json"])[field]
                for event in self.ledger.events("person_separation_planned")
            }
        return {field: self._separation_units[key]} if key in self._separation_units else {}

    def _class_from_selection(self, unit: Mapping[str, Any]) -> dict[str, Any] | None:
        """The Class the approval gave a unit whose selection keeps no declared sample (curated.class_from_selection),
        as its triage_validated event recorded it in the approval's own transaction, or None for every other unit, whose
        Class is the Catalog's. A split part's is its parent's."""
        if self._selection_classes is None:
            self._selection_classes = {}
            for event in self.ledger.events("triage_validated"):
                block = _loads(event["detail_json"]).get(curated.CLASS_FROM_SELECTION)
                if event["unit_key"] and isinstance(block, Mapping):
                    self._selection_classes[str(event["unit_key"])] = dict(block)
        return self._selection_classes.get(unit.get("parent_unit_key") or unit["unit_key"])

    def _class_provenance(self, unit: Mapping[str, Any]) -> dict[str, Any]:
        """What a run's records say of such a Class, where the Catalog holds no proposal to name: what it is, why, and
        the Catalog's Class that keeps no sample in the selection. Nothing for every other unit."""
        block = self._class_from_selection(unit)
        return {} if block is None else {curated.CLASS_FROM_SELECTION: {
            **{key: block.get(key) for key in ("kind", "reason", "class_label", "proposal_id", "selection_sha256")},
            "catalog_proposal_id": (block.get("catalog_class") or {}).get("proposal_id")}}

    def _record_run(
        self, unit: Mapping[str, Any], status: str, exit_code: int | None, *, job_id: str | None = None,
        final: bool = True,
    ) -> None:
        """The Catalog's analysis_run row for one production run of a unit, keyed <unit>:<job>. Never fatal.

        Every production attempt is recorded as it ends (final false: its own end, no gate verdict), failed
        ones included; the unit's end then completes the record of its last run with how the unit ended
        and the final gate's verdict. The Catalog keeps what a later call leaves empty.
        """
        job = job_id or unit.get("run_job_id")
        if not job:
            return
        workspace = self._workspace(unit)
        manifest = self._manifest(unit) or {}
        mztab_path, mztab_sha256 = "", ""
        validated_job = str((manifest.get("finalized_run") or {}).get("job_id") or job)
        for item in (manifest.get("mztab_validation") or {}).get("files") or [] if validated_job == job else []:
            path = Path(str(item.get("file") or ""))
            try:
                mztab_path = path.resolve().relative_to(workspace.resolve()).as_posix()
                mztab_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
            except (OSError, ValueError):
                mztab_path, mztab_sha256 = "", ""
            break
        values: dict[str, Any] = {
            "run_id": f"{unit['unit_key']}:{job}", "unit_id": unit["catalog_unit_id"], "status": status.replace(" ", "_"),
            "class_proposal_id": unit.get("class_proposal_id") or "",
            "interactive_version": str((self.pins.get("interactive") or {}).get("version") or ""),
            "msdial_version": _console_version(self.pins.get("console") or {}),
            "mztab_path": mztab_path, "mztab_sha256": mztab_sha256,
            "provenance": {
                **self._separation_provenance(unit),
                **self._class_provenance(unit),
                "campaign_id": self.campaign["campaign_id"], "approval_id": self.approval["approval_id"],
                "manifest_digest": self.campaign["manifest_digest"],
                "console_sha256": str((self.pins.get("console") or {}).get("binary_sha256") or ""),
                "extractor_sha256": str((self.pins.get("extractor") or {}).get("binary_sha256") or ""),
                **self._libraries_record(unit, job, manifest),
                "minimum_peak_height": unit.get("minimum_peak_height"), "threshold_step": unit.get("threshold_step"),
                "coarse_threshold_step": unit.get("coarse_threshold_step"), "step_fallback": _flag(unit.get("step_fallback")),
                "fallback_reason": unit.get("fallback_reason"),
                "attempt_status": status.replace(" ", "_") if not final else None,
            },
        }
        fallback = self.wiff_fallback_of(unit)
        if fallback:
            # The unit's inputs were switched from its .wiff2 to its .wiff after a Console failure (2026-10-31): the
            # rule, the failed job(s) and every file swapped, on every run record made after the switch. The .wiff2 run
            # that failed was recorded as it ended, before the switch was asked for.
            values["provenance"][WIFF_FALLBACK] = fallback
        if final:
            values.update(gate_verdict=policy.gate_verdict_token(exit_code), gate_exit_code=exit_code)
            values["provenance"].pop("attempt_status")
        result = self.ports.catalog.record_run(**self.redact(values))
        if result.get("ok") is False:
            self._event("catalog_run_not_recorded", {"run_id": values["run_id"], "detail": result.get("detail")}, unit["unit_key"])

    def _production_ended(self, unit: Mapping[str, Any], status: str) -> None:
        """Record the production attempt of a unit in 'running' as it ends, before the transition that says so."""
        if unit.get("state") == "running":
            self._record_run(unit, status, None, job_id=unit.get("run_job_id"), final=False)

    def _write_record(
        self, unit: Mapping[str, Any], state: str, reason: str, raw: str, raw_detail: str, *, final_exit: int | None = None,
        invalidation: Mapping[str, Any] | None = None,
    ) -> None:
        """campaign-record.json beside the unit's artifacts: which approval covered what, and how it ended. A unit
        invalidated after done (WS0 decision B) keeps its outputs, and its record says they are not valid
        (outputs_valid false, completed false, with the refusal in invalidation)."""
        workspace = self._workspace(unit)
        if not workspace.is_dir():
            return
        crossings = [
            {"boundary": item["boundary"], "at": item["at"], "to_state": item["to_state"], "approval_id": item["approval_id"]}
            for item in self.ledger.transitions(unit["unit_key"]) if item["boundary"]
        ]
        verdicts = [
            {"point": item["point"], "outcome": item["outcome"], "exit_code": item["exit_code"],
             "stage_reached": item["stage_reached"], "fail_ids": json.loads(item["fail_ids_json"]),
             "blocking_fail_ids": json.loads(item["blocking_fail_ids_json"]), "run_policy_source": item["run_policy_source"],
             "blocking_unevaluated_ids": json.loads(item["blocking_unevaluated_ids_json"]),
             "strict_hold_ids": json.loads(item["strict_hold_ids_json"])}
            for item in self.ledger.gate_verdicts(unit["unit_key"])
        ]
        outputs = bool(unit.get("outputs_produced"))
        record = {
            "schema": UNIT_RECORD_SCHEMA,
            **self._separation_provenance(unit),
            **self._class_provenance(unit),
            "campaign_id": self.campaign["campaign_id"],
            "approval_id": self.approval["approval_id"],
            "manifest_digest": self.campaign["manifest_digest"],
            "authorization_sha256": self.campaign["authorization_sha256"],
            "unit_key": unit["unit_key"],
            "catalog_unit_id": unit["catalog_unit_id"],
            "role": unit["role"],
            "parent_unit_key": unit.get("parent_unit_key"),
            "state": state,
            "terminal_reason": reason,
            "report_terms": policy.report_terms(outputs, final_exit),
            "outputs_produced": outputs,
            "completed": policy.COMPLETED in policy.report_terms(outputs, final_exit) and state != INVALIDATED_AFTER_DONE,
            "outputs_valid": outputs and state != INVALIDATED_AFTER_DONE,
            "invalidation": dict(invalidation) if invalidation else None,
            "boundary_crossings": crossings,
            "campaign_disposition": _loads(unit.get("disposition_json")) or None,
            "gate_verdicts": verdicts,
            "raw_disposition": raw,
            "raw_detail": raw_detail,
            "failures": unit.get("failures"),
            "interruptions": unit.get("interruptions"),
            "jobs": {"download": unit.get("download_job_id"), "diagnostic": unit.get("diagnostic_job_id"),
                     "run": unit.get("run_job_id")},
            "minimum_peak_height": unit.get("minimum_peak_height"),
            # The step the threshold was taken at, the instrument-family step searched first, and whether and why
            # it fell back to the finer one (2026-10-06); the last three are null for a unit diagnosed before.
            "threshold_step": unit.get("threshold_step"),
            "coarse_threshold_step": unit.get("coarse_threshold_step"),
            "step_fallback": _flag(unit.get("step_fallback")),
            "fallback_reason": unit.get("fallback_reason"),
            "diagnostic_peak_count": unit.get("diagnostic_peak_count"),
            # The switch of the unit's inputs from its .wiff2 to the .wiff beside them after a Console job failed (the
            # user's decision of 2026-10-31): the rule, the failed job(s) and every file swapped; null where none was.
            "encoding_fallback": self.wiff_fallback_of(unit),
            # What the campaign pinned of automatic RT correction, and whether this unit's runs went on without it
            # (null for a campaign whose policy pins none of it); whether its Blanks took a model interpolated by
            # analytical order, and the order source that decided it (blank_interpolation).
            "automatic_rt_correction": {
                "maximum_anchors": int(self.policy.automatic_rt_correction_maximum_anchors),
                "anchor_selection_failed": self._automatic_rt_selection_failed(unit["unit_key"]),
                "fallback_uncorrected": self.automatic_rt_fallback(unit["unit_key"]),
                "blank_interpolation_by_analytical_order": self.blank_interpolation(unit["unit_key"]),
                "analytical_order_source": self.analytical_order_source(unit["unit_key"]),
            } if self.pins_automatic_rt else None,
            "pins": {
                "console_sha256": (self.pins.get("console") or {}).get("binary_sha256"),
                "console_version": _console_version(self.pins.get("console") or {}) or None,
                "extractor_sha256": (self.pins.get("extractor") or {}).get("binary_sha256"),
            },
            # The libraries the approval names (the pins) and the ones the unit's last production run loaded, with
            # where that was read; both null as-run fields for a unit that never ran (_libraries_record).
            **self._libraries_record(unit, unit.get("run_job_id"), None),
            "written_at": self.stamp(),
        }
        _write_json(workspace / "campaign-record.json", self.redact(record))

    def _libraries_record(
        self, unit: Mapping[str, Any], job: str | None, manifest: Mapping[str, Any] | None
    ) -> dict[str, Any]:
        """What a unit's run record says of its libraries: libraries_authorized, the pins the approval names, and
        libraries_as_run, what production run `job` loaded, with libraries_as_run_source saying where that was read
        (_libraries_as_run). Until 2026-10-24 the records named the pins alone, and so named the approved LBM2 for
        the 15 preflight units that ran the official one. Where the two differ, a libraries_differ_from_authorization
        event says how, once for each difference."""
        authorized = [
            {"name": item["name"], "sha256": item["sha256"],
             **{key: item[key] for key in ("role", "ion_modes", "library_kind") if item.get(key) is not None}}
            for item in self.pins.get("libraries") or []
        ]
        ran, source = self._libraries_as_run(unit, job, manifest)
        if ran is not None:
            differences = library_differences(authorized, ran, self._ion_mode(unit))
            if any(differences.values()):
                # Without a kind difference the detail is as it was before kinds were compared, so an event a unit
                # already has is not said again.
                detail = {"job_id": job, "source": source,
                          **{key: value for key, value in differences.items() if value or key != "library_kind_differs"}}
                if not any(row["unit_key"] == unit["unit_key"] and _loads(row["detail_json"]) == self.redact(detail)
                           for row in self.ledger.events(LIBRARIES_DIFFER)):
                    self._event(LIBRARIES_DIFFER, detail, unit["unit_key"])
        return {"libraries_authorized": authorized, "libraries_as_run": ran, "libraries_as_run_source": source}

    def _libraries_as_run(
        self, unit: Mapping[str, Any], job: str | None, manifest: Mapping[str, Any] | None
    ) -> tuple[list[dict[str, Any]] | None, str | None]:
        """The libraries production run `job` of the unit loaded, by name and sha256 with their role and kind where
        the record gives them, and the record they were read from: the unit manifest's console_run_finalisation,
        which Interactive writes once the Console has returned, when it is this job's; else the libraries the run
        manifest recorded as the run was prepared (output/run-manifest.json). (None, None) for a unit with no
        production run, or whose run neither record describes."""
        if not job:
            return None, None
        manifest = manifest if manifest is not None else (self._manifest(unit) or {})
        finalisation = manifest.get("console_run_finalisation")
        if isinstance(finalisation, Mapping) and str(finalisation.get("job_id") or "") == str(job) \
                and isinstance(finalisation.get("libraries"), list):
            return as_run_libraries(finalisation["libraries"]), FINALISATION_LIBRARIES
        output = str(manifest.get("output_directory") or "").strip()
        prepared = _read_object(Path(output) / "run-manifest.json" if output else self._workspace(unit) / "output" / "run-manifest.json")
        if isinstance(prepared.get("libraries"), list):
            return as_run_libraries(prepared["libraries"]), PREPARED_LIBRARIES
        return None, None

    def _ion_mode(self, unit: Mapping[str, Any]) -> str:
        """The unit's ion mode as its runs are given it (answers): Interactive's answer seed first, then the ledger's."""
        try:
            seed = _loads((self._unit_directory(unit) / "answer-seed.json").read_text(encoding="utf-8"))
        except OSError:
            seed = {}
        return str(seed.get("ion_mode") or unit.get("ion_mode") or "")


def _write_json(path: Path, value: Any) -> None:
    from .ports import write_json_atomic

    write_json_atomic(path, value)


# ---- status, for the operator and for the later verification work ----------------------------------

def unit_status(unit: Mapping[str, Any], hold: str | None = None, automatic_rt_fallback: bool = False) -> dict[str, Any]:
    """One unit's status row. `hold` is why a held unit is held, as its hold recorded it (_hold_reasons): for
    gate_held what the gate gave instead of a report (policy.gate_report_problem), for contract_held what
    the runner could not read."""
    terms = policy.report_terms(bool(unit["outputs_produced"]), unit["gate_exit_final"])
    invalidated = unit["state"] == INVALIDATED_AFTER_DONE
    if invalidated:
        # Outputs kept, never completed: the export says so in the terms a reader filters on (WS0 decision B).
        terms = [term for term in terms if term != policy.COMPLETED] + [INVALIDATED_AFTER_DONE]
    warnings = []
    if invalidated:
        warnings.append(INVALIDATED_AFTER_DONE_WARNING)
    if unit["state"] == "gate_held":
        warnings.append(GATE_HELD_WARNING + (f" (no report: {hold})" if hold else ""))
    elif unit["state"] == "contract_held":
        warnings.append(CONTRACT_HELD_WARNING + (f" (contract: {hold})" if hold else ""))
    elif unit["state"] == DISPOSITION_HELD:
        warnings.append(DISPOSITION_HELD_WARNING + (f" (disposition: {hold})" if hold else ""))
    if unit["state"] == ledger_module.KEPT:
        warnings.append(KEPT_WARNING)
    if policy.raw_held_for_person(unit):
        warnings.append(f"{RAW_HELD_FOR_PERSON_WARNING} ({unit['raw_detail']})")
    if automatic_rt_fallback:
        warnings.append(AUTOMATIC_RT_FALLBACK_WARNING)
    if unit["state"] != DISPOSITION_HELD and policy.energy_sets_differ(_loads(unit.get("disposition_json"))):
        warnings.append(AIF_ENERGY_SETS_DIFFER_WARNING)
    return {
        **{key: unit.get(key) for key in TSV_COLUMNS if key not in ("report_terms", "warnings")},
        "report_terms": terms,
        "outputs_produced": bool(unit["outputs_produced"]),
        "completed": policy.COMPLETED in terms,
        "outputs_valid": bool(unit["outputs_produced"]) and not invalidated,
        "disposition": _loads(unit.get("disposition_json")) or None,
        "terminal_detail": unit.get("terminal_detail"),
        "raw_detail": unit.get("raw_detail"),
        "next_attempt_at": unit.get("next_attempt_at"),
        "warnings": warnings,
    }


def _hold_reasons(ledger: ledger_module.Ledger, units: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """For each held unit (HELD_STATES, DISPOSITION_HELD), why its last hold was made, read from the transition
    that made it."""
    reasons = {}
    for unit in units:
        state = unit["state"]
        if state not in HELD_STATES and state != DISPOSITION_HELD:
            continue
        for row in reversed(ledger.transitions(unit["unit_key"])):
            held = _loads(row["detail_json"]).get(state)
            if row["to_state"] == state and held:
                reasons[unit["unit_key"]] = str(held)
                break
    return reasons


def _automatic_rt_fallbacks(ledger: ledger_module.Ledger, campaign: Mapping[str, Any]) -> set[str]:
    """The units whose production runs went on without the automatic RT correction the campaign pins, as
    Runner.automatic_rt_fallback reads each one."""
    recorded = campaign.get("policy")
    if not policy.automatic_rt_correction_pinned(recorded):
        return set()
    rules = policy.CampaignPolicy.from_dict(recorded)
    if not (rules.automatic_rt_correction and rules.automatic_rt_correction_fallback):
        return set()
    return {str(item["unit_key"]) for item in ledger.attempts()
            if item["step"] == "run" and _loads(item["detail_json"]).get(AUTOMATIC_RT_FAILED) is True}


def _waits_for_an_operator(unit: Mapping[str, Any], ledger: ledger_module.Ledger) -> bool:
    """Whether a unit that has not ended waits only for an operator: held by Interactive's disposition with no
    recheck asked for (next_attempt_at unset), or a split parent whose parts that have not ended all do."""
    if unit["state"] == DISPOSITION_HELD:
        return unit["next_attempt_at"] is None
    if unit["state"] == "split_parent":
        open_parts = [part for part in ledger.units() if part["parent_unit_key"] == unit["unit_key"]
                      and part["state"] not in ledger_module.TERMINAL_STATES]
        return bool(open_parts) and all(_waits_for_an_operator(part, ledger) for part in open_parts)
    return False


def remaining_work(ledger: ledger_module.Ledger) -> list[str]:
    """What a runner started now could still do, read from the ledger alone; empty when the campaign has no
    work left.

    run checks this before it takes the runner lock, locks the Catalog or starts a backend (2026-10-07 review
    of PR #30): the scheduled task starts a runner every hour, and on a finished campaign each one used to lock
    the Catalog and start an Interactive backend, outside any job, that nothing then stopped. Work is a unit
    that has not ended (a unit waiting for disk or held for a recheck among them), an operator request no
    runner has handled, or an ended unit holding raw data the rules delete, which the runner looks at again
    while a live approval covers boundary 5 (_held_recheck). Raw data held for a person are no work: they wait for that
    person's release-held, which is a request."""
    units = ledger.units()
    reasons = []
    # A unit Interactive's disposition holds waits for an operator's recheck-held, which is a request, and so is
    # work then; until one is made, a runner started for it would do nothing (2026-10-07).
    open_units = [unit for unit in units if unit["state"] not in ledger_module.TERMINAL_STATES
                  and not _waits_for_an_operator(unit, ledger)]
    if open_units:
        reasons.append(f"{len(open_units)} unit(s) have not ended")
    requests = ledger.pending_requests()
    if requests:
        reasons.append(f"{len(requests)} operator request(s) wait for a runner")
    held = [unit for unit in units
            if unit["state"] in ledger_module.TERMINAL_STATES and unit["raw_disposition"] == "held"
            and not policy.raw_held_for_person(unit)]
    if held and ledger.campaign()["raw_retention_policy"] == "delete_after_validated_output" \
            and ledger.live_approval("5") is not None:
        reasons.append(f"{len(held)} ended unit(s) hold raw data the runner looks at again")
    return reasons


def summary(ledger: ledger_module.Ledger) -> dict[str, Any]:
    """Counts the operator reads. 'outputs produced' and 'completed' are kept apart (contradiction 18)."""
    units = ledger.units()
    states: dict[str, int] = {}
    raw: dict[str, int] = {}
    for unit in units:
        states[unit["state"]] = states.get(unit["state"], 0) + 1
        raw[unit["raw_disposition"]] = raw.get(unit["raw_disposition"], 0) + 1
    runner = ledger.runner()
    held = [unit for unit in units if unit["raw_disposition"] == "held"]
    # Of them, those a refusal holds for a person (policy.RAW_HELD_REFUSALS), which no recheck of the runner deletes.
    for_person = {unit["unit_key"]: policy.raw_held_for_person(unit) for unit in held if policy.raw_held_for_person(unit)}
    person_reasons: dict[str, int] = {}
    for code in for_person.values():
        person_reasons[code] = person_reasons.get(code, 0) + 1
    gate_held = [unit for unit in units if unit["state"] == "gate_held"]
    contract_held = [unit for unit in units if unit["state"] == "contract_held"]
    disposition_held = [unit for unit in units if unit["state"] == DISPOSITION_HELD]
    invalidated = [unit for unit in units if unit["state"] == INVALIDATED_AFTER_DONE]
    kept = [unit for unit in units if unit["state"] == ledger_module.KEPT]
    kept_for: dict[str, int] = {}
    for unit in kept:
        for code in _loads(unit.get("terminal_detail")).get("reasons") or ["unrecorded"]:
            kept_for[str(code)] = kept_for.get(str(code), 0) + 1
    held_for = {}
    for unit in disposition_held:
        for code in _loads(unit.get("disposition_json")).get("reasons") or ["unrecorded"]:
            held_for[str(code)] = held_for.get(str(code), 0) + 1
    # Decided to run as multi-energy AIF with a Console that has MsdialWorkbench #825 (Interactive 0.5.34).
    multi_energy = [unit for unit in units if isinstance(_loads(unit.get("disposition_json")).get("aif_multi_ce_run"), dict)]
    # Of them, those whose inputs record different energy sets, run as is (user decision, 2026-10-08).
    differing = [unit for unit in multi_energy if policy.energy_sets_differ(_loads(unit.get("disposition_json")))]
    # The excluded units by their reason: preflight_exclude (the raw-header disposition), download_blocked
    # (Interactive refused the download) and declared_inputs_unsupported_format (Interactive's attribute stage, the
    # contract of 2026-10-15).
    excluded_for: dict[str, int] = {}
    for unit in units:
        if unit["state"] == "excluded":
            excluded_for[str(unit["terminal_reason"])] = excluded_for.get(str(unit["terminal_reason"]), 0) + 1
    # What the finished downloads moved (download_transfer), beside what the units' raw trees hold: a shared object
    # fetched once for its group is in one unit's transfer and every sibling's downloaded bytes.
    finished = [_loads(row["detail_json"]) for row in ledger.attempts()
                if row["step"] == "download" and row["outcome"] == "ok"]
    transfers = [item["transfer"] for item in finished if isinstance(item.get("transfer"), Mapping)]
    return {
        "units": len(units),
        "states": dict(sorted(states.items())),
        policy.OUTPUTS_PRODUCED: sum(1 for unit in units if unit["outputs_produced"]),
        policy.COMPLETED: sum(1 for unit in units if unit["outputs_produced"] and unit["gate_exit_final"] == 0
                              and unit["state"] != INVALIDATED_AFTER_DONE),
        # Ran, then refused by a later cross-unit check of their download group (WS0 decision B): outputs kept and
        # flagged invalid, each waiting for a person's answer to INVALIDATION_QUESTION.
        INVALIDATED_AFTER_DONE: {"units": len(invalidated), "unit_keys": [unit["unit_key"] for unit in invalidated],
                                 "question_code": INVALIDATION_QUESTION if invalidated else None,
                                 "warning": INVALIDATED_AFTER_DONE_WARNING if invalidated else None},
        "raw_disposition": dict(sorted(raw.items())),
        "excluded_by_reason": dict(sorted(excluded_for.items())),
        # Download-only units downloaded and kept for review, never run, their raw data never deleted (2026-11-19).
        ledger_module.KEPT: {"units": len(kept), "unit_keys": [unit["unit_key"] for unit in kept],
                             "downloaded_bytes": sum(int(unit["downloaded_bytes"] or 0) for unit in kept),
                             "reasons": dict(sorted(kept_for.items())),
                             "warning": KEPT_WARNING if kept else None},
        # Still on the volume, against the rules: the disk guard sees them as used space, and so should the
        # person reading this.
        "raw_held": {"units": len(held), "downloaded_bytes": sum(int(unit["downloaded_bytes"] or 0) for unit in held),
                     "unit_keys": [unit["unit_key"] for unit in held],
                     "for_a_person": {"units": len(for_person), "unit_keys": list(for_person),
                                      "reasons": dict(sorted(person_reasons.items())),
                                      "warning": RAW_HELD_FOR_PERSON_WARNING + " (" + "; ".join(
                                          policy.raw_held_detail(code) for code in sorted(person_reasons)) + ")"
                                      if for_person else None}},
        "downloads": {"finished": len(finished), "bytes": sum(int(item.get("bytes") or 0) for item in finished),
                      "through_store": len(transfers),
                      **{key: sum(int(item.get(key) or 0) for item in transfers)
                         for key in ("transferred_bytes", "objects_fetched", "objects_refetched", "cache_hits")}},
        # Not run, for want of a before-production report: a warning, never a failure (2026-10-02).
        "gate_held": {"units": len(gate_held), "unit_keys": [unit["unit_key"] for unit in gate_held],
                      "warning": GATE_HELD_WARNING if gate_held else None},
        # Held for a reply or a record of Interactive's the runner cannot read: a warning, never a failure, and
        # never a pause of the campaign ("stop" is per unit, 2026-10-02).
        "contract_held": {"units": len(contract_held), "unit_keys": [unit["unit_key"] for unit in contract_held],
                          "warning": CONTRACT_HELD_WARNING if contract_held else None},
        # Held by Interactive's disposition (the AIF rule of 2026-10-07: a multi-collision-energy AIF unit waits for a
        # patched Console): not run, raw data kept, never a failure, lifted only by an operator's recheck-held.
        "disposition_held": {"units": len(disposition_held),
                             "unit_keys": [unit["unit_key"] for unit in disposition_held],
                             "reasons": dict(sorted(held_for.items())),
                             "recheck_asked": sum(1 for unit in disposition_held if unit["next_attempt_at"]),
                             "warning": DISPOSITION_HELD_WARNING if disposition_held else None},
        # Run as multi-energy AIF under policy.AIF_MULTI_CE_RULE: their disposition records aif_multi_ce_run.
        "multi_energy_aif_runs": {"units": len(multi_energy), "unit_keys": [unit["unit_key"] for unit in multi_energy],
                                  "rule": policy.AIF_MULTI_CE_RULE,
                                  "energy_sets_differ": {"units": len(differing),
                                                         "unit_keys": [unit["unit_key"] for unit in differing],
                                                         "recorded_as": policy.AIF_CE_SETS_DIFFER_RECORDED}},
        # The pause in force, named: one of the four pauses of the whole campaign, each lifting by itself, or
        # an operator's own (or a contract pause an earlier runner left), which waits for an operator's resume.
        "paused": {"kind": runner["pause_kind"], "name": policy.pause_name(runner["pause_kind"]),
                   "lifts": policy.pause_lifts(runner["pause_kind"]), "reason": runner["pause_reason"],
                   "at": runner["paused_at"]}
        if runner["paused"] else None,
        "campaign_pauses": {kind: {"name": name, "lifts": policy.pause_lifts(kind)} for kind, name in policy.CAMPAIGN_PAUSES.items()},
        "terms": {
            policy.OUTPUTS_PRODUCED: "every MS-DIAL output present and the mzTab-M validated",
            policy.COMPLETED: "outputs produced, and the final gate --strict exited 0",
        },
    }


def export_status(ledger: ledger_module.Ledger) -> tuple[dict[str, Any], str]:
    """The per-unit status as JSON and as TSV, for the later verification work."""
    campaign = ledger.campaign()
    units = ledger.units()
    reasons = _hold_reasons(ledger, units)
    fallbacks = _automatic_rt_fallbacks(ledger, campaign)
    rows = [unit_status(unit, reasons.get(unit["unit_key"]), unit["unit_key"] in fallbacks) for unit in units]
    document = {
        "schema": STATUS_SCHEMA,
        "campaign_id": campaign["campaign_id"],
        "manifest_digest": campaign["manifest_digest"],
        "summary": summary(ledger),
        "units": rows,
    }
    lines = ["\t".join(TSV_COLUMNS)]
    for row in rows:
        values = []
        for column in TSV_COLUMNS:
            value = row.get(column)
            if isinstance(value, list):
                value = ";".join(value)
            elif isinstance(value, bool):
                value = int(value)
            values.append("" if value is None else str(value).replace("\t", " ").replace("\n", " "))
        lines.append("\t".join(values))
    return document, "\n".join(lines) + "\n"
