"""The campaign manifest: which units, in what order, pinned to what, built read-only from the Catalog.

ONE MANIFEST PER POOL. The declared pool comes first: LC-MS units whose repository record declares DDA,
DIA, AIF or SWATH acquisition, does not say the study is targeted, and names one polarity or Both. The
acquisition-unknown pool is its own manifest, and its own approval: the same rules with the acquisition
mode left Unknown by the repository, which the raw headers settle after download (Interactive's
campaign_disposition says whether each unit then runs).

A UNIT WHOSE RECORD SAYS BOTH POLARITIES IS ADMITTED (user decision, 2026-10-29). Interactive reads each file's
polarity from its raw header and splits the unit into single-polarity parts, each run like any single-polarity
unit; a file whose scans switch polarity inside the one file is excluded with its reason (unresolved mixed polarity
is outside the campaign's scope: polarity_switching), one whose header gives no polarity is excluded as
polarity_unresolved, and the rest of the unit runs.

A PILOT IS ONE MANIFEST OF NAMED UNITS (plan --units). It plans exactly the analysis units it is given,
from both pools, and holds each to the rules of the pool it is in: selection_basis says which, for every
planned unit and every exclusion. A named unit in neither pool is listed as not_in_pool, and a name the
Catalog does not know refuses the plan. The pilot the user started on 2026-10-03 is 15 units, raw data
kept.

WHAT IS LEFT OUT, AND WHY, IS PART OF WHAT IS APPROVED. Every selected unit the plan will not run is
listed with its reason:

- no_files: the Catalog lists no raw file for it, so there is nothing to download (111 declared units);
- ion_mobility: the unit's OWN evidence says ion mobility (option A, decided 2026-10-03). This campaign is
  LC-MS only; LC-IM-MS is excluded this time (decided 2026-09-30). Where the Catalog provides
  ion_mobility_evidence(unit), only its state "enabled" from unit-level sources excludes; "mixed",
  "unknown" and a mention in the study's text alone (a title or abstract many units share) pass to
  Interactive. Without that helper, a unit is excluded only when its instrument, or a row's instrument
  field, names a TIMS, Synapt, Vion, 6560 or Cyclic instrument AND none of its inputs is a vendor container
  that cannot hold ion mobility (Bruker BAF or TSF). A unit whose ion-mobility instrument sits beside
  such containers (MTBKS219 and MTBKS220: BAF beside TDF, rows naming a timsTOF) reaches Interactive,
  whose per-file header check and split exclude the ion-mobility files or parts. The Catalog's own
  ion_mobility column is not read: it says Enabled for MTBKS217, a Waters Xevo G2 QTOF, only because the
  abstract it shares with other units mentions ion mobility;
- preexisting_workspace: the unit's own workspace, <workspace_root>\\<repository>\\<accession>\\<unit>, or
  that of one of its split parts (<unit>-<part>), holds an earlier run no campaign made (MTBLS2207's
  a22083b091a0ccd04489 and its -dda and -dia parts; MPST000007's 6f27431da49ec82f3734). The runner never
  writes into a workspace it did not make. The test is the unit's, not its accession's: the other units
  of such an accession are planned, and an accession-level workspace of an earlier run (MTBLS341,
  ST002419, MPST000008, whose raw, provenance and output sit in the accession folder itself) holds back
  none of its units, whose workspaces are folders of their own beside it. Those accessions are listed
  in the manifest (legacy_accession_workspaces) and in the text a person approves;
- campaign_workspace: the unit's own workspace was made by an earlier campaign, and the plan was not
  asked to take that campaign's unfinished units again (--replan-from). A campaign's workspaces are
  known by the authorization copy the runner writes into provenance before anything else is written
  there. Curated children use the same ownership guard: an existing child's campaign must be named,
  its state must permit replanning, and a skipped child is recorded in the exclusions. A child's
  provenance comes from its own workspace, not the parent's;
- fragmentation_not_cid_hcd: CID/HCD only (user decision, 2026-10-29). Every reference spectrum is CID/HCD-derived,
  so a unit is excluded where its OWN evidence names another fragmentation method (EAD, OAD, ECD, ETD, EThcD, EID,
  UVPD, IRMPD or the like), read as the ion-mobility option A reads its evidence: the unit's label, its
  analysis_unit_evidence, every one of its sample rows' attributes, or every one of its analysis files' names
  (fragmentation_reading). An instrument's model name is no evidence ("LTQ Orbitrap Velos ETD" says what the
  instrument can do, not what was done), so no instrument field is read for a method; a file name's token counts
  only where the unit's instrument could fragment so, or none is recorded (instrument_can, METHOD_INSTRUMENTS), and
  is otherwise recorded as not credible on that instrument (MTBLS2372's "AA_EAD_A_1.raw" on a Thermo Exactive). So is
  a sample row's name (MTBLS2372's Extract Name "AA_EAD_A_1"); a row field that states the method ("Fragmentation
  method: OAD"), the label and the unit's evidence are explicit statements, which no instrument is asked to confirm. The study's text alone never excludes a unit, since one study can hold EAD and CID units
  (MPST000010: unit 86f50459 is "EAD (14 eV)", its siblings CID or OAD): a study-level field (keywords, title,
  description, ...), or an attribute every unit of a study of several units carries alike, is study text. Absence
  of evidence means run. Where only some of a unit's files are named so, or only some of its rows state the method,
  the unit is planned and says so (fragmentation_reading, whose named_files are those files and the files of those
  rows), and Interactive 0.5.52's campaign lease keeps the same files out (fragmentation_not_cid_hcd: by their names,
  by the rows' statements, and by an mzML's activation terms); no vendor header records the method. A row that only
  names a method in a name, short of every row, is recorded and keeps nothing out. The study-shared filter reads
  names only, never a field that states the method (review of 2026-10-29). An identifier names nothing: a hyphenated
  GUID, or an all-hexadecimal run that is eight long or holds a digit. Every Interactive before 0.5.52 is refused;
- mzdata_only: every analysis file is mzData, which MS-DIAL cannot read and nothing here converts
  (mzXML is converted by Interactive and runs);
- no_download_object: files are listed, but none carries a URL;
- archive_too_small_for_raw_data: every object the unit downloads is an archive, every size is known, and together
  they hold under ARCHIVE_FLOOR_BYTES_PER_SAMPLE (50 kB) for each of its samples, which no LC-MS/MS run fits in.
  Workbench lists a study's methods or supplementary tables as its only download for some studies: ST001312.zip is
  18 kB of method texts and a PDF for 10 samples, ST003178_Supplemental_Tables.zip one spreadsheet for 38. Stage 3b
  (2026-11-06) downloaded 12 such units first, smallest first, and each failed in Interactive with no MS-DIAL input
  in what it fetched. In the declared pool the largest of them holds 30 kB per sample and the smallest archive with
  raw data 1.35 MB. The acquisition-unknown pool has no such gap, so the floor sits low: an archive kept that holds
  no raw data costs one small download and a failure, one left out that does would cost the unit;
- class_undecided: the Catalog neither proposed a Class nor recorded an abstention;
- not_in_pool (a pilot only): a named unit that neither pool's rules select.

A PLAN FROM TRIAGE FILES (plan --triage-dir, 2026-11-16). After stage3b ran every unit of a multi-unit accession on the
whole study's files (stopped 2026-11-15), a unit may be planned from its frozen triage file (the msdial-unit-triage
skill's, scripts/campaign/curated.py). scripts/validate-triage.py judges each accession's set against the Catalog rows
and archive listing the agent read (<accession>\\inputs\\), and the unit is further left out as:

- triage_missing / triage_unreadable: no triage file for it, or one that is not a triage of it;
- triage_not_pass: the validator holds or errors on its accession (the validator's findings are the detail). A unit out
  of the campaign's scope (status out_of_scope) holds itself alone: where nothing else holds the accession, its other
  units are planned, and each records the units left aside (curated.out_of_scope_units_beside);
- triage_member_unresolved: a kept row names no archive member, which Interactive needs to declare the input;
- triage_record_mismatch: the triage's decision record names another payload, or an archive listing it binds is
  missing or holds other bytes (Interactive would refuse it, curated_selection_record_mismatch);
- class_contrast_lost_after_triage: the approved Class, cut to the kept rows, loses a side of its contrast;
- triage_unit_excluded: the triage left the unit out by the policy of 2026-11-18 (status excluded), with its own reason
  as the detail: no_product_ion_files (no file with product-ion spectra once its MS1-only files are left out),
  no_files (no raw file of the unit in the deposit) or shared_content_unassigned (its arm's copies are byte-identical
  to another arm's, until a post-download reassignment exists).

DOWNLOAD-ONLY UNITS (plan --download-only-held, the author's decision of 2026-11-19: "In Pool A, doubtful or hard units
may be downloaded and kept without a run, provided each is recorded with its reason"; mzXML-only units are downloaded
and kept, their conversion to mzML comes later). With --triage-dir, a unit left out as triage_missing or triage_not_pass
(it needs a person, abstained or is out of scope, holds mzXML only, or its accession holds for another unit) is planned
download-only instead, unless its own triage's status is excluded or --reopen names it: no curated selection (the
Catalog handoff's whole file list, as a plan before triage downloads), and download_only {reasons, plan_reason,
validator_verdict, triage_status, question_codes, blocking_flags, excluded_row_reasons, triage path and sha256}. Every
other reason still leaves a unit out. The totals and the summary count download-only units and their bytes apart from
the run units, and say their raw data are kept; approving such a manifest covers boundary 1 (and the Class, 3) for them,
never 4 or 5. The runner downloads such a unit and ends it kept (machine.Runner._keep_download_only).

POLARITY-SPLIT UNITS (plan --polarity-split, the author's decision of 2026-11-19: "Polarity switching units are
analysed: for each file run a POS process and a NEG process separately"). With --triage-dir, a unit whose triage waits
for a person on polarity_switching alone (validate-triage.py polarity_split_refusal: status needs_person, every question
polarity_switching, no other blocking flag, unit ion mode switching, every such row naming its member) becomes two run
units, <unit_id>-pos and <unit_id>-neg, in its own download group, each with the curated selection of a child payload
derive_polarity_split writes under the campaign's handoffs\\<unit_key>\\ (curated.write_polarity_split_children), which
the validator checks in place of the parent (--polarity-split) and must pass for that unit. Both use the unit's Class
decision; the summary names the parents and counts their bytes once (POLARITY-SPLIT); the approval records
polarity_split_planned per child. A unit the decision does not reach falls back as before: download-only with
--download-only-held, else left out.

OWN-POLARITY UNITS (the same option, the author's decision of 2026-11-20). A repository may register a positive and a
negative analysis over one set of polarity-switching files, two Catalog units over the same files. A unit held as
above whose unit ion mode is positive or negative, or switching beside a partner of the opposite declared polarity
(validate-triage.py polarity_own_refusal, polarity_partner), becomes ONE run unit at its own polarity, <unit_id>-pos or
<unit_id>-neg: its child names the partner unit in polarity_split.partner_unit_id (null where none), and the plan's
polarity_split block names the partner's run key as sibling_unit_key. The two partners share their download group by
their shared objects, so their raw data go only after both have ended, as for two children of one unit; the summary
lists them under POLARITY-SPLIT as own-polarity units, and a partner's bytes are counted once.

A planned unit carries curated_selection (the triage path and sha256, its decision record's and the review log head's
sha256, the Catalog handoff and rows it was made from, the validator's sha256 and verdict, the rows kept and dropped by
reason, the flags, and the sha256 of the selection and of the analysis inputs) and class_on_triaged_rows, and the
summary prints them per unit, so the digest a person approves covers the selection. A triage with children becomes one
unit per child (<unit_id>-<child_key>). --reopen plans named done units of a --replan-from campaign again, each with its
reason code and evidence, into a workspace of its own (<unit_key>@<campaign_id>). Interactive 0.5.69 or later must be
pinned (CURATED_SELECTION_INTERACTIVE); an earlier one would run each unit on its whole study's files.

THE BYTES are the Catalog's download_plan (Catalog 0.6.0): distinct objects, each fetched once, with
size_known false for an object the repository listed without a size. Such a unit's bytes are a lower
bound, never 0, and the disk guard reserves room for it (policy.DiskPolicy).

THE DIGEST is sha256 over the manifest's canonical JSON (sorted keys, no spaces, UTF-8), and the file on
disk is exactly those bytes, so Interactive's campaign_authorization can check a manifest against the
digest a person approved by hashing the file. Nothing in it names a private library's location:
libraries are pinned by file name, sha256 and size.

THE LIBRARIES PINNED ARE THE ONES THE PROFILE NAMES (2026-10-24). The plan pins, and so the approval names, only the
resource map's libraries the profile names as library:<file name>, each with the role it is loaded in and the ion
modes whose units load it (library_pins); the map's other libraries are listed as left unpinned. The manifest also
states, for a unit of each ion mode, the annotation profile the pinned Interactive applies and the LBM score cutoffs
it writes into the method, read from that Interactive's code (annotation_record), and the summary says both. The plan
used to pin every mapped library, so a map that still locates the official LBM2 the profile replaced would have put
it into the approval.

THE AUTOMATIC RT CORRECTION IS STATED IN WHAT A PERSON APPROVES. The campaign runs it on, with at most 12 anchors,
#826's local window (the Console's 1.5 min) and an uncorrected fallback after an anchor-selection failure, Blanks
interpolated only by a recorded injection order (decided 2026-10-07). A --policy override may change that, and is
not refused for it, but the manifest names the fields the override set (policy_overrides) and keeps the
correction as the summary states it, words included (automatic_rt_correction), so the digest covers what the
person read; where it differs from the decision the summary says so first, in capitals. A manifest planned before
that record carries no statement, and approve refuses every such manifest, telling the person to plan again
(automatic_rt_statement_missing_problems): there is no exception for one that would run uncorrected, since the
user's answer of 2026-10-08 is that the default is correction ON, and a manifest planned now with the default
policy states it on. The statement also says where the profile turns the anchor-library
correction on, and every other setting of the automatic correction the profile gives; under the policy's pin a
profile that gives any of those is refused, since the decision is #826 with Interactive's defaults.
"""

from __future__ import annotations

import copy
import hashlib
from collections import Counter
import importlib
import inspect
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Iterable, Mapping, Sequence

from . import curated, person_separation, policy

MANIFEST_SCHEMA = "msdial-campaign-manifest.v1"
PROFILE_SCHEMA = "msdial-campaign-profile.v1"
AUTHORIZATION_SCHEMA = "msdial-campaign-authorization.v1"
POOLS = ("declared", "acquisition_unknown")
# A manifest of named units from both pools (plan --units), each held to its own pool's rules.
PILOT = "pilot"
# The ion modes a pool admits. Both since 2026-10-29: each file's polarity is read from its raw header, and the unit is
# split into single-polarity parts (Interactive's campaign disposition and split key).
POOL_ION_MODES = ("Positive", "Negative", "Both")
_POOL_ION_MODES_SQL = ", ".join(f"'{mode}'" for mode in POOL_ION_MODES)
_IC_ROWS = ", ".join("(?, ?, ?)" for _ in person_separation.UNITS)
_POOL_WHERE = {
    "declared": (
        "u.separation = 'LC-MS' AND u.acquisition_mode IN ('DDA', 'DIA', 'AIF', 'SWATH') "
        "AND (u.untargeted IS NULL OR u.untargeted <> 0) AND u.ion_mode IN (" + _POOL_ION_MODES_SQL + ")"
    ),
    "acquisition_unknown": (
        "(u.separation = 'LC-MS' OR (u.separation = 'Unknown' AND u.chromatography = ? "
        f"AND (s.repository, s.accession, u.unit_id) IN (VALUES {_IC_ROWS}))) AND u.acquisition_mode = 'Unknown' "
        "AND (u.untargeted IS NULL OR u.untargeted <> 0) AND u.ion_mode IN (" + _POOL_ION_MODES_SQL + ")"
    ),
}
_POLARITY_RULE = ("one polarity, or Both (each file's polarity read from its raw header, the unit split into "
                  "single-polarity parts, a file whose scans switch polarity excluded)")
SELECTION_RULES = {
    "declared": f"separation LC-MS; acquisition DDA, DIA, AIF or SWATH; untargeted not false; {_POLARITY_RULE}",
    "acquisition_unknown": ("LC-MS including the author's eight MB-POST IC exceptions; acquisition Unknown "
                            "(read from the raw headers); untargeted not false; "
                            f"{_POLARITY_RULE}"),
}
SELECTION_RULES[PILOT] = "the analysis units named with --units, each held to the rules of the pool it is in"
EXCLUSION_REASONS = (
    "no_files", "ion_mobility", "fragmentation_not_cid_hcd", "preexisting_workspace", "campaign_workspace",
    "mzdata_only", "no_download_object", "archive_too_small_for_raw_data", "class_undecided",
)
PILOT_EXCLUSION_REASONS = ("not_in_pool",) + EXCLUSION_REASONS
# What an accession-level workspace of an earlier run keeps in the accession folder itself (Interactive's
# layout before analysis units: <accession>\\raw, provenance and output).
ACCESSION_WORKSPACE_PARTS = ("raw", "provenance", "output")
# A unit a prior campaign ended in one of these, or has a job running for, is not planned again.
NOT_REPLANNED = frozenset({"done", "split_done", "downloading", "diagnosing", "running", "invalidated_after_done"})
# ...unless the plan reopens it (plan --reopen, with --replan-from its campaign and --triage-dir): a done unit whose
# outputs were found wrong (the 79 stage3b unit/parts of 2026-11-15 that ran on the whole study's files) is planned
# again with an explicit reason code and its evidence, into a workspace of its own, <unit_id>@<campaign_id>, so the
# earlier outputs are never changed. A unit with a job running is never reopened.
# invalidated_after_done (WS0 decision B): a unit that ran and a later cross-unit check refused; its outputs are kept, so
# it is planned again only by a person's reopen, as a done unit is.
REOPENABLE = frozenset({"done", "split_done", "invalidated_after_done"})
# A child of a triaged unit (<unit_id>-<child_key>, a polarity-split child included) is reopened by its own key, alone:
# its siblings are planned as they would be without it (reopened_children, 2026-12-28).
# The name Interactive gives a part of a unit it splits by the raw headers, after the unit's key: the acquisition mode,
# "im" for ion mobility and the polarity where the inputs differ in it (its _split_part_id). The part's workspace lies
# beside the unit's under that name, whatever the unit's own workspace is called.
SPLIT_PART = re.compile(r"-(?:dda|dia|aif)(?:-im)?(?:-(?:pos|neg))?", re.IGNORECASE)
# Planning from triage files (plan --triage-dir) leaves a unit out for these too (curated.EXCLUSION_REASONS).
TRIAGE_EXCLUSION_REASONS = curated.EXCLUSION_REASONS
# plan --download-only-held (the author's decision of 2026-11-19), as the manifest and the summary state it.
DOWNLOAD_ONLY_RULE = (
    "a unit the triage holds (triage_missing, or triage_not_pass: it needs a person, abstained, is out of scope, holds "
    "mzXML only, or its accession holds for another unit) is downloaded on the Catalog handoff's whole file list and "
    "kept with its reasons, never run and its raw data never deleted by the campaign; the approval covers its download "
    "(boundary 1) and its Class (boundary 3), never a run (4) or a deletion (5)")
# The first Interactive that applies a curated selection (curated_selection_path, the integration contract's A).
CURATED_SELECTION_INTERACTIVE = (0, 5, 69)
# The first Interactive that runs the archive members a triage adds beside the rows it keeps. An earlier one counts them
# (added_members_not_admitted) and runs without them: 32 finished runs lack their QCs and blanks so (INP-1, 2026-12-28).
# The Class of a selection that keeps no declared sample (curated.class_from_selection) was tested on it alone.
ADDED_MEMBERS_INTERACTIVE = (0, 5, 90)
ION_MOBILITY_INSTRUMENT = re.compile(r"tims|synapt|vion|6560|cyclic", re.IGNORECASE)
# Vendor containers that cannot hold an ion-mobility separation, as the Catalog names an input's format:
# Bruker BAF, and TSF (a timsTOF's spectra with TIMS off). Waters .raw and Agilent .d can hold either.
NON_ION_MOBILITY_FORMATS = frozenset({"bruker_baf", "bruker_tsf"})
# Where the Catalog's ion_mobility_evidence(unit) lives (Catalog fix/ion-mobility-from-unit-evidence); the plan
# uses it where it imports, and the fallback rule without it.
ION_MOBILITY_EVIDENCE_MODULES = ("msdial_repository_catalog.ion_mobility",)
# A source of that helper's evidence is the unit's own when it names the unit, its rows (row_instrument),
# its assay (assay_parameter), its samples, its files, inputs or containers (container_format), its
# instrument or a parameter; study_text, or a source that names nothing, is not.
_UNIT_LEVELS = ("unit", "row", "assay", "sample", "file", "input", "container", "instrument", "parameter")
# Look the helper up (the default) rather than be given one or told there is none (None).
DETECT = object()
MZDATA_SUFFIXES = (".mzdata", ".mzdata.xml")
ANALYSIS_ROLES = ("raw", "converted")
ARCHIVE_KINDS = frozenset({"archive", "bundle"})
# A unit that downloads only archives holding less than this for each of its samples is left out: no LC-MS/MS run
# fits in it (archive_too_small, 2026-11-06).
ARCHIVE_TOO_SMALL = "archive_too_small_for_raw_data"
ARCHIVE_FLOOR_BYTES_PER_SAMPLE = 50_000
# A drive path, a UNC path or a file:// URI: none belongs in a manifest a person approves and Interactive
# copies into every unit's provenance.
_ABSOLUTE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\[^\\\s]|file://", re.IGNORECASE)
# Catalog 0.6.1 prefers a convertible mzXML to an unreadable twin and reads the empty digest as a known 0:
# both change which files a unit holds and so its Class digest, which the runner compares before saving.
MINIMUM_CATALOG_VERSION = (0, 6, 1)


class PlanError(ValueError):
    """The plan cannot be made as asked; nothing was written."""


POLARITY_SPLIT_MODES = ("positive", "negative")
POLARITY_SPLIT_RULE = (
    "the author's decision of 2026-11-19: a unit held only on polarity_switching runs twice on the same files, once "
    "positive and once negative, one after the other; its raw data are deleted only after both have ended")
POLARITY_OWN_RULE = (
    "the author's decision of 2026-11-20: a unit held only on polarity_switching that the repository registers at one "
    "polarity, beside a partner unit of the other polarity over the same files, runs once at its own polarity; the "
    "shared raw data are deleted only after both partners have ended")


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", str(text or ""))[:3])


def canonical_bytes(manifest: Mapping[str, Any]) -> bytes:
    return policy.canonical_json(manifest)


def digest_of(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


# ---- selection and exclusions --------------------------------------------------------------------------

_UNIT_COLUMNS = (
    "unit_id", "repository", "accession", "instrument", "ion_mode", "acquisition_mode", "ion_mobility", "untargeted",
    "target_omics", "chromatography", "separation", "file_count",
)
_UNIT_SELECT = (
    "SELECT u.unit_id, s.repository, s.accession, u.instrument, u.ion_mode, u.acquisition_mode, "
    "u.ion_mobility, u.untargeted, u.target_omics, u.chromatography, u.separation, "
    "(SELECT COUNT(*) FROM raw_file r WHERE r.unit_id = u.unit_id) AS file_count "
    "FROM analysis_unit u JOIN study s ON s.study_id = u.study_id"
)


def _only(unit_ids: Sequence[str] | None) -> tuple[str, tuple[str, ...]]:
    if unit_ids is None:
        return "", ()
    names = tuple(str(item) for item in unit_ids)
    return f" AND u.unit_id IN ({', '.join('?' for _ in names) or 'NULL'})", names


def select_units(
    connection: sqlite3.Connection, pool: str, unit_ids: Sequence[str] | None = None,
) -> list[dict[str, Any]]:
    """Every unit of the pool, or those of `unit_ids` the pool's rules select, with what the exclusions read
    and the pool they were selected under. Read-only."""
    if pool not in _POOL_WHERE:
        raise PlanError(f"Unknown pool {pool!r}; choose one of {', '.join(POOLS)}.")
    only, names = _only(unit_ids)
    if pool == "acquisition_unknown":
        names = (person_separation.IC, *(v for row in person_separation.UNITS for v in row), *names)
    rows = connection.execute(
        f"{_UNIT_SELECT} WHERE {_POOL_WHERE[pool]}{only} ORDER BY s.repository, s.accession, u.unit_id", names,
    ).fetchall()
    units = [{**dict(zip(_UNIT_COLUMNS, tuple(row))), "pool": pool} for row in rows]
    suffixes: dict[str, list[str]] = {}
    for unit_id, path in connection.execute(
        f"SELECT r.unit_id, r.path FROM raw_file r JOIN analysis_unit u ON u.unit_id = r.unit_id "
        f"JOIN study s ON s.study_id = u.study_id WHERE {_POOL_WHERE[pool]}{only} "
        f"AND r.role IN ({', '.join('?' for _ in ANALYSIS_ROLES)})",
        names + ANALYSIS_ROLES,
    ):
        suffixes.setdefault(str(unit_id), []).append(str(path).casefold().rstrip("/\\"))
    for unit in units:
        unit["analysis_paths"] = suffixes.get(unit["unit_id"], [])
        unit.update(person_separation.binding(unit))
    return units


def select_named_units(connection: sqlite3.Connection, unit_ids: Sequence[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """A pilot's units: (those a pool selects, each under its pool's rules; those in neither pool).

    Raises PlanError for a name the Catalog does not know, so a mistyped id refuses the plan instead of
    shrinking it. Read-only."""
    requested = list(dict.fromkeys(str(item).strip() for item in unit_ids if str(item).strip()))
    if not requested:
        raise PlanError("--units names no analysis unit.")
    selected = [unit for pool in POOLS for unit in select_units(connection, pool, requested)]
    found = {unit["unit_id"] for unit in selected}
    missing = [name for name in requested if name not in found]
    only, names = _only(missing)
    outside = [
        {**dict(zip(_UNIT_COLUMNS, tuple(row))), "pool": None, "analysis_paths": []}
        for row in connection.execute(f"{_UNIT_SELECT} WHERE 1 = 1{only} ORDER BY s.repository, s.accession, u.unit_id", names)
    ] if missing else []
    unknown = sorted(set(missing) - {unit["unit_id"] for unit in outside})
    if unknown:
        raise PlanError(f"The Catalog has no analysis unit {', '.join(unknown[:10])}{' ...' if len(unknown) > 10 else ''}.")
    return selected, outside


def read_unit_list(value: str) -> list[str]:
    """The units of `plan --units`: a file that holds a JSON list of ids (or an object whose "units" or
    "unit_ids" is one), a file of ids separated by commas, blanks or lines ('#' starts a comment), or a
    comma-separated list on the command line."""
    text = str(value or "").strip()
    path = Path(text)
    if text and path.is_file():
        content = path.read_text(encoding="utf-8-sig")
        try:
            parsed = json.loads(content)
        except ValueError:
            tokens = re.split(r"[\s,]+", "\n".join(line.split("#", 1)[0] for line in content.splitlines()))
        else:
            if isinstance(parsed, Mapping):
                parsed = parsed.get("units", parsed.get("unit_ids"))
            if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
                raise PlanError(f"{path.name} is JSON but not a list of analysis unit ids.")
            tokens = parsed
    else:
        tokens = text.split(",")
    names = list(dict.fromkeys(token.strip() for token in tokens if token.strip()))
    if not names:
        raise PlanError("--units names no analysis unit.")
    return names


def campaign_of(workspace: Path) -> str | None:
    """The campaign that made a unit workspace, or None.

    The runner copies the campaign's authorization into <workspace>\\provenance before anything else is
    written there (the Class step), and the parts of a split get theirs as they are made.
    """
    try:
        record = json.loads((workspace / "provenance" / "campaign-authorization.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if isinstance(record, dict) and record.get("schema") == AUTHORIZATION_SCHEMA and str(record.get("campaign_id") or "").strip():
        return str(record["campaign_id"])
    return None


def replan_states(workspace_root: Path, campaign_ids: Iterable[str]) -> dict[str, dict[str, str]]:
    """{campaign id: {unit key: state}} of the prior campaigns whose unfinished units may be planned again.

    Only a campaign whose approval is revoked: a live one's units are its own, and its runner would take
    them up again beside the new campaign's. Read-only.
    """
    result: dict[str, dict[str, str]] = {}
    for campaign_id in campaign_ids:
        path = Path(workspace_root) / "_campaigns" / str(campaign_id) / "ledger.sqlite"
        if not path.is_file():
            raise PlanError(f"Campaign {campaign_id} has no ledger at {path}.")
        connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            approval = connection.execute("SELECT approval_id, revoked_at FROM approval").fetchone()
            if approval is None or approval[1] is None:
                raise PlanError(
                    f"Campaign {campaign_id}'s approval is not revoked; revoke it before its units are planned again."
                )
            result[str(campaign_id)] = {str(key): str(state) for key, state in connection.execute("SELECT unit_key, state FROM unit")}
        finally:
            connection.close()
    return result


def campaign_order(workspace_root: Path, campaign_ids: Iterable[str]) -> list[str]:
    """The campaigns in the order of their approvals, the latest last; in the order given where the time of any is not
    known. Read-only."""
    given = [str(item) for item in campaign_ids]
    times = {}
    for campaign_id in given:
        path = Path(workspace_root) / "_campaigns" / campaign_id / "ledger.sqlite"
        try:
            connection = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
            try:
                row = connection.execute("SELECT approved_at FROM approval").fetchone()
            finally:
                connection.close()
            times[campaign_id] = policy.parse_iso(row[0]) if row else None
        except (sqlite3.Error, ValueError, TypeError):
            times[campaign_id] = None
    if any(value is None for value in times.values()):
        return given
    return sorted(given, key=lambda item: times[item])


def split_parts(names: Iterable[str], key: str) -> list[str]:
    """Those of `names` (workspace folders, or unit keys) that are parts Interactive split unit `key` into."""
    return sorted(name for name in names if name.startswith(key) and SPLIT_PART.fullmatch(name[len(key):]))


def planned_again(folder: Path, key: str) -> list[tuple[str, str]]:
    """[(workspace, campaign)] of the workspaces of their own that reopened runs of `key` have in an accession's folder:
    <key>@<campaign>, by the campaign that made it, else by its name (the runner writes its authorization there later)."""
    if not folder.is_dir():
        return []
    return sorted((entry.name, campaign_of(entry) or entry.name[len(key) + 1:]) for entry in folder.iterdir()
                  if entry.name.startswith(key + "@") and entry.is_dir())


def elsewhere(folder: Path, key: str, replan: Mapping[str, Mapping[str, str]] | None, reopened: bool) -> tuple[str, str | None, str]:
    """(campaign, its state of `key` or None, the words) of a campaign that planned `key` again into a workspace of its
    own and may still run it, or whose finished run stands; ("", None, "") where none does. The first workspace of a unit
    names only the campaign that made it: one that --replan-from does not name may be live, and two would run one unit."""
    for workspace, campaign in planned_again(folder, key):
        state = (replan or {}).get(campaign, {}).get(key)
        if state is None:
            return campaign, None, (f"planned again by campaign {campaign} (workspace {workspace}), "
                                    + ("which does not know the unit" if campaign in (replan or {})
                                       else "which --replan-from does not name: it may be running"))
        if state in NOT_REPLANNED - (REOPENABLE if reopened else frozenset()):
            return campaign, state, f"planned again by campaign {campaign} (workspace {workspace}), where the unit is {state}"
    return "", None, ""


def earlier_runs(folder: Path, key: str, unit_id: str, replan: Mapping[str, Mapping[str, str]] | None,
                 order: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """Every --replan-from campaign that had `key`, in `order` (the latest last): its state, and the workspace of its run
    where it is still there. A child no campaign had gives its unit's."""
    order = list(order if order is not None else replan or {})
    name = next((item for item in (key, unit_id) if any(item in (replan or {}).get(campaign, {}) for campaign in order)), "")
    own = campaign_of(folder / name) if name and (folder / name).is_dir() else None
    again = {campaign: workspace for workspace, campaign in planned_again(folder, name)} if name else {}
    return [{"campaign_id": campaign, "state": replan[campaign][name], "unit_key": name,
             "workspace": again.get(campaign) or (name if own == campaign else None)}
            for campaign in order if name in (replan or {}).get(campaign, {})]


def workspace_root_cautions(workspace_root: str | Path, environment: Mapping[str, str] | None = None) -> list[str]:
    """Where the workspace root lies that the project keeps no campaign data (C:, the user profile, a temporary
    folder), as the summary a person approves says it (review 2). The runner refuses a relative root, a network or
    device path and one inside a code checkout (campaign-runner.py, resolve_workspace_root), but not these: its tests
    plan in temporary folders, and an approval may name such a root knowingly, so the words say it instead.
    setup-windows.ps1 refuses them only for the root it is given, which no campaign reads."""
    environment = os.environ if environment is None else environment
    text = str(workspace_root or "").strip()
    if not text:
        return []

    def spelled(value: str) -> str:
        # Long names and one case, so a folder spelled with an 8.3 name or in another case is the same folder.
        return os.path.normcase(os.path.realpath(value))

    root = spelled(text)

    def inside(folder: str) -> bool:
        base = spelled(folder).rstrip("\\/")
        return bool(base) and (root == base or root.startswith(base + os.sep))

    cautions = []
    drive = PureWindowsPath(str(environment.get("SystemDrive") or "").strip()).drive
    if drive and PureWindowsPath(root).drive.casefold() == drive.casefold():
        cautions.append(f"on the system drive {drive}")
    profile = str(environment.get("USERPROFILE") or "").strip()
    if profile and inside(profile):
        cautions.append("inside the user profile")
    if any(inside(folder) for folder in {str(environment.get(name) or "").strip() for name in ("TEMP", "TMP")} if folder):
        cautions.append("inside a temporary folder")
    return cautions


def legacy_accession_workspace(workspace_root: Path, repository: str, accession: str) -> bool:
    """Whether the accession folder is itself the workspace of an earlier accession-level run. Read-only."""
    folder = Path(workspace_root) / str(repository) / str(accession)
    return any((folder / name).is_dir() for name in ACCESSION_WORKSPACE_PARTS)


def workspace_exclusion(
    unit: Mapping[str, Any], workspace_root: Path, replan: Mapping[str, Mapping[str, str]] | None = None,
    reopen: Mapping[str, Any] | None = None,
) -> tuple[str | None, str]:
    """preexisting_workspace, campaign_workspace or None for this unit's workspace, with what was found.

    The unit's own workspace and its split parts' (<unit>-<part>): a run of the unit would make them
    again, and a part's id is its parent's with the part's key appended. And the workspaces a later campaign
    planned the unit again into (<unit>@<campaign>, elsewhere).
    """
    accession = workspace_root / str(unit["repository"]) / str(unit["accession"])
    if not accession.is_dir():
        return None, ""
    unit_id = str(unit["unit_id"])
    _campaign, _state, said = elsewhere(accession, unit_id, replan, unit_id in (reopen or {}))
    if said:
        return "campaign_workspace", said
    foreign = sorted(
        entry.name for entry in accession.iterdir()
        if entry.is_dir() and (entry.name == unit_id or entry.name.startswith(unit_id + "-")) and not campaign_of(entry)
    )
    if foreign:
        return "preexisting_workspace", f"{accession.name} holds {', '.join(foreign[:5])}, made by no campaign"
    own = accession / unit_id
    made_by = campaign_of(own) if own.is_dir() else None
    if made_by is None:
        return None, ""
    state = (replan or {}).get(made_by, {}).get(str(unit["unit_id"]))
    if state is not None and state not in NOT_REPLANNED:
        return None, ""
    if state in REOPENABLE and unit_id in (reopen or {}):
        # Reopened with its reason: planned into a workspace of its own (reopened_workspace), never this one.
        return None, ""
    if made_by not in (replan or {}):
        return "campaign_workspace", f"made by campaign {made_by}"
    return "campaign_workspace", f"made by campaign {made_by}, where the unit is {state or 'unknown'}"


def reopened_children(reopen: Mapping[str, Any] | None, unit_ids: Iterable[str]) -> tuple[dict[str, str], list[str]]:
    """({child key: its Catalog unit id}, [keys no selected unit explains]) for the --reopen keys that are no selected
    unit themselves. A child's key is its unit's id, '-' and the child's own key; the longest unit id that fits is its
    unit. Whether the unit's triage makes that child is known only once it is planned (build_manifest)."""
    ids = {str(item) for item in unit_ids}
    children: dict[str, str] = {}
    unknown: list[str] = []
    for key in sorted(set(reopen or {}) - ids):
        fits = [item for item in ids if key.startswith(item + "-") and len(key) > len(item) + 1]
        if fits:
            children[key] = max(fits, key=len)
        else:
            unknown.append(key)
    return children, unknown


# ---- ion mobility (option A, 2026-10-03) ------------------------------------------------------------------

def catalog_ion_mobility_evidence() -> Callable[[Mapping[str, Any]], Any] | None:
    """The Catalog's ion_mobility_evidence(unit) where this Catalog has it, else None (the fallback rule)."""
    for name in ION_MOBILITY_EVIDENCE_MODULES:
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        helper = getattr(module, "ion_mobility_evidence", None)
        if callable(helper):
            return helper
    return None


def _clip(value: Any, limit: int = 100) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _unit_level(source: Any) -> bool:
    if isinstance(source, Mapping):
        if isinstance(source.get("unit_level"), bool):
            return source["unit_level"]
        level = source.get("level") or source.get("scope") or ""
    else:
        level = str(source or "").split(":", 1)[0]
    level = str(level).strip().casefold()
    return bool(level) and not level.startswith("study") and level.startswith(_UNIT_LEVELS)


def _describe_source(source: Any) -> str:
    if not isinstance(source, Mapping):
        return _clip(source)
    level = source.get("level") or source.get("scope") or ""
    field = source.get("field") or source.get("source_field") or source.get("name") or ""
    value = source.get("value") or source.get("text") or source.get("source_value") or ""
    return _clip(" ".join(str(part) for part in (level, f"{field}:" if field else "", value) if part))


def _read_evidence(result: Any) -> dict[str, Any] | None:
    """The helper's answer as the plan reads it, or None where it cannot be read:
    {"state": "enabled" | "mixed" | "none" | "unknown", "sources": ["row_instrument", "assay_parameter",
    "container_format", "study_text", ...], "reason": "..."}; a source may also be {"level": ..., "field": ...,
    "value": ...}."""
    if not isinstance(result, Mapping) or not str(result.get("state") or "").strip():
        return None
    sources = result.get("sources", result.get("evidence")) or []
    if isinstance(sources, (str, Mapping)):
        sources = [sources]
    if not isinstance(sources, (list, tuple)):
        return None
    return {"state": str(result["state"]).strip().casefold(), "sources": list(sources),
            "unit_sources": [item for item in sources if _unit_level(item)],
            "reason": str(result.get("reason") or "") if isinstance(result.get("reason"), str) else ""}


def _fallback_ion_mobility(record: Mapping[str, Any]) -> dict[str, Any]:
    """Without the Catalog's helper: excluded only when the unit's instrument, or a row's instrument field,
    names an ion-mobility instrument and none of its inputs is a container that cannot hold ion mobility."""
    named: dict[tuple[str, str], int] = {}
    if ION_MOBILITY_INSTRUMENT.search(str(record.get("instrument") or "")):
        named[("instrument", str(record["instrument"]))] = 1
    for sample in record.get("samples") or []:
        for field, value in (sample.get("attributes") or {}).items():
            if "instrument" in str(field).casefold() and ION_MOBILITY_INSTRUMENT.search(str(value)):
                named[(str(field), str(value))] = named.get((str(field), str(value)), 0) + 1
    formats: dict[str, int] = {}
    for item in record.get("analysis_inputs") or []:
        for part in str(item.get("format") or "").split("+"):
            if part:
                formats[part] = formats.get(part, 0) + 1
    beside = any(name in NON_ION_MOBILITY_FORMATS for name in formats)
    column = str(record.get("ion_mobility") or "")
    if named:
        (field, value), rows = next(iter(named.items()))
        said = f"{field}{f' ({rows} rows)' if rows > 1 else ''} names {_clip(value, 80)!r}"
        if not beside:
            return {"excluded": True, "signal": True, "state": "enabled",
                    "detail": f"{said}, and none of its inputs is a Bruker BAF or TSF container"}
        containers = ", ".join(f"{name} {count}" for name, count in formats.items())
        return {"excluded": False, "signal": True, "state": "mixed",
                "detail": f"{said}, beside inputs that cannot hold ion mobility ({containers}): Interactive's "
                          "header check and split exclude the ion-mobility files or parts"}
    if column in ("Enabled", "Mixed"):
        return {"excluded": False, "signal": True, "state": "unknown",
                "detail": f"the Catalog's ion_mobility is {column}, but neither the unit's instrument nor a row's "
                          "instrument field names an ion-mobility instrument"}
    return {"excluded": False, "signal": False, "state": "unknown", "detail": ""}


def unread_ion_mobility(problem: str) -> dict[str, Any]:
    """The reading of a unit whose Catalog record could not be read (Catalog.get_unit raised): never excluded for
    ion mobility. The plan's own row holds neither the unit's sample rows nor its inputs, so read alone it would
    take a timsTOF named beside Bruker BAF folders (MTBKS219, MTBKS220) for ion mobility alone, which option A
    forbids at plan time. The unit passes to Interactive's header check, and the manifest says why (`signal`)."""
    return {"excluded": False, "evidence": "not_read", "state": "unknown", "signal": True,
            "detail": f"not read: the Catalog's record of the unit could not be read ({_clip(problem, 160)}), so it is "
                      "not excluded for ion mobility on the plan's own row; Interactive's header check decides each file"}


def ion_mobility_reading(record: Mapping[str, Any], evidence: Callable[[Mapping[str, Any]], Any] | None) -> dict[str, Any]:
    """Whether the unit is excluded for ion mobility, read from its own evidence (option A, 2026-10-03).

    `record` is the Catalog's unit (Catalog.get_unit); where that could not be read the plan takes
    unread_ion_mobility() instead, never its own row. With the Catalog's ion_mobility_evidence, only its state
    "enabled" from unit-level sources excludes; an answer the plan cannot read falls back to the rule without
    it, and says so. Returns {"excluded", "evidence" ("catalog", "fallback" or, from unread_ion_mobility,
    "not_read"), "state", "signal" (anything named ion mobility at all, or nothing read), "detail"}."""
    if evidence is not None:
        try:
            read = _read_evidence(evidence(record))
            problem = "" if read is not None else "an answer of another shape"
        except Exception as error:  # noqa: BLE001 - an answer the plan cannot read is the fallback's to decide
            read, problem = None, f"{type(error).__name__}: {error}"
        if read is not None:
            excluded = read["state"] == "enabled" and bool(read["unit_sources"])
            shown = read["unit_sources"] if excluded else read["sources"]
            said = "; ".join(_describe_source(item) for item in shown[:3])
            if excluded:
                detail = f"enabled from the unit's own evidence ({said})"
            elif read["state"] == "enabled":
                detail = f"enabled from the study's text only ({said}), which is not the unit's evidence"
            elif read["state"] in ("mixed", "unknown"):
                detail = f"{read['state']}{f' ({said})' if said else ''}: Interactive's header check decides each file"
            else:
                detail = f"{read['state']}{f' ({said})' if said else ''}"
            if read["reason"]:
                detail += f"; {_clip(read['reason'], 240)}"
            signal = excluded or read["state"] in ("enabled", "mixed") or str(record.get("ion_mobility") or "") in ("Enabled", "Mixed")
            return {"excluded": excluded, "evidence": "catalog", "state": read["state"], "signal": signal,
                    "detail": f"the Catalog's ion_mobility_evidence: {detail}"}
        fallback = _fallback_ion_mobility(record)
        return {**fallback, "evidence": "fallback", "signal": True,
                "detail": f"the Catalog's ion_mobility_evidence could not be read ({_clip(problem)}); "
                          f"{fallback['detail'] or 'nothing of the unit names ion mobility'}"}
    return {**_fallback_ion_mobility(record), "evidence": "fallback"}


def exclusion_reasons(
    unit: Mapping[str, Any], workspace_root: Path, replan: Mapping[str, Mapping[str, str]] | None = None,
    ion_mobility: Mapping[str, Any] | None = None, fragmentation: Mapping[str, Any] | None = None,
    reopen: Mapping[str, Any] | None = None,
) -> list[str]:
    """Every static reason this unit will not run, in EXCLUSION_REASONS order.

    `ion_mobility` is ion_mobility_reading() of the unit's Catalog record; without it the unit is not excluded
    for ion mobility, since the plan's row holds neither its sample rows nor its inputs (unread_ion_mobility).
    `fragmentation` is fragmentation_reading() of the same record; without it the unit is not excluded for its
    fragmentation method (absence of evidence means run)."""
    reasons = []
    if not unit["file_count"]:
        reasons.append("no_files")
    if ion_mobility is not None and ion_mobility["excluded"]:
        reasons.append("ion_mobility")
    if fragmentation is not None and fragmentation["excluded"]:
        reasons.append(NOT_CID_HCD)
    workspace, _detail = workspace_exclusion(unit, workspace_root, replan, reopen)
    if workspace:
        reasons.append(workspace)
    paths = unit.get("analysis_paths") or []
    if paths and all(path.endswith(MZDATA_SUFFIXES) for path in paths):
        reasons.append("mzdata_only")
    return reasons


# ---- CID/HCD only (2026-10-29) -------------------------------------------------------------------------------

NOT_CID_HCD = "fragmentation_not_cid_hcd"
CID_HCD_ONLY_RULE = "cid_hcd_only_2026_10_29"
# The Interactive that keeps a unit's files out by their names (msdial_app.fragmentation): a unit planned with some of
# its files named so is refused to an earlier one, which would run them.
CID_HCD_ONLY_INTERACTIVE = (0, 5, 52)
# THE TOKEN RULE, held identical in Interactive (fragmentation.py), the campaign plan and the gate. A token is whole
# when no letter or digit stands before it and no letter after it. It names nothing inside an identifier: a run of
# letters and digits that is all hexadecimal and either eight long or more or holds a digit (8ead4b2c, ead1), or a
# hyphenated GUID (95c44b45-ead1-43e8-afd1-de952d13d4ae). With words, repository text may spell a method out.
NON_CID_METHODS = ("EAD", "OAD", "ECD", "ETD", "EThcD", "ETciD", "NETD", "EDD", "EID", "UVPD", "IRMPD")
GUID_PATTERN = r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
METHOD_WORDS_PATTERN = (
    r"electron[- ]activated dissociation|oxygen[- ]attachment dissociation|electron[- ]capture dissociation|"
    r"electron[- ]transfer dissociation|electron[- ]induced dissociation|ultraviolet photodissociation|"
    r"infrared multiphoton dissociation"
)
WORD_METHODS = {"electron activated": "EAD", "oxygen attachment": "OAD", "electron capture": "ECD",
                "electron transfer": "ETD", "electron induced": "EID", "ultraviolet photodissociation": "UVPD",
                "infrared multiphoton": "IRMPD"}
# A sample-row field that states how the ions were fragmented ("analyticalCondition / Fragmentation method"): an
# explicit statement, held to no instrument and never read as the study's text. An instrument field names a model,
# which says what the instrument can do, never what was done, and is no evidence at all.
METHOD_STATEMENT_FIELD_PATTERN = r"fragment|dissociation|activation|collision"
INSTRUMENT_FIELD_PATTERN = r"instrument"
_CANONICAL_METHOD = {name.casefold(): name for name in NON_CID_METHODS}
_METHOD_TOKEN = re.compile(
    r"(?<![A-Za-z0-9])(" + "|".join(sorted(NON_CID_METHODS, key=len, reverse=True)) + r")(?![A-Za-z])", re.IGNORECASE)
_METHOD_WORDS = re.compile(METHOD_WORDS_PATTERN, re.IGNORECASE)
_ALNUM_RUN = re.compile(r"[A-Za-z0-9]+")
_ALL_HEX = re.compile(r"[0-9A-Fa-f]+")
_GUID = re.compile(GUID_PATTERN)
_METHOD_STATEMENT_FIELD = re.compile(METHOD_STATEMENT_FIELD_PATTERN, re.IGNORECASE)
_INSTRUMENT_FIELD = re.compile(INSTRUMENT_FIELD_PATTERN, re.IGNORECASE)
# WHICH INSTRUMENTS CAN FRAGMENT SO (user decision, 2026-10-29), as Interactive's fragmentation.METHOD_INSTRUMENTS
# holds it, and the tests hold the three copies (plan, gate, Interactive) identical. A file name's token counts only
# where the unit's instrument matches the method's capable families, or names a capable vendor and no model (a model is
# a word with a digit, or one of INSTRUMENT_MODEL_WORDS), or no instrument is recorded (UNRECORDED_INSTRUMENTS).
_TRIBRID = r"fusion|lumos|eclipse|ascend|tribrid"
_FTICR = r"ft\s*-?\s*icr|fticr|solarix|\bapex\b"
_ETD_CAPABLE = _TRIBRID + r"|\betd\b"
METHOD_INSTRUMENTS = {
    "EAD": {"capable": r"zeno\s*-?\s*tof|\b[78]600\b", "vendors": r"sciex|applied biosystems"},
    "OAD": {"capable": r"lcms\s*-?\s*90[35]0|\b90[35]0\b", "vendors": r"shimadzu"},
    "ETD": {"capable": _ETD_CAPABLE, "vendors": r"thermo|bruker|agilent"},
    "EThcD": {"capable": _ETD_CAPABLE, "vendors": r"thermo|bruker|agilent"},
    "ETciD": {"capable": _ETD_CAPABLE, "vendors": r"thermo|bruker|agilent"},
    "NETD": {"capable": _ETD_CAPABLE, "vendors": r"thermo|bruker|agilent"},
    "ECD": {"capable": _FTICR + r"|\bexd\b|\becd\b|6545\s*xt", "vendors": r"bruker|agilent"},
    "EDD": {"capable": _FTICR, "vendors": r"bruker"},
    "EID": {"capable": _FTICR + r"|\bexd\b", "vendors": r"bruker|agilent"},
    "UVPD": {"capable": _TRIBRID + r"|\buvpd\b", "vendors": r"thermo"},
    "IRMPD": {"capable": _FTICR + r"|ion\s*trap|\bltq\b|\blcq\b|amazon|esquire|\bhct\b|\bqtrap\b|\birmpd\b",
              "vendors": r"bruker|thermo"},
}
INSTRUMENT_MODEL_WORDS = (
    r"\d|exactive|orbitrap|tripletof|qtrap|synapt|xevo|vion|impact|maxis|timstof|compact|\bltq\b|\blcq\b|velos|"
    r"elite|fusion|lumos|eclipse|ascend|exploris|astral|zeno|solarix|\bapex\b|q-?tof|\btof\b|ion\s*trap|amazon|"
    r"esquire|\bhct\b|fticr|ft-icr"
)
UNRECORDED_INSTRUMENTS = ("", "unknown", "not available", "n/a", "na", "none", "-", "ms", "lc-ms", "lc/ms", "lcms",
                          "mass spectrometer", "mass spectrometry")


def instrument_can(method: str, instrument: Any) -> bool:
    """Whether a file name's method token is credible on this instrument (METHOD_INSTRUMENTS); True where none is
    recorded, or the method has no row."""
    text = " ".join(str(instrument or "").split())
    if text.casefold().strip(" .") in UNRECORDED_INSTRUMENTS:
        return True
    row = METHOD_INSTRUMENTS.get(method)
    if row is None or re.search(row["capable"], text, re.IGNORECASE):
        return True
    return bool(re.search(row["vendors"], text, re.IGNORECASE)) and not re.search(
        INSTRUMENT_MODEL_WORDS, text, re.IGNORECASE)

# A sample-attribute or evidence field that is the study's text, never the unit's (the study's keywords, title,
# description, abstract, summary, publication).
STUDY_TEXT_FIELD = re.compile(r"keyword|title|description|abstract|summary|publication", re.IGNORECASE)


def methods_named(text: object, words: bool = False) -> list[str]:
    """The non-CID/HCD methods a text names by a whole token (and, with `words`, by a spelled-out name), in order and
    once each; [] for none."""
    value = str(text or "")
    found: list[str] = []
    guids = [(item.start(), item.end()) for item in _GUID.finditer(value)]
    for match in _METHOD_TOKEN.finditer(value):
        if any(start <= match.start() < end for start, end in guids):
            continue
        run = next((item for item in _ALNUM_RUN.finditer(value) if item.start() <= match.start() < item.end()), None)
        if run is not None and _ALL_HEX.fullmatch(run.group(0)) and (
                len(run.group(0)) >= 8 or any(character.isdigit() for character in run.group(0))):
            continue
        name = _CANONICAL_METHOD[match.group(1).casefold()]
        if name not in found:
            found.append(name)
    if words:
        for match in _METHOD_WORDS.finditer(value):
            spelled = re.sub(r"[- ]+", " ", match.group(0).casefold())
            name = next(code for start, code in WORD_METHODS.items() if spelled.startswith(start))
            if name not in found:
                found.append(name)
    return found


def methods_in_file_name(path: object) -> list[str]:
    """methods_named over a path's base name (a vendor folder's own name)."""
    text = str(path or "").rstrip("\\/")
    return methods_named(re.split(r"[\\/]", text)[-1] if text else "")


def stated_methods(values: object) -> list[str]:
    """The non-CID/HCD methods a sample row states in a field that states the method (METHOD_STATEMENT_FIELD_PATTERN),
    an instrument field aside; [] for none."""
    found: list[str] = []
    for field, value in (values.items() if isinstance(values, dict) else []):
        if _INSTRUMENT_FIELD.search(str(field)) or not _METHOD_STATEMENT_FIELD.search(str(field)):
            continue
        for name in methods_named(value, words=True):
            if name not in found:
                found.append(name)
    return found


file_name_methods = methods_in_file_name
INSTRUMENT_FIELD = _INSTRUMENT_FIELD
METHOD_STATEMENT_FIELD = _METHOD_STATEMENT_FIELD


def study_shared_attributes(connection: sqlite3.Connection, study_id: str) -> set[tuple[str, str]]:
    """The (field, value) sample attributes every unit of a study of several units carries: the study's text copied
    into each unit's rows (MPST000010's keywords "CID, OAD, lipidomics, ..."), never one unit's. Read-only."""
    per_unit: dict[str, set[tuple[str, str]]] = {}
    for unit_id, field, value in connection.execute(
        "SELECT sm.unit_id, a.field_name, a.raw_value FROM sample_attribute a JOIN sample sm ON sm.sample_pk = a.sample_pk "
        "JOIN analysis_unit u ON u.unit_id = sm.unit_id WHERE u.study_id = ?", (str(study_id),),
    ):
        per_unit.setdefault(str(unit_id), set()).add((str(field), str(value)))
    units = connection.execute("SELECT COUNT(*) FROM analysis_unit WHERE study_id = ?", (str(study_id),)).fetchone()[0]
    if int(units or 0) < 2 or len(per_unit) < int(units):
        return set()
    return set.intersection(*per_unit.values())


def unit_evidence_rows(connection: sqlite3.Connection, unit_id: str) -> list[tuple[str, str, str]]:
    """The unit's analysis_unit_evidence rows (source, field, value). Read-only."""
    try:
        return [(str(source or ""), str(field or ""), str(value or "")) for source, field, value in connection.execute(
            "SELECT source, source_field, source_value FROM analysis_unit_evidence WHERE unit_id = ?", (str(unit_id),))]
    except sqlite3.Error:
        return []


def unread_fragmentation(problem: str) -> dict[str, Any]:
    """The reading of a unit whose Catalog record could not be read: never excluded for its fragmentation method."""
    return {"excluded": False, "evidence": "not_read", "signal": False, "methods": [], "named_files": [],
            "not_credible_files": 0, "instrument": "", "analysis_files": 0, "named_samples": 0, "samples": 0,
            "stated_samples": 0, "stated_files": 0, "sources": [],
            "detail": f"not read: the Catalog's record of the unit could not be read ({_clip(problem, 160)}), so it is "
                      "not excluded for its fragmentation method; Interactive's lease reads each file's name"}


def fragmentation_reading(
    record: Mapping[str, Any], evidence_rows: Iterable[tuple[str, str, str]] = (),
    study_shared: Iterable[tuple[str, str]] | Callable[[], Iterable[tuple[str, str]]] = (),
) -> dict[str, Any]:
    """Whether the unit is excluded for its fragmentation method, read from its own evidence (CID/HCD only, 2026-10-29).

    The unit's label and its analysis_unit_evidence values (`evidence_rows`, a study-text or instrument field aside)
    speak for the whole unit. A sample row speaks for its sample's files: a field that states the method
    (stated_methods: "Fragmentation method: OAD") explicitly, held to no instrument and never read as the study's
    text; any other field (a name: Extract Name "AA_EAD_A_1") only where the unit's instrument could fragment so
    (instrument_can) and the value is not one every unit of the study carries alike (`study_shared`,
    study_shared_attributes, read only where such a row names a method). A file's name speaks for that file, where the
    instrument could fragment so. The unit is excluded where its label or evidence names a method, or every sample
    row does, or every analysis file is named so or is a file of a row that states one. Where only some are, the unit
    is planned and `named_files` lists the files Interactive's lease keeps out: those named so, and those of rows that
    state the method (mapped by the input's sample_id, else by the row's raw_file name). A row that only names a
    method in a name, short of every row, is recorded and keeps nothing out. Returns {"excluded", "evidence"
    ("catalog"), "signal", "methods", "sources", "named_files", "not_credible_files", "instrument", "analysis_files",
    "named_samples", "stated_samples", "stated_files", "samples", "detail"}."""
    unit_sources: list[str] = []
    methods: list[str] = []

    def note(found: list[str]) -> None:
        for name in found:
            if name not in methods:
                methods.append(name)

    found = methods_named(record.get("label"), words=True)
    if found:
        note(found)
        unit_sources.append(f"label: {_clip(record.get('label'), 80)}")
    for _source, field, value in evidence_rows:
        if STUDY_TEXT_FIELD.search(field) or INSTRUMENT_FIELD.search(field):
            continue
        found = methods_named(value, words=True)
        if found:
            note(found)
            unit_sources.append(f"evidence {field}: {_clip(value, 80)}")
    instrument = str(record.get("instrument") or "")
    samples = [item for item in record.get("samples") or [] if isinstance(item, Mapping)]
    shared: set[tuple[str, str]] | None = None
    named_samples = 0
    stated_ids: set[str] = set()
    stated_names: set[str] = set()
    sample_sources: list[str] = []
    for sample in samples:
        attributes = sample.get("attributes") or {}
        stated = stated_methods(dict(attributes))
        hits = []
        for field, value in attributes.items():
            if INSTRUMENT_FIELD.search(str(field)):
                continue
            if METHOD_STATEMENT_FIELD.search(str(field)):
                # A statement of the method, read as stated_methods reads it (which maps the row's files), whatever
                # else its field's name says ("Fragmentation method description"): its methods are the unit's too.
                found = methods_named(value, words=True)
            elif STUDY_TEXT_FIELD.search(str(field)):
                continue
            else:
                # A name or an identifier, not a statement of the method: held to the instrument as a file name is,
                # and read as the study's text where every unit of the study carries it alike.
                found = [method for method in methods_named(value, words=True) if instrument_can(method, instrument)]
                if found:
                    if shared is None:
                        shared = set(study_shared() if callable(study_shared) else study_shared)
                    if (str(field), str(value)) in shared:
                        found = []
            if found:
                hits.append((str(field), str(value), found))
        if hits:
            named_samples += 1
            for field, value, found in hits:
                note(found)
                said = f"row {field}: {_clip(value, 80)}"
                if said not in sample_sources:
                    sample_sources.append(said)
        if stated:
            sample_id = str(sample.get("sample_id") or "").strip()
            if sample_id:
                stated_ids.add(sample_id)
            raw = PureWindowsPath(str(sample.get("raw_file") or "").rstrip("\\/")).name.casefold()
            if raw:
                stated_names.update({raw, PureWindowsPath(raw).stem})
    entries = [item for item in record.get("analysis_inputs") or [] if isinstance(item, Mapping)]
    if not entries:
        entries = [item for item in record.get("files") or []
                   if isinstance(item, Mapping) and str(item.get("role") or "") in ANALYSIS_ROLES]
    entries = [item for item in entries if str(item.get("path") or "").strip()]
    inputs = [str(item["path"]) for item in entries]

    def credible(item: str) -> list[str]:
        return [method for method in file_name_methods(item) if instrument_can(method, instrument)]

    def of_stated_row(entry: Mapping[str, Any]) -> bool:
        if str(entry.get("sample_id") or "").strip() in stated_ids:
            return True
        name = PureWindowsPath(str(entry.get("path") or "").rstrip("\\/")).name.casefold()
        return bool(name) and (name in stated_names or PureWindowsPath(name).stem in stated_names)

    name_files = [item for item in inputs if credible(item)]
    stated_files = [str(entry["path"]) for entry in entries if of_stated_row(entry)]
    named_files = list(dict.fromkeys([*name_files, *stated_files]))
    not_credible = [item for item in inputs if len(credible(item)) < len(file_name_methods(item))]
    for item in name_files:
        note(credible(item))
    every_sample = bool(samples) and named_samples == len(samples)
    every_file = bool(inputs) and len(named_files) == len(inputs)
    excluded = bool(unit_sources) or every_sample or every_file
    stated_count = sum(1 for sample in samples if stated_methods(dict(sample.get("attributes") or {})))
    parts = []
    if unit_sources:
        parts.append("the unit's own record names it (" + "; ".join(unit_sources[:3]) + ")")
    if named_samples:
        parts.append(f"{named_samples} of its {len(samples)} sample row(s) name it ("
                     + "; ".join(sample_sources[:2]) + ")")
    if name_files:
        parts.append(f"{len(name_files)} of its {len(inputs)} analysis file(s) are named so ("
                     + ", ".join(PureWindowsPath(item).name for item in name_files[:3])
                     + (", ..." if len(name_files) > 3 else "") + ")")
    detail = ""
    if methods:
        if excluded:
            tail = ". Every reference spectrum is CID/HCD-derived (user decision, 2026-10-29)"
        else:
            kept = []
            if name_files:
                kept.append(f"the {len(name_files)} file(s) named so")
            if stated_files:
                kept.append(f"the {len(stated_files)} file(s) of the {stated_count} row(s) that state the method")
            tail = (". Not the whole unit: " + (" and ".join(kept) + " are kept out by Interactive's lease, and the "
                                                "rest runs" if kept else "nothing is kept out"))
            if named_samples > stated_count:
                tail += (f"; {named_samples - stated_count} row(s) name it only in a name, which is recorded and keeps "
                         "nothing out")
        detail = f"{', '.join(methods)}: " + "; ".join(parts) + tail
    if not_credible:
        named_methods = sorted({method for item in not_credible for method in file_name_methods(item)})
        detail += ("; " if detail else "") + (
            f"{len(not_credible)} of its {len(inputs)} analysis file(s) are named {', '.join(named_methods)}, which "
            f"its instrument ({_clip(instrument, 60)}) could not perform: not credible on this instrument, recorded "
            "and not excluded")
    return {
        "excluded": excluded, "evidence": "catalog", "signal": bool(methods) or bool(not_credible), "methods": methods,
        "sources": unit_sources + sample_sources, "named_files": [] if excluded else named_files,
        "not_credible_files": len(not_credible), "instrument": instrument,
        "analysis_files": len(inputs), "named_samples": named_samples, "stated_samples": stated_count,
        "stated_files": 0 if excluded else len(stated_files), "samples": len(samples), "detail": detail,
    }


# ---- the profile ----------------------------------------------------------------------------------------

def library_references(value: Any) -> set[str]:
    if isinstance(value, str):
        return {value[len("library:"):]} if value.startswith("library:") else set()
    if isinstance(value, Mapping):
        return set().union(*(library_references(item) for item in value.values())) if value else set()
    if isinstance(value, (list, tuple)):
        return set().union(*(library_references(item) for item in value)) if value else set()
    return set()


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def profile_shape_problems(profile: Mapping[str, Any]) -> list[str]:
    """An ion mode's answers, or a workflow_overrides, that is present but not an object.

    The gate reads these only as objects (what it states and refuses about the RT corrections walks objects),
    but the runner does not: Runner.answers merges an ion mode's answers with dict(...) and then takes
    dict(answers.get("workflow_overrides") or {}). So a list of [key, value] pairs there would run settings the
    statement never names and no refusal sees, and a null (or any other non-object) for an ion mode's
    workflow_overrides would replace the answers' workflow_overrides for that mode's units, which would then run
    otherwise than stated. Neither has a meaning the gate states, so both are refused, null included.
    """
    problems = []
    answers = profile.get("answers") if isinstance(profile.get("answers"), Mapping) else {}
    by_mode = profile.get("by_ion_mode") if isinstance(profile.get("by_ion_mode"), Mapping) else {}
    places: list[tuple[str, Mapping[str, Any]]] = [("answers", answers)]
    for mode in sorted(by_mode, key=str):
        if isinstance(by_mode[mode], Mapping):
            places.append((f"by_ion_mode.{mode}", by_mode[mode]))
        else:
            problems.append(f"by_ion_mode.{mode} is {_clip(json.dumps(by_mode[mode], default=str))}: write an object")
    for where, settings in places:
        if "workflow_overrides" in settings and not isinstance(settings["workflow_overrides"], Mapping):
            value = _clip(json.dumps(settings["workflow_overrides"], default=str))
            problems.append(f"{where}.workflow_overrides is {value}, which the runner would apply as the gate "
                            "cannot read it: write an object, or leave it out")
    return problems


def profile_problems(profile: Mapping[str, Any] | None, library_names: Iterable[str]) -> list[str]:
    """Why a profile cannot be approved, or nothing.

    A profile holds the answers every unit's run shares: the library strategy, the annotation settings.
    It names libraries as "library:<file name>" and nothing by location, since it is part of the
    manifest a person approves and of the record copied into every unit's provenance.
    """
    if profile is None:
        return ["the manifest has no profile: plan again with --profile"]
    problems = []
    if profile.get("schema") != PROFILE_SCHEMA:
        problems.append(f"the profile's schema is not {PROFILE_SCHEMA}")
    if not isinstance(profile.get("answers") or {}, Mapping) or not isinstance(profile.get("by_ion_mode") or {}, Mapping):
        problems.append("the profile's answers and by_ion_mode are objects")
    unknown_modes = sorted(set(profile.get("by_ion_mode") or {}) - {"Positive", "Negative"})
    if unknown_modes:
        problems.append(f"by_ion_mode names {', '.join(unknown_modes)}; only Positive and Negative")
    problems.extend(profile_shape_problems(profile))
    for text in _strings(profile):
        if _ABSOLUTE.search(text):
            problems.append("the profile names a location; name libraries as library:<file name>")
            break
    missing = sorted(library_references(profile) - set(library_names))
    if missing:
        problems.append(f"the profile names libraries the plan did not pin: {', '.join(missing)}")
    problems.extend(template_path_problems(profile))
    problems.extend(msp_kind_problems(profile))
    return problems


# ---- the libraries the profile names, and how the pinned Interactive annotates with them --------------------

# The role a library is loaded in, by its suffix, as Interactive names it (sharing._role_of).
LIBRARY_ROLES = {".lbm": "lbm", ".lbm2": "lbm", ".msp": "msp", ".msp2": "msp"}
# The library strategy for which the pinned Interactive applies its tiered annotation profile (LBM, then a strict
# and a broad MSP tier: annotation_pipeline.tiered_lcms_annotation, from agent_workflow._apply_libraries).
TIERED_STRATEGY = "tiered_lipid_msp"
# The LBM score cutoffs, by the name the summary gives each and the state key Interactive's method writer reads.
LBM_CUTOFF_KEYS = (("weighted", "lbm_weighted_dot_product"), ("simple", "lbm_simple_dot_product"),
                   ("reverse", "lbm_reverse_dot_product"))
# Interactive's own LC-MS parameter template, used where neither the answers nor its settings name another.
DEFAULT_TEMPLATE = "msdial_console_param4lipidomics.txt"
# How the summary says whose a parameter template is (lcms_parameter_template).
TEMPLATE_WHOSE = {"interactive": ", Interactive's own", "answers": ", which the answers name",
                  "settings": ", which Interactive's settings name"}
# The settings of an MSP annotator row the manifest states and the authorization carries to the gate's LIB-2, by the
# key Interactive's annotation profile gives each (annotation_pipeline.tiered_lcms_annotation), besides its id, its
# library (by file name) and its library kind. Each is stated only where the profile's row gives it: of the tiered
# profile's rows, only the in-silico one gives suggestions (False, the author's decision of 2026-10-25).
MSP_ROW_SETTINGS = ("priority", "rt_tolerance", "ms1_tolerance", "ms2_tolerance", "weighted_dot_product_cutoff",
                    "simple_dot_product_cutoff", "reverse_dot_product_cutoff", "matched_peaks_percentage_cutoff",
                    "minimum_spectrum_match", "use_rt_scoring", "use_rt_filtering", "target_omics", "suggestions")
# Where an ion mode's answers name its acquired MSP and its in-silico (predicted) MSP, and the parameter by which the
# pinned Interactive's tiered profile takes the in-silico one (Interactive 0.5.48:
# annotation_pipeline.tiered_lcms_annotation(..., in_silico_path=...), the four-tier profile).
ACQUIRED_MSP_KEY, IN_SILICO_MSP_KEY = "msp_paths", "in_silico_msp_paths"
IN_SILICO_PARAMETER = "in_silico_path"
# The in-silico library's declared preprocessing, and the step Interactive refuses for a positive-mode run (the
# negative-mode records' +1.008 artefact; agent_workflow._in_silico_preprocessing_problems).
IN_SILICO_PREPROCESSING_KEY = "in_silico_msp_preprocessing"
NEGATIVE_ONLY_PREPROCESSING = "precursor_plus_1008_peak_removed"
# The library kinds the Console reads as an in-silico (predicted) MSP; any other, a blank one included, is acquired.
PREDICTED_LIBRARY_KINDS = frozenset({"predicted", "insilico", "computed", "generated", "predictedmsp"})
# What an ion mode's annotation contract holds (annotation_contract): what the gate's LIB-2 holds the method to.
ANNOTATION_CONTRACT_KEYS = ("profile_id", "lbm", "lbm_cutoffs", "lbm_priority", "msp_rows")
# The parts of a tiered ion mode's contract that LIB-2 compares only where they are stated, so the plan must have read
# them (annotation_problems, review 3), with the words the refusal gives each.
CONTRACT_PART_WORDS = (("profile_id", "its annotation profile"), ("lbm_cutoffs", "its LBM cutoffs"),
                       ("msp_rows", "its MSP annotator rows"))
# The libraries the probe of the tiered strategy names (tiered_lbm_from_answers); none of them exists or is read.
PROBE_LBM, PROBE_OFFICIAL_LBM, PROBE_MSP = ("campaign-plan-probe.lbm2", "campaign-plan-probe-official.lbm2",
                                            "campaign-plan-probe.msp")


def contract_part_unread(key: str, value: Any) -> bool:
    """Whether a part of an ion mode's contract was not read: no profile id, LBM cutoffs that are not all three
    stated, or no MSP rows (an empty list states that there are none)."""
    if key == "lbm_cutoffs":
        return not isinstance(value, Mapping) or any(value.get(name) is None for name, _state in LBM_CUTOFF_KEYS)
    if key == "msp_rows":
        return not isinstance(value, list)
    return not value


def library_role(name: str) -> str:
    return LIBRARY_ROLES.get(Path(str(name)).suffix.casefold(), "text")


def library_kind(value: Any) -> str:
    """An MSP's library kind as the Console reads it: predicted for an in-silico library, else acquired."""
    return "predicted" if str(value or "").strip().casefold() in PREDICTED_LIBRARY_KINDS else "acquired"


def ion_mode_answers(profile: Mapping[str, Any] | None, mode: str) -> dict[str, Any]:
    """The profile's answers for a unit of one ion mode, merged as Runner.answers merges them. The answer seed
    Interactive gives each unit, which it merges first, names no library."""
    from .machine import _merge

    profile = profile or {}
    answers = profile.get("answers") if isinstance(profile.get("answers"), Mapping) else {}
    by_mode = profile.get("by_ion_mode") if isinstance(profile.get("by_ion_mode"), Mapping) else {}
    extra = by_mode.get(mode) if isinstance(by_mode.get(mode), Mapping) else {}
    return _merge(dict(answers), dict(extra))


def library_ion_modes(profile: Mapping[str, Any] | None) -> dict[str, list[str]]:
    """Each library the profile names, with the ion modes whose units are given it (none for one named only outside
    the answers a unit is given)."""
    modes: dict[str, list[str]] = {name: [] for name in sorted(library_references(profile))}
    for mode in ION_MODES:
        for name in sorted(library_references(ion_mode_answers(profile, mode))):
            modes.setdefault(name, []).append(mode)
    return modes


def split_libraries(profile: Mapping[str, Any] | None, names: Iterable[str]) -> tuple[list[str], list[str]]:
    """The resource map's libraries the plan pins, which are the ones the profile names as library:<file name>, and
    the ones it leaves unpinned. Pinning every mapped library would approve, with the rest, a library no unit is to
    load, such as the official LBM2 the profile replaced while the map still locates it."""
    named = library_references(profile)
    names = sorted({str(name) for name in names})
    return [name for name in names if name in named], [name for name in names if name not in named]


def msp_library_kinds(profile: Mapping[str, Any] | None) -> dict[str, set[str]]:
    """The library kind each MSP the profile names is searched as, by file name: predicted where an ion mode's answers
    name it in libraries.in_silico_msp_paths (the in-silico tier), acquired where they name it in libraries.msp_paths.
    A name given both has both (msp_kind_problems)."""
    kinds: dict[str, set[str]] = {}
    for mode in ION_MODES:
        libraries = ion_mode_answers(profile, mode).get("libraries")
        libraries = libraries if isinstance(libraries, Mapping) else {}
        for key, kind in ((ACQUIRED_MSP_KEY, "acquired"), (IN_SILICO_MSP_KEY, "predicted")):
            for name in library_references(libraries.get(key)):
                kinds.setdefault(name, set()).add(kind)
    return kinds


def msp_kind_problems(profile: Mapping[str, Any] | None) -> list[str]:
    """An MSP the profile names both as an acquired library and as an in-silico one, for one ion mode (which
    Interactive's _in_silico_library_problems refuses too) or one each, since its pin can state one kind only; and an
    MSP named other than as library:<file name>."""
    both = sorted(name for name, kinds in msp_library_kinds(profile).items() if len(kinds) > 1)
    problems = [f"the profile names {name} both in libraries.{ACQUIRED_MSP_KEY} (acquired) and in "
                f"libraries.{IN_SILICO_MSP_KEY} (in-silico): name each MSP in one of them" for name in both]
    # An MSP named otherwise than as library:<file name> is neither pinned nor stated: the plan stated the three-tier
    # contract for an in-silico MSP named bare, while Interactive searched it as the fourth tier (review 1).
    for mode in ION_MODES:
        libraries = ion_mode_answers(profile, mode).get("libraries")
        libraries = libraries if isinstance(libraries, Mapping) else {}
        for key in (ACQUIRED_MSP_KEY, IN_SILICO_MSP_KEY):
            value = libraries.get(key)
            items = value if isinstance(value, (list, tuple)) else [value]
            if any(item not in (None, "") and _one_library(item) is None for item in items):
                problems.append(f"the answers of {mode} units name libraries.{key} other than as library:<file name>, "
                                "which the plan can neither pin nor state: name each as library:<file name>")
    return list(dict.fromkeys(problems))


def library_pins(identities: Iterable[Mapping[str, Any]], profile: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """The pinned libraries' identities, each with the role it is loaded in and the ion modes whose units load it,
    which the authorization carries to each unit for the gate's LIB-2; an MSP the profile names as an acquired or an
    in-silico library also with that library kind (msp_library_kinds), so LIB-2 and the run records hold an in-silico
    library to being searched as predicted (2026-10-28)."""
    modes = library_ion_modes(profile)
    kinds = msp_library_kinds(profile)
    pins = []
    for item in identities:
        pin = {**dict(item), "role": library_role(item["name"]), "ion_modes": list(modes.get(item["name"], []))}
        kind = kinds.get(item["name"]) or set()
        if pin["role"] == "msp" and len(kind) == 1:
            pin["library_kind"] = next(iter(kind))
        pins.append(pin)
    return pins


def lcms_parameter_template(agent_workflow: Any, answer: Any = None) -> tuple[Path, str]:
    """The LC-MS parameter template the pinned Interactive's _workflow takes, and whose it is ("answers", "settings" or
    "interactive"): the answers' template_path, else the one its settings name now (load_user_settings), else its
    own; a path naming no file falls back to its own, as _existing_path does. `answer` is a location: a profile names
    its template as library:<file name>, which template_location resolves as Runner.answers does. The plan reads the
    template's LBM cutoffs from it. The pins hold the one a unit whose answers name none takes by its sha256
    (ports.PinReader.template), and one the answers name as a library, so each is held where it is read (review 3:
    the template pin held the settings' one for a profile whose answers named another)."""
    settings = agent_workflow.load_user_settings()
    default = Path(agent_workflow.RESOURCES) / DEFAULT_TEMPLATE
    template = agent_workflow._existing_path(answer or settings.get("template_path"), default)
    return template, ("interactive" if template == default.resolve() else "answers" if answer else "settings")


def _one_library(value: Any) -> str | None:
    """The file name a value names as library:<file name>, where it is exactly one such reference."""
    names = library_references(value)
    return next(iter(names)) if isinstance(value, str) and len(names) == 1 else None


def template_location(value: Any, library_paths: Mapping[str, str] | None) -> str | None:
    """Where the parameter template an ion mode's answers name as library:<file name> is on this machine, from the
    resource map, as Runner.answers resolves it before Interactive reads it; None for any other value, or a name the
    map does not locate. Read unresolved, "library:x.txt" names no file, and the plan stated Interactive's own
    template's cutoffs under the answers' name while the run read the library's (review 3)."""
    name = _one_library(value)
    location = (library_paths or {}).get(name) if name else None
    return str(location) if location else None


def answered_templates(profile: Mapping[str, Any] | None) -> dict[str, Any]:
    """The template_path each ion mode's answers give, for the modes whose answers give one."""
    found = {mode: ion_mode_answers(profile, mode).get("template_path") for mode in ION_MODES}
    return {mode: value for mode, value in found.items() if value not in (None, "")}


def template_path_problems(profile: Mapping[str, Any] | None) -> list[str]:
    """An ion mode whose answers name a parameter template other than as library:<file name>. No pin holds such a
    template, and a relative path resolves against the backend's working directory, so the plan could neither read
    its cutoffs as the run does nor see it change (review 3)."""
    modes = [mode for mode, value in answered_templates(profile).items() if _one_library(value) is None]
    if not modes:
        return []
    return [f"the answers of {' and '.join(modes)} units name a parameter template (template_path) other than as "
            "library:<file name>, which no pin holds: name it as library:<file name>, which the plan pins as a "
            "library, or leave it out"]


def interactive_annotation() -> dict[str, Any]:
    """What the Interactive on the path (the plan's pinned one) does in annotation, read from its code, never
    restated here: its tiered annotation profile (tiered), the LBM score cutoffs it writes into the method where the
    profile sets none (lbm_cutoffs) and where they come from. An Interactive with agent_workflow.LBM_TEMPLATE_CUTOFFS
    carries the parameter template's cutoffs into the method; one without wrote its method writer's defaults
    (workflow.LBM_DOT_PRODUCT_CUTOFFS) over them. The template is the one Interactive's _workflow takes: the answers'
    template_path, else its settings', else its own. lbm_cutoffs are those of a unit whose answers name none, and
    template_cutoffs gives them for one whose answers name one (review of 2026-10-25: the plan read the settings'
    alone). tiered_lbm_from_answers says whether its tiered_lipid_msp strategy loads the LBM the answers name
    (tiered_lbm_from_answers()). retention_time_use is how its _workflow applies the answers' retention-time use to
    the annotator rows right after the library strategy (agent_workflow._apply_retention_time_use): it rewrites each
    MSP row's RT use and tolerance, which the tiered profile alone does not set (review 2). What its code does not
    have is None, and problems says why."""
    found: dict[str, Any] = {"tiered": None, "lbm_cutoffs": None, "lbm_cutoffs_source": "", "template_cutoffs": None,
                             "tiered_lbm_from_answers": None, "retention_time_use": None, "problems": []}
    try:
        from msdial_app import workflow
    except Exception as error:  # noqa: BLE001 - not read, so not stated; the summary says so
        found["problems"].append(f"msdial_app.workflow could not be imported ({type(error).__name__})")
        return found
    defaults = getattr(workflow, "LBM_DOT_PRODUCT_CUTOFFS", None)
    if isinstance(defaults, Mapping) and all(key in defaults for key, _state in LBM_CUTOFF_KEYS):
        found["lbm_cutoffs"] = {key: defaults[key] for key, _state in LBM_CUTOFF_KEYS}
        found["lbm_cutoffs_source"] = "Interactive's method writer (workflow.LBM_DOT_PRODUCT_CUTOFFS)"
    try:
        from msdial_app import agent_workflow

        carried = getattr(agent_workflow, "LBM_TEMPLATE_CUTOFFS", None)
        if isinstance(carried, Mapping):

            def template_cutoffs(answer: Any) -> tuple[dict[str, Any] | None, str]:
                # As agent_workflow._workflow takes an LC-MS template: the answers', else the settings', else its own.
                template, whose = lcms_parameter_template(agent_workflow, answer)
                lbm = workflow.load_parameter_template(template).get("lbm_annotator") or {}
                if not all(carried.get(state) in lbm for _key, state in LBM_CUTOFF_KEYS):
                    return None, ""
                return ({key: lbm[carried[state]] for key, state in LBM_CUTOFF_KEYS},
                        f"the parameter template {template.name}{TEMPLATE_WHOSE[whose]}")

            cutoffs, source = template_cutoffs(None)
            if cutoffs is not None:
                found["lbm_cutoffs"], found["lbm_cutoffs_source"] = cutoffs, source
            found["template_cutoffs"] = template_cutoffs
    except Exception as error:  # noqa: BLE001
        found["problems"].append(f"the parameter template's LBM cutoffs could not be read ({type(error).__name__})")
    try:
        from msdial_app.annotation_pipeline import tiered_lcms_annotation

        found["tiered"] = tiered_lcms_annotation
    except Exception as error:  # noqa: BLE001
        found["problems"].append(f"msdial_app.annotation_pipeline could not be imported ({type(error).__name__})")
    try:
        from msdial_app import agent_workflow

        found["tiered_lbm_from_answers"] = tiered_lbm_from_answers(agent_workflow)
    except Exception as error:  # noqa: BLE001
        found["problems"].append(f"whether its {TIERED_STRATEGY} strategy loads the LBM the answers name could not be "
                                 f"read ({type(error).__name__})")
    try:
        from msdial_app import agent_workflow

        if callable(getattr(agent_workflow, "_apply_retention_time_use", None)):
            found["retention_time_use"] = agent_workflow._apply_retention_time_use
    except Exception as error:  # noqa: BLE001
        found["problems"].append(f"how its workflow applies the answers' retention-time use could not be read "
                                 f"({type(error).__name__})")
    return found


def tiered_lbm_from_answers(agent_workflow: Any) -> bool:
    """Whether the pinned Interactive's tiered_lipid_msp strategy loads the LBM its answers name (libraries.lbm_path).

    Every Interactive before the fix of 2026-10-24 (0.5.47) loaded its library catalog's official LBM in its place,
    while the answers, and every record the runner built from them, named the profile's: the 15 MB-POST preflight
    units ran so, and the plan approved them as the profile's (review of 2026-10-25). The strategy is applied as
    agent_workflow._apply_libraries applies it, to answers naming a probe LBM2 and MSP, with the catalog it would
    consult standing in for one whose official LBM is a third probe name, and the LBM it loads is read back. None of
    the three exists, and nothing is read or written: the fixed strategy records an LBM2 it cannot find by name."""
    state: dict[str, Any] = {"library_provenance": []}
    answers = {"library_strategy": TIERED_STRATEGY, "libraries": {"lbm_path": PROBE_LBM, "msp_paths": [PROBE_MSP]}}
    official = {"id": "lipidomics", "kind": "lbm", "local_path": PROBE_OFFICIAL_LBM, "record_id": "probe",
                "record_url": "", "doi": "", "license": "", "downloaded": True}
    catalog = getattr(agent_workflow, "catalog_status", None)
    if catalog is not None:
        agent_workflow.catalog_status = lambda: [dict(official)]
    try:
        agent_workflow._apply_libraries(state, {}, answers)
    finally:
        if catalog is not None:
            agent_workflow.catalog_status = catalog
    return Path(str(state.get("lbm_path") or "")).name == PROBE_LBM


def msp_row_contract(row: Mapping[str, Any]) -> dict[str, Any]:
    """One MSP annotator row of Interactive's annotation profile as the approval states it: its id, its library by file
    name (never a location), the settings LIB-2 compares (MSP_ROW_SETTINGS) and its library kind as the Console reads
    it."""
    contract = {"annotator_id": str(row.get("annotator_id") or ""),
                "library": PureWindowsPath(str(row.get("msp_file_path") or "").replace("/", "\\")).name}
    contract.update({key: row[key] for key in MSP_ROW_SETTINGS if key in row})
    contract["library_kind"] = library_kind(row.get("library_kind"))
    return contract


class RetentionTimeUseUnread(Exception):
    """The answers give a retention-time use, and how the pinned Interactive applies it to the MSP rows could not be
    read: annotation_record states no rows then, and says why."""


def msp_rows_as_run(rows: Iterable[Any], answers: Mapping[str, Any], retention_time_use: Any) -> list[dict[str, Any]]:
    """The tiered profile's MSP rows as the pinned Interactive's _workflow leaves them, as the approval states each
    (msp_row_contract). _workflow applies the answers' retention-time use (use_retention_time_for_annotation and
    retention_time_tolerance) right after the library strategy (agent_workflow._apply_retention_time_use), and from
    Interactive 0.5.45 that rewrites every MSP row's RT scoring and filtering and, given a tolerance, its RT tolerance.
    Read from tiered_lcms_annotation alone, the contract stated the profile's False/False and 0.5 while the run wrote
    True/True and the answers' tolerance, so LIB-2 would have failed every unit of a profile that answers true (review
    2). The pinned Interactive's own function is applied to copies of the rows, so its code decides, never a
    restatement here. Answers that give no retention-time use need nothing applied; ones that give one when the
    function cannot be read, or cannot be applied, raise RetentionTimeUseUnread."""
    state: dict[str, Any] = {"msp_annotators": [copy.deepcopy(dict(row)) for row in rows if isinstance(row, Mapping)],
                             "text_annotators": []}
    if answers.get("use_retention_time_for_annotation") is not None:
        if not callable(retention_time_use):
            raise RetentionTimeUseUnread("how the pinned Interactive applies the answers' retention-time use to the MSP "
                                         "rows could not be read, so the rows are not stated")
        try:
            retention_time_use(state, copy.deepcopy(dict(answers)))
        except Exception as error:  # noqa: BLE001 - Interactive's _workflow would raise on the same answers
            raise RetentionTimeUseUnread(f"the answers' retention-time use could not be applied to the MSP rows as the "
                                         f"pinned Interactive applies it ({type(error).__name__}), so the rows are not "
                                         "stated") from error
    return [msp_row_contract(row) for row in state["msp_annotators"]]


def _msp_row_words(row: Mapping[str, Any]) -> str:
    def value(key: str) -> str:
        return str(row.get(key, "?"))

    return (f"{row['annotator_id']} ({row['library']}; priority {value('priority')}; MS1/MS2 tolerance "
            f"{value('ms1_tolerance')}/{value('ms2_tolerance')}; weighted/simple/reverse "
            f"{value('weighted_dot_product_cutoff')}/{value('simple_dot_product_cutoff')}/"
            f"{value('reverse_dot_product_cutoff')}; matched peaks {value('matched_peaks_percentage_cutoff')}, at least "
            f"{value('minimum_spectrum_match')}; RT scoring/filtering {value('use_rt_scoring')}/{value('use_rt_filtering')}"
            f" within {value('rt_tolerance')} min; target omics {value('target_omics')}; {row['library_kind']}"
            + (f"; suggestions {value('suggestions')}" if "suggestions" in row else "") + ")")


def name_polarity(name: str) -> str:
    """The ion mode a library's file name states by a "pos"/"positive" or "neg"/"negative" token, or "", as
    Interactive's agent_workflow._name_polarity reads it."""
    tokens = {token for token in re.split(r"[_\-.\s]+", str(name).casefold()) if token}
    positive, negative = bool(tokens & {"pos", "positive"}), bool(tokens & {"neg", "negative"})
    return "Positive" if positive and not negative else "Negative" if negative and not positive else ""


def in_silico_preprocessing_steps() -> "set[str] | None":
    """The preprocessing steps the pinned Interactive's Materials and Methods can state
    (annotation_pipeline.IN_SILICO_PREPROCESSING_STEPS), or None where it has none to read."""
    try:
        from msdial_app.annotation_pipeline import IN_SILICO_PREPROCESSING_STEPS
    except Exception:  # noqa: BLE001 - an Interactive without the in-silico tier; its refusal is said elsewhere
        return None
    return {str(step) for step in IN_SILICO_PREPROCESSING_STEPS}


def tiered_takes_in_silico(tiered: Any) -> bool | None:
    """Whether the pinned Interactive's tiered profile takes an in-silico MSP (its in_silico_path parameter,
    Interactive 0.5.48); None where its signature cannot be read. One without it builds the three-tier profile
    whatever the answers name, and its _apply_libraries ignores libraries.in_silico_msp_paths."""
    try:
        return IN_SILICO_PARAMETER in inspect.signature(tiered).parameters
    except (TypeError, ValueError):
        return None


def _named(value: Any) -> str:
    """The libraries a value names as library:<file name>, as one text."""
    return ", ".join(sorted(library_references(value)))


def annotation_record(
    profile: Mapping[str, Any] | None,
    pinned: Iterable[Mapping[str, Any]],
    not_pinned: Iterable[str],
    interactive: Any = DETECT,
    library_paths: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """What the manifest states of its libraries and their annotation, words included, so the digest a person
    approves covers them: the libraries the plan pinned (the profile's) and the resource map's others, left unpinned;
    and for a unit of each ion mode its library strategy, the annotation profile the pinned Interactive applies for
    it, its LBM and the LBM score cutoffs that Interactive writes into the method (interactive_annotation). The
    cutoffs a profile's workflow_overrides set are its own, over those of the template the unit takes; a template_path
    the answers name (library:<file name>) is read where the resource map (`library_paths`, read here and stated
    nowhere) locates it, as Interactive reads it once Runner.answers resolves it (review 3). `interactive` is
    interactive_annotation(), or DETECT to read it.

    Each ion mode's item is also the annotation contract the authorization carries to the gate's LIB-2
    (annotation_contract, review of 2026-10-25): the profile id, the LBM, its cutoffs and its priority, and each MSP
    annotator row the tiered profile sets, with the answers' retention-time use applied as the pinned Interactive's
    workflow applies it (msp_rows_as_run), so a method that drifts from what was approved, as the 0.15/0.15/0.3 LBM
    cutoffs of 13 preflight units did from 0.1/0.1/0.1, stops the run. A tiered strategy given an LBM in libraries
    also says whether the pinned Interactive loads it (lbm_from_profile, tiered_lbm_from_answers): one that loads its
    official LBM in its place, or cannot be probed, is not approvable (annotation_problems). So is a strategy that
    loads a library the profile does not name (unnamed_library): the official strategy, and the tiered one given no
    libraries.lbm_path, which loads its catalog's official LBM; the plan pins only what the profile names, so LIB-2
    would stop every unit (review 2).

    An in-silico MSP the answers name (libraries.in_silico_msp_paths, the fourth tier) is passed to the pinned
    Interactive's tiered profile as its _apply_libraries passes it (in_silico_path), so the contract is the four-tier
    profile it writes: the in-silico row predicted, with suggestions false (2026-10-28: the plan stated the three-tier
    profile, and LIB-2 failed every four-tier unit). Where that Interactive's tiered profile takes no in-silico MSP, no
    contract is stated and the plan is refused (in_silico_unsupported, annotation_problems)."""
    found = interactive_annotation() if interactive is DETECT else dict(interactive)
    problems = list(found.get("problems") or [])
    pinned = [dict(item) for item in pinned]
    not_pinned = sorted(str(item) for item in not_pinned)
    lines = []
    if pinned:
        lines.append("  libraries pinned, the ones the profile names: " + ", ".join(
            f"{item['name']} ({item.get('role') or library_role(item['name'])}"
            + (", in-silico (predicted)" if item.get("library_kind") == "predicted" else "")
            + (f"; {', '.join(item['ion_modes'])}" if item.get("ion_modes") else "") + ")" for item in pinned))
    else:
        lines.append("  libraries pinned: none")
    lines.append("  libraries in the resource map left unpinned, since the profile names none of them: "
                 + (", ".join(not_pinned) if not_pinned else "none"))
    by_mode: dict[str, dict[str, Any]] = {}
    if profile is None:
        lines.append("  annotation: the manifest has no profile")
    for mode in ION_MODES if profile is not None else ():
        answers = ion_mode_answers(profile, mode)
        libraries = answers.get("libraries") if isinstance(answers.get("libraries"), Mapping) else {}
        overrides = answers.get("workflow_overrides") if isinstance(answers.get("workflow_overrides"), Mapping) else {}
        strategy = str(answers.get("library_strategy") or "")
        lbm = _named(libraries.get("lbm_path")) or _named(overrides.get("lbm_path"))
        item: dict[str, Any] = {"library_strategy": strategy or None, "lbm": lbm or None, "profile_id": None,
                                "lbm_cutoffs": None, "lbm_cutoffs_source": "", "lbm_priority": None, "msp_rows": None}
        tiered = found.get("tiered")
        rows: list[dict[str, Any]] = []
        rt_answered = answers.get("use_retention_time_for_annotation") is not None
        # The in-silico MSP the answers name for the fourth tier (2026-10-28: the plan stated the three-tier contract
        # for a profile naming one, and LIB-2 failed every four-tier unit after its download and diagnostic).
        in_silico = sorted(library_references(libraries.get(IN_SILICO_MSP_KEY)))
        if in_silico:
            item["in_silico_libraries"] = in_silico
        # What Interactive's _in_silico_library_problems counts and reads without the file (review 2): its entries,
        # duplicates included, and the preprocessing steps the answers declare.
        entries = libraries.get(IN_SILICO_MSP_KEY)
        entries = [entry for entry in (entries if isinstance(entries, (list, tuple)) else [entries])
                   if entry not in (None, "")]
        if len(entries) > 1:
            item["in_silico_entries"] = len(entries)
        steps = libraries.get(IN_SILICO_PREPROCESSING_KEY)
        steps = [str(step) for step in (steps if isinstance(steps, (list, tuple)) else [steps]) if step not in (None, "")]
        if steps:
            item["in_silico_preprocessing"] = steps
        takes_in_silico = tiered_takes_in_silico(tiered) if callable(tiered) else None
        if strategy == TIERED_STRATEGY and callable(tiered) and in_silico and takes_in_silico is not True:
            # An Interactive whose tiered profile takes no in-silico MSP runs three tiers: no contract is stated, and
            # the plan is refused (annotation_problems), never approved as the three-tier contract.
            item["in_silico_unsupported"] = (
                f"its tiered profile (annotation_pipeline.tiered_lcms_annotation) takes no in-silico MSP (no "
                f"{IN_SILICO_PARAMETER}), so it would run three tiers" if takes_in_silico is False else
                "whether its tiered profile takes an in-silico MSP could not be read")
        elif strategy == TIERED_STRATEGY and callable(tiered):
            msp = sorted(library_references(libraries.get(ACQUIRED_MSP_KEY)))
            try:
                # As agent_workflow._apply_libraries calls it: the first in-silico MSP, by keyword.
                annotation = (tiered(lbm, msp[0] if msp else "", **{IN_SILICO_PARAMETER: in_silico[0]}) if in_silico
                              else tiered(lbm, msp[0] if msp else ""))
                item["profile_id"] = str(annotation.get("profile_id") or "") or None
                lbm_annotator = annotation.get("lbm_annotator")
                item["lbm_priority"] = lbm_annotator.get("priority") if isinstance(lbm_annotator, Mapping) else None
                if isinstance(annotation.get("msp_annotators"), list):
                    rows = msp_rows_as_run(annotation["msp_annotators"], answers, found.get("retention_time_use"))
                    item["msp_rows"] = rows
            except RetentionTimeUseUnread as error:
                # Rows the answers' RT use would rewrite unseen are not stated, so LIB-2 holds the method to none.
                problems.append(str(error))
            except Exception as error:  # noqa: BLE001 - not read, so not stated; the summary says so
                problems.append(f"the tiered annotation profile could not be read ({type(error).__name__})")
        if strategy == TIERED_STRATEGY and _named(libraries.get("lbm_path")):
            item["lbm_from_profile"] = found.get("tiered_lbm_from_answers")
        # A library the strategy loads that the profile does not name, which the plan cannot pin (split_libraries):
        # LIB-2 would stop every unit on it, after its download and diagnostic (review 2).
        if strategy == "official":
            item["unnamed_library"] = "its library catalog's official library (library strategy official)"
        elif strategy == TIERED_STRATEGY and not _named(libraries.get("lbm_path")):
            item["unnamed_library"] = (f"its library catalog's official LBM (the {TIERED_STRATEGY} strategy, given no "
                                       "libraries.lbm_path)")
        stated = {key: overrides[state] for key, state in LBM_CUTOFF_KEYS if state in overrides}
        template = answers.get("template_path")
        # The cutoffs of the template this unit takes: the settings' or Interactive's own (found["lbm_cutoffs"]), or
        # the one its answers name, which Interactive takes over its settings' (agent_workflow._workflow). One that
        # carries no template's cutoffs writes its method writer's whatever the template (found["lbm_cutoffs"]).
        base = dict(found["lbm_cutoffs"]) if found.get("lbm_cutoffs") else None
        base_source = str(found.get("lbm_cutoffs_source") or "")
        if template and callable(found.get("template_cutoffs")):
            base, base_source = None, ""
            location = template_location(template, library_paths)
            if location is None:
                named = _named(template) or "not as library:<file name>"
                problems.append(f"the parameter template the answers name ({named}) is not one the resource map "
                                "locates, so its LBM cutoffs were not read")
            else:
                try:
                    cutoffs, source = found["template_cutoffs"](location)
                except Exception as error:  # noqa: BLE001 - not read, so not stated; the summary says so
                    cutoffs, source = None, ""
                    problems.append(f"the LBM cutoffs of the template the answers name could not be read "
                                    f"({type(error).__name__})")
                if cutoffs:
                    base, base_source = dict(cutoffs), source
        if stated:
            # Interactive applies the overrides over the template the unit takes, so the others are that template's
            # (review 3: they were the settings' template's, whatever the answers named).
            item["lbm_cutoffs"] = {key: stated.get(key, (base or {}).get(key)) for key, _state in LBM_CUTOFF_KEYS}
            item["lbm_cutoffs_source"] = (f"the profile's workflow_overrides ({', '.join(sorted(stated))})"
                                          + (f", the others from {base_source}" if len(stated) < len(LBM_CUTOFF_KEYS)
                                             and base_source else ""))
        elif base:
            item["lbm_cutoffs"], item["lbm_cutoffs_source"] = base, base_source
        by_mode[mode] = item
        cutoffs = item["lbm_cutoffs"]
        loads = ""
        if "lbm_from_profile" in item and item["lbm_from_profile"] is False:
            loads = (", WHICH THE PINNED INTERACTIVE DOES NOT LOAD: its tiered_lipid_msp strategy loads its library "
                     "catalog's official LBM in its place")
        elif "lbm_from_profile" in item and item["lbm_from_profile"] is not True:
            loads = (", which the pinned Interactive may not load: whether its tiered_lipid_msp strategy loads the LBM "
                     "the answers name could not be read")
        if item.get("unnamed_library"):
            loads += (f", and the pinned Interactive loads {item['unnamed_library']}, WHICH THE PLAN DOES NOT PIN: it "
                      "pins only the libraries the profile names")
        if in_silico:
            loads += f"; the profile's in-silico MSP {', '.join(in_silico)}"
            if item.get("in_silico_unsupported"):
                loads += (", WHICH THE PINNED INTERACTIVE DOES NOT SEARCH: " if takes_in_silico is False else
                          ", which the pinned Interactive may not search: ") + item["in_silico_unsupported"]
            elif strategy != TIERED_STRATEGY:
                loads += f", WHICH ONLY THE {TIERED_STRATEGY} STRATEGY SEARCHES"
        lines.append(
            f"  annotation of {mode} units: library strategy {strategy or 'not stated'}; annotation profile "
            + (f"{item['profile_id']} (the pinned Interactive's annotation_pipeline)" if item["profile_id"] else
               "none" + (f" (library strategy {strategy})" if strategy else ""))
            + f"; the profile's LBM {lbm or 'none'}{loads}; LBM cutoffs weighted/simple/reverse "
            + ("/".join(str(cutoffs.get(key)) for key, _state in LBM_CUTOFF_KEYS) + f" from {item['lbm_cutoffs_source']}"
               if cutoffs else "not readable from the pinned Interactive's code")
            + (f"; LBM priority {item['lbm_priority']}" if item["lbm_priority"] is not None else "")
        )
        if rows:
            lines.append(f"    MSP annotators of {mode} units, as that profile sets them"
                         + (", with the answers' retention-time use applied as the pinned Interactive's workflow "
                            "applies it" if rt_answered else "") + ": "
                         + "; ".join(_msp_row_words(row) for row in rows))
    if problems:
        lines.append("  not read from the pinned Interactive: " + "; ".join(dict.fromkeys(problems)))
    return {"libraries_not_pinned": not_pinned, "by_ion_mode": by_mode, "statement": lines}


def annotation_problems(manifest: Mapping[str, Any]) -> list[str]:
    """Why the manifest's units would not annotate with the libraries its profile names: the pinned Interactive's
    tiered_lipid_msp strategy loads its library catalog's official LBM in place of the profile's, or whether it does
    could not be read (review of 2026-10-25); or the strategy loads a library the profile does not name, which the
    plan does not pin (unnamed_library, review 2). Approved, every unit would download and run its diagnostic before
    LIB-2 stopped it, and then fail. Every ion mode is read, whatever the units' Catalog ion modes: a unit runs in the
    mode its raw data give (a Mixed split's part, a header that overrides the declaration), and takes that mode's
    answers (review 3). A tiered ion mode whose contract the plan could not read in full is refused too: LIB-2
    compares only what the contract states, so cutoff, priority or MSP-row drift would pass it unseen (review 3).
    So is an in-silico MSP (libraries.in_silico_msp_paths) the pinned Interactive's tiered profile cannot be shown to
    search (no in_silico_path, Interactive before 0.5.48): it would run three tiers while the answers and pins name
    the fourth, and the plan stated the three-tier contract until 2026-10-28; or one named for another strategy, or
    more than one for an ion mode, which Interactive's own plan refuses.
    A manifest planned before the plan stated these says nothing either way."""
    annotation = manifest.get("annotation") if isinstance(manifest.get("annotation"), Mapping) else {}
    by_mode = annotation.get("by_ion_mode") if isinstance(annotation.get("by_ion_mode"), Mapping) else {}
    problems = []
    for mode in sorted(by_mode, key=str):
        item = by_mode[mode]
        if not isinstance(item, Mapping):
            continue
        if item.get("unnamed_library"):
            # The official strategy loads its catalog's library whatever the profile names (annotation_record).
            remedy = (f"use library strategy {TIERED_STRATEGY} with the LBM2 named as libraries.lbm_path, as "
                      "library:<file name>, since the official strategy loads its catalog's library whatever the "
                      "profile names" if item.get("library_strategy") == "official" else
                      "name the library in the profile as library:<file name> (the LBM2 as libraries.lbm_path)")
            problems.append(f"the pinned Interactive loads {item['unnamed_library']} for {mode} units, which the plan "
                            "does not pin, since it pins only the libraries the profile names, so LIB-2 would stop "
                            f"every unit: {remedy}, and plan again")
        in_silico = [str(name) for name in item.get("in_silico_libraries") or []]
        if in_silico and item.get("library_strategy") != TIERED_STRATEGY:
            # Interactive's plan refuses it (agent_workflow: in_silico_msp_paths is searched only by tiered_lipid_msp).
            problems.append(f"the profile names an in-silico MSP ({', '.join(in_silico)}) for {mode} units, which only "
                            f"the {TIERED_STRATEGY} strategy searches, and their strategy is "
                            f"{item.get('library_strategy') or 'not stated'}: use {TIERED_STRATEGY}, or leave "
                            f"libraries.{IN_SILICO_MSP_KEY} out, and plan again")
        elif max(len(in_silico), int(item.get("in_silico_entries") or 0)) > 1:
            # Interactive's tiered profile searches one, the run's ion mode's (_in_silico_library_problems), and
            # counts a name given twice twice.
            count = max(len(in_silico), int(item.get("in_silico_entries") or 0))
            problems.append(f"the profile names {count} in-silico MSPs ({', '.join(in_silico)}) for {mode} "
                            f"units, and the {TIERED_STRATEGY} profile searches one: name one per ion mode under "
                            "by_ion_mode, and plan again")
        for name in in_silico:
            # Interactive refuses a file its name says is for the other ion mode (agent_workflow._name_polarity),
            # and one that is no .msp.
            said = name_polarity(name)
            if said and said != str(mode):
                problems.append(f"the in-silico MSP {name} is named for {said} ion mode and the profile gives it to "
                                f"{mode} units, which Interactive would refuse for every unit that runs in that mode: "
                                "give each ion mode its own file under by_ion_mode, and plan again")
            if PureWindowsPath(name).suffix.casefold() != ".msp":
                problems.append(f"the in-silico MSP {name} for {mode} units is no .msp file, which the in-silico tier "
                                "reads, so Interactive would refuse it: name an .msp, and plan again")
        # As Interactive's tiered strategy reads them (_tiered_library_problems); another strategy reads none.
        steps = ([str(step) for step in item.get("in_silico_preprocessing") or []]
                 if item.get("library_strategy") == TIERED_STRATEGY else [])
        known =in_silico_preprocessing_steps() if steps else None
        unknown = [step for step in steps if known is not None and step not in known]
        if unknown:
            problems.append(f"the answers of {mode} units name in-silico preprocessing {', '.join(unknown)}, which the "
                            "pinned Interactive's Materials and Methods cannot state, so it would refuse it: name only "
                            f"{', '.join(sorted(known or []))}, and plan again")
        if steps and not in_silico:
            problems.append(f"the answers of {mode} units name libraries.{IN_SILICO_PREPROCESSING_KEY} without an "
                            "in-silico MSP, which Interactive refuses: leave it out, and plan again")
        if NEGATIVE_ONLY_PREPROCESSING in steps and str(mode) == "Positive":
            problems.append(f"the answers of Positive units name the in-silico preprocessing "
                            f"{NEGATIVE_ONLY_PREPROCESSING}, the negative-mode records' artefact, which Interactive "
                            "refuses for a positive-mode run: give it under by_ion_mode.Negative only, and plan again")
        if item.get("in_silico_unsupported"):
            # Approved, the run would load the three-tier profile while the answers and pins name the in-silico MSP,
            # and LIB-2 would stop every unit after its download and diagnostic (2026-10-28).
            problems.append(f"the profile names the in-silico MSP {', '.join(in_silico)} for {mode} units, and the "
                            f"pinned Interactive cannot be held to searching it: {item['in_silico_unsupported']}: "
                            "pin an Interactive whose tiered profile searches an in-silico MSP (0.5.48 or later), or "
                            f"leave libraries.{IN_SILICO_MSP_KEY} out, and plan again")
        unread = [words for key, words in CONTRACT_PART_WORDS if key in item and contract_part_unread(key, item[key])]
        # A contract left unread because the in-silico MSP cannot be searched is refused above, with its reason.
        if item.get("library_strategy") == TIERED_STRATEGY and unread and not item.get("in_silico_unsupported"):
            problems.append(f"the plan could not read {', '.join(unread)} for {mode} units from the pinned Interactive "
                            "(the summary says why), so LIB-2 would not hold the method to them: plan again once the "
                            "plan can read them")
        if "lbm_from_profile" not in item or item["lbm_from_profile"] is True:
            continue
        if item["lbm_from_profile"] is False:
            problems.append(f"the pinned Interactive's {TIERED_STRATEGY} strategy loads its library catalog's official "
                            f"LBM, not the profile's {item.get('lbm')}, for {mode} units: pin an Interactive that loads "
                            "the LBM its answers name, and plan again")
        else:
            problems.append(f"whether the pinned Interactive's {TIERED_STRATEGY} strategy loads the profile's LBM "
                            f"{item.get('lbm')} for {mode} units could not be read: plan again with an Interactive "
                            "the plan can probe")
    return problems


def annotation_contract(manifest: Mapping[str, Any]) -> dict[str, dict[str, Any]] | None:
    """What the manifest states each ion mode's units annotate with, as the authorization carries it to the gate's
    LIB-2 (review of 2026-10-25): the annotation profile id, the LBM by file name, its score cutoffs and priority, and
    each MSP annotator row (msp_row_contract), None where the manifest does not state one. Names only, never a
    location. None for a manifest planned before the plan stated its annotation."""
    annotation = manifest.get("annotation") if isinstance(manifest.get("annotation"), Mapping) else None
    by_mode = (annotation or {}).get("by_ion_mode")
    if not isinstance(by_mode, Mapping):
        return None
    return {str(mode): {key: item.get(key) for key in ANNOTATION_CONTRACT_KEYS}
            for mode, item in by_mode.items() if isinstance(item, Mapping)}


AUTOMATIC_RT_ANSWER = "execute_automatic_rt_correction"
AUTOMATIC_RT_ANCHORS_ANSWER = "automatic_rt_correction_maximum_anchors"
AUTOMATIC_RT_WINDOW_ANSWER = "automatic_rt_correction_local_support_rt_window"
ANCHOR_LIBRARY_RT_ANSWER = "execute_rt_correction"
# Every other setting of the automatic correction that Interactive reads from the answers (or a workflow_overrides)
# and writes into each unit's method: workflow.AUTOMATIC_RT_CORRECTION_DEFAULTS, the reference file, bin width, match
# tolerance, least anchors, sample coverage, intensity and peak-width quantiles, signal to noise, Gaussian
# similarity, ideal slope, outlier MAD threshold and centrality weight. They are known by their prefix, so a setting
# Interactive adds later is not missed (test_campaign_plan checks the prefix against Interactive's table).
AUTOMATIC_RT_SETTING_PREFIX = "automatic_rt_correction_"


def automatic_rt_tuning_key(key: str) -> bool:
    """Whether a profile key is a setting of the automatic correction other than those the statement names on
    their own (the anchors, the local window and Blank interpolation)."""
    return key.startswith(AUTOMATIC_RT_SETTING_PREFIX) and key not in (
        AUTOMATIC_RT_ANCHORS_ANSWER, AUTOMATIC_RT_WINDOW_ANSWER, policy.AUTOMATIC_RT_BLANK_ANSWER)


def _true(value: Any) -> bool:
    # As Interactive reads an answer (agent_workflow._as_bool).
    return value if isinstance(value, bool) else str(value).strip().casefold() in {"1", "true", "yes", "on"}


def _in_overrides(where: str) -> bool:
    """Whether a setting found at `where` (as _profile_settings names it) sits directly in a workflow_overrides."""
    return where == "workflow_overrides" or where.endswith(".workflow_overrides")


def _setting_true(where: str, value: Any) -> bool:
    """Whether Interactive runs a boolean setting the profile gives at `where` as true. An answer goes through
    agent_workflow._as_bool, so "false" is false. A workflow_overrides value does not: Interactive applies
    workflow_overrides unconverted over its state (state.update(overrides)) and then reads the setting by its
    truthiness (workflow.py: bool(state.get("execute_automatic_rt_correction", False))), so the string "false",
    like any non-empty string or 2, is true there."""
    return bool(value) if _in_overrides(where) else _true(value)


def _override_reading(where: str, value: Any) -> str:
    """What a non-bool workflow_overrides value of a boolean setting means to Interactive, or "" for any other."""
    if not _in_overrides(where) or isinstance(value, bool):
        return ""
    return f"{value!r}, which Interactive applies unconverted and reads as {json.dumps(bool(value))}"


def automatic_rt_override_value_problems(profile: Mapping[str, Any] | None) -> list[str]:
    """A non-bool value for a correction switch in a workflow_overrides: Interactive applies it unconverted and
    reads it by truthiness, so the profile's words (the string "false") could say the opposite of the run."""
    return [
        f"the profile sets {key} to {_override_reading(where, value)} ({where}): write true or false there"
        for where, key, value in _profile_settings(profile)
        if key in (AUTOMATIC_RT_ANSWER, ANCHOR_LIBRARY_RT_ANSWER) and _override_reading(where, value)
    ]


def _profile_settings(profile: Mapping[str, Any] | None) -> Iterable[tuple[str, str, Any]]:
    """Every (where, key, value) the profile sets: in its answers, for an ion mode, or in a workflow_overrides
    beneath either (Interactive applies those over the answers)."""
    def walk(where: str, value: Any) -> Iterable[tuple[str, str, Any]]:
        if isinstance(value, Mapping):
            for key, item in value.items():
                yield where, str(key), item
                yield from walk(f"{where}.{key}", item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                yield from walk(where, item)
    profile = profile or {}
    yield from walk("answers", profile.get("answers"))
    yield from walk("by_ion_mode", profile.get("by_ion_mode"))


def automatic_rt_correction_requested(profile: Mapping[str, Any] | None, key: str = AUTOMATIC_RT_ANSWER) -> bool:
    """Whether the profile turns automatic alignment RT correction (or, with key=ANCHOR_LIBRARY_RT_ANSWER, the
    anchor-library RT correction) on anywhere: in its answers, for an ion mode, or in a workflow_overrides
    beneath either."""
    return any(found == key and _setting_true(where, value) for where, found, value in _profile_settings(profile))


def automatic_rt_tuning_statements(profile: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Every setting of the automatic correction the profile gives other than the switch, the anchors, the window
    and Blank interpolation (automatic_rt_tuning_key), with where it gives it."""
    return [{"key": key, "where": where, "value": value}
            for where, key, value in _profile_settings(profile) if automatic_rt_tuning_key(key)]


def _tuned(statements: Sequence[Mapping[str, Any]]) -> str:
    return ", ".join(f"{item['key']} {item['value']!r} ({item['where']})" for item in statements)


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def automatic_rt_profile_conflicts(profile: Mapping[str, Any] | None, campaign_policy: policy.CampaignPolicy) -> list[str]:
    """Where a profile says otherwise than the automatic RT correction the campaign policy pins. The runner's pin
    would win (Runner.answers), so such a profile would be approved for a method it does not run."""
    problems = []
    anchors = int(campaign_policy.automatic_rt_correction_maximum_anchors)
    for where, key, value in _profile_settings(profile):
        if key == AUTOMATIC_RT_ANSWER and _in_overrides(where):
            # Runner.answers writes the pin, and the uncorrected fallback, as an answer; Interactive applies
            # workflow_overrides over the answers, so a value here would decide every unit's run, fallback or not.
            reading = _override_reading(where, value) or json.dumps(value)
            problems.append(f"the profile sets {key} in a workflow_overrides ({where}) to {reading}; Interactive applies "
                            "workflow_overrides over the answer the runner pins and over its uncorrected fallback: leave "
                            "it to the campaign policy")
        elif key == AUTOMATIC_RT_ANSWER and not _true(value):
            problems.append(f"the profile turns automatic RT correction off ({where}), and the campaign policy pins it on")
        elif key == AUTOMATIC_RT_ANCHORS_ANSWER and _number(value) != anchors:
            problems.append(f"the profile sets {key} {value!r} ({where}), and the campaign policy pins {anchors}")
        elif key == ANCHOR_LIBRARY_RT_ANSWER and _setting_true(where, value):
            reading = _override_reading(where, value)
            problems.append(f"the profile turns the anchor-library RT correction on ({where}"
                            + (f": {reading}" if reading else "") + "); the campaign runs the automatic correction alone")
        elif key == AUTOMATIC_RT_WINDOW_ANSWER and _number(value) != policy.AUTOMATIC_RT_LOCAL_SUPPORT_RT_WINDOW:
            problems.append(f"the profile sets {key} {value!r} ({where}); the campaign runs #826's default window of "
                            f"{policy.AUTOMATIC_RT_LOCAL_SUPPORT_RT_WINDOW} min")
        elif key == policy.AUTOMATIC_RT_BLANK_ANSWER:
            problems.append(f"the profile sets {key} ({where}); the runner sets it for each unit from the analytical "
                            "order Interactive records (true only for a header or declared order)")
        elif automatic_rt_tuning_key(key):
            # The runner pins none of these, so the profile's value would run in every unit, and the decision of
            # 2026-10-07 (#826 with 12 anchors) is Interactive's defaults for them.
            problems.append(f"the profile sets {key} {value!r} ({where}); under the campaign policy's pin every "
                            "other automatic RT correction setting is Interactive's default, as decided on "
                            f"{AUTOMATIC_RT_DECISION_DATE}: leave it out of the profile")
    return problems


def automatic_rt_correction_problems(
    profile: Mapping[str, Any] | None, console: Mapping[str, Any] | None, recorded_policy: Mapping[str, Any] | None = None
) -> list[str]:
    """Why the manifest's automatic RT correction cannot run as approved, or nothing.

    The campaign runs it with MsdialWorkbench #826's local outlier test and 12 anchors (decided 2026-10-07). A
    policy that pins it (policy.automatic_rt_correction_pinned) must not meet a profile that says otherwise. A
    pinned or requested correction needs a Console of #826: Interactive refuses a Console without the correction
    only at each unit's run start, after the unit's download, and runs a Console of #810 alone with its run-wide
    test without a word, since no method-key record shows the difference.
    """
    problems = []
    pinned = policy.automatic_rt_correction_pinned(recorded_policy)
    if pinned:
        try:
            campaign_policy = policy.CampaignPolicy.from_dict(recorded_policy)
        except (TypeError, ValueError) as error:
            return [f"the manifest's campaign policy cannot be read: {error}"]
        if campaign_policy.automatic_rt_correction:
            problems.extend(automatic_rt_profile_conflicts(profile, campaign_policy))
    else:
        # Under the pin, automatic_rt_profile_conflicts refuses a workflow_overrides switch outright.
        problems.extend(automatic_rt_override_value_problems(profile))
    if not (pinned or automatic_rt_correction_requested(profile)):
        return problems
    turned_on = "the campaign policy pins automatic RT correction on" if pinned else "the profile turns automatic RT correction on"
    console = console or {}
    if not console.get("exists"):
        return problems  # "the manifest pins no console binary" says it
    generation = console.get("automatic_rt_correction")
    if generation is None:
        problems.append(f"{turned_on}, and the Console pin does not record which correction the Console implements: "
                        "plan again")
    elif generation != policy.AUTOMATIC_RT_LOCAL_SUPPORT:
        implements = ("MsdialWorkbench #810's run-wide outlier test only" if generation == policy.AUTOMATIC_RT_RUN_WIDE
                      else "no automatic RT correction")
        problems.append(f"{turned_on}, and the pinned Console implements {implements}, not #826's local outlier test: "
                        "pin a Console built with #826 and plan again")
    return problems


# What the user decided for the campaign's automatic alignment RT correction on 2026-10-07: on, at most 12 anchors,
# and an uncorrected fallback after an anchor-selection failure (the policy fields that carry it). The local window
# is #826's own default, which the runner does not send, and Blank interpolation is decided per unit by the order
# Interactive recorded; neither is a policy field.
AUTOMATIC_RT_DECISION_DATE = "2026-10-07"
AUTOMATIC_RT_DECISION = {
    "automatic_rt_correction": True,
    "automatic_rt_correction_maximum_anchors": 12,
    "automatic_rt_correction_fallback": True,
}
AUTOMATIC_RT_BLANK_RULE = (
    "interpolated by analytical order only where an injection order was recorded (the raw headers' acquisition "
    "start times or the repository's sample table); otherwise a Blank keeps its measured RTs")
_MISSING = object()


def _on(value: bool) -> str:
    return "ON" if value else "OFF"


def _profile_statements(profile: Mapping[str, Any] | None, key: str) -> list[dict[str, Any]]:
    return [{"where": where, "value": value} for where, found, value in _profile_settings(profile) if found == key]


def _stated(statements: Sequence[Mapping[str, Any]]) -> str:
    return ", ".join(f"{item['value']!r} ({item['where']})" for item in statements)


ION_MODES = ("Positive", "Negative")


def automatic_rt_correction_by_ion_mode(
    profile: Mapping[str, Any] | None, key: str = AUTOMATIC_RT_ANSWER
) -> dict[str, dict[str, Any]]:
    """Whether a unit of each ion mode runs the automatic RT correction under the profile alone (no policy pin),
    or, with key=ANCHOR_LIBRARY_RT_ANSWER, the anchor-library RT correction (which no policy pins), and which
    setting decides it (set_by; None where the profile does not set it and Interactive's default, off,
    applies). Runner.answers merges the profile's answers, then by_ion_mode for the unit's ion mode, nested
    objects key by key; Interactive then applies workflow_overrides over the answers. So the first of these that
    sets it decides: by_ion_mode.<mode>.workflow_overrides, answers.workflow_overrides, by_ion_mode.<mode>,
    answers. Interactive's answer seed does not set it. An answer is read as agent_workflow._as_bool reads it, a
    workflow_overrides value by its truthiness, as Interactive runs it (_setting_true); a non-bool value there is
    kept with what Interactive makes of it (read_as), so the statement says it."""
    profile = profile or {}
    answers = profile.get("answers") if isinstance(profile.get("answers"), Mapping) else {}
    by_mode = profile.get("by_ion_mode") if isinstance(profile.get("by_ion_mode"), Mapping) else {}
    result = {}
    for mode in ION_MODES:
        mode_answers = by_mode.get(mode) if isinstance(by_mode.get(mode), Mapping) else {}
        for where, settings in (
            (f"by_ion_mode.{mode}.workflow_overrides", mode_answers.get("workflow_overrides")),
            ("answers.workflow_overrides", answers.get("workflow_overrides")),
            (f"by_ion_mode.{mode}", mode_answers),
            ("answers", answers),
        ):
            if isinstance(settings, Mapping) and key in settings:
                value = settings[key]
                result[mode] = {"correction": _setting_true(where, value), "set_by": where}
                if _override_reading(where, value):
                    result[mode]["read_as"] = _override_reading(where, value)
                break
        else:
            result[mode] = {"correction": False, "set_by": None}
    return result


def automatic_rt_mode_state(item: Mapping[str, Any]) -> str:
    if not item["set_by"]:
        return _on(item["correction"]) + " (not set; Interactive's default is off)"
    read_as = f": {item['read_as']}" if item.get("read_as") else ""
    return _on(item["correction"]) + f" (set by {item['set_by']}{read_as})"


def _modes_split(modes: Mapping[str, Mapping[str, Any]]) -> bool:
    return 0 < sum(1 for mode in ION_MODES if modes[mode]["correction"]) < len(ION_MODES)


def _per_mode(modes: Mapping[str, Mapping[str, Any]]) -> str:
    return ", ".join(f"{mode} units {automatic_rt_mode_state(modes[mode])}" for mode in ION_MODES)


def _as_the_profile_says(modes: Mapping[str, Mapping[str, Any]]) -> str:
    """What a correction stated per ion mode runs as: "Each unit runs as the profile says" and what it says."""
    if _modes_split(modes):
        return f"Each unit runs as the profile says for its ion mode: {_per_mode(modes)}"
    if modes["Positive"]["set_by"] == modes["Negative"]["set_by"]:
        return f"Each unit runs as the profile says: {automatic_rt_mode_state(modes['Positive'])}"
    return f"Each unit runs as the profile says: {_on(modes['Positive']['correction'])}, {_per_mode(modes)}"


def automatic_rt_correction_record(
    recorded_policy: Mapping[str, Any] | None,
    profile: Mapping[str, Any] | None,
    overridden: Iterable[str] | None,
) -> dict[str, Any]:
    """The campaign's automatic RT correction as a person approves it: what runs, where it comes from, and where it
    differs from the decision of 2026-10-07, with the lines the plan prints (statement). The manifest keeps this
    record, so its digest covers the words a person read as well as the policy fields.

    `overridden` is the policy fields a --policy file named (None where nobody recorded them: a manifest planned
    before this record). An override is never refused here: a person may decide otherwise, and the text says so.
    """
    recorded = dict(recorded_policy or {})
    pinned = policy.automatic_rt_correction_pinned(recorded)
    fields = None if overridden is None else sorted(set(overridden) & set(AUTOMATIC_RT_DECISION))
    differences = []
    for key, decided in AUTOMATIC_RT_DECISION.items():
        value = recorded.get(key, _MISSING)
        if value is _MISSING:
            differences.append(f"{key} not recorded (a policy from before {AUTOMATIC_RT_DECISION_DATE}), "
                               f"decided {json.dumps(decided)}")
        elif value != decided or isinstance(value, bool) != isinstance(decided, bool):
            differences.append(f"{key} {json.dumps(value)}, decided {json.dumps(decided)}")
    windows = _profile_statements(profile, AUTOMATIC_RT_WINDOW_ANSWER)
    window_text = (f"local window {_stated(windows)} min as the profile states it" if windows else
                   f"local window {policy.AUTOMATIC_RT_LOCAL_SUPPORT_RT_WINDOW} min (the Console's default; not sent)")
    tuning = automatic_rt_tuning_statements(profile)
    tuning_text = ("other settings as the profile states them: " + _tuned(tuning) if tuning
                   else "other settings Interactive's defaults")
    # Interactive runs the anchor-library correction (a user-defined anchor library) wherever the profile turns it
    # on, pinned or not, and no policy field decides it: the words say where it runs.
    library_modes = automatic_rt_correction_by_ion_mode(profile, ANCHOR_LIBRARY_RT_ANSWER)
    library_on = [mode for mode in ION_MODES if library_modes[mode]["correction"]]
    library_lines = []
    if library_on:
        library_lines.append(f"  !! THE ANCHOR-LIBRARY RT CORRECTION RUNS for the {' and '.join(library_on)} units "
                             f"(the decision of {AUTOMATIC_RT_DECISION_DATE} is the automatic correction alone)")
    library_lines.append(f"  anchor-library RT correction ({ANCHOR_LIBRARY_RT_ANSWER}): no policy field decides it. "
                         + _as_the_profile_says(library_modes))
    if fields is None:
        source = "the manifest's recorded policy (which fields a --policy override named was not recorded)"
    elif fields:
        source = "a --policy override of " + ", ".join(fields)
    else:
        source = "the default campaign policy"
    record: dict[str, Any] = {
        "decision": {"date": AUTOMATIC_RT_DECISION_DATE, **AUTOMATIC_RT_DECISION},
        "pinned": pinned,
        "source": "unrecorded" if fields is None else ("policy_override" if fields else "default_policy"),
        "overridden_fields": fields,
        "differs_from_decision": differences,
        "other_settings": tuning,
        "anchor_library_rt_correction_by_ion_mode": library_modes,
    }
    lines = []
    if differences:
        lines.append(f"  !! AUTOMATIC RT CORRECTION DIFFERS FROM THE DECISION OF {AUTOMATIC_RT_DECISION_DATE} "
                     "(on, 12 anchors, uncorrected fallback): " + "; ".join(differences))
    if pinned:
        anchors = recorded.get("automatic_rt_correction_maximum_anchors")
        fallback = recorded.get("automatic_rt_correction_fallback") is True
        record.update({
            "correction": True, "maximum_anchors": anchors,
            "local_support_rt_window_min": (windows[0]["value"] if windows else policy.AUTOMATIC_RT_LOCAL_SUPPORT_RT_WINDOW),
            "local_support_rt_window_source": "profile" if windows else "console_default",
            "fallback_uncorrected": fallback, "blank_interpolation": AUTOMATIC_RT_BLANK_RULE,
        })
        lines += [
            f"  automatic RT correction: {_on(True)}, pinned by the campaign policy over the profile; from {source}",
            f"    maximum anchors {anchors}; {window_text}; MsdialWorkbench #826's local outlier test",
            f"    {tuning_text}",
            f"    fallback {_on(fallback)}: " + (
                "after an anchor-selection failure the unit's next attempts run uncorrected, and its record says so"
                if fallback else "a unit whose anchors cannot be selected is retried and ends as any failure does"),
            f"    Blanks: {AUTOMATIC_RT_BLANK_RULE}",
        ]
    else:
        # Each unit runs as the profile says for its ion mode, which need not be the same for both.
        modes = automatic_rt_correction_by_ion_mode(profile)
        on_modes = [mode for mode in ION_MODES if modes[mode]["correction"]]
        requested = bool(on_modes)
        split = _modes_split(modes)
        anchors = _profile_statements(profile, AUTOMATIC_RT_ANCHORS_ANSWER)
        blanks = _profile_statements(profile, policy.AUTOMATIC_RT_BLANK_ANSWER)
        record.update({
            "correction": "by_ion_mode" if split else requested, "correction_by_ion_mode": modes,
            "maximum_anchors": None, "local_support_rt_window_min": None,
            "fallback_uncorrected": False, "blank_interpolation": None,
            "profile_statements": {key: _profile_statements(profile, key) for key in (
                AUTOMATIC_RT_ANSWER, AUTOMATIC_RT_ANCHORS_ANSWER, AUTOMATIC_RT_WINDOW_ANSWER, policy.AUTOMATIC_RT_BLANK_ANSWER)},
        })
        if split:
            lines.append("  !! AUTOMATIC RT CORRECTION DIFFERS BY ION MODE (not pinned by the campaign policy): "
                         + _per_mode(modes))
        lines.append(f"  automatic RT correction: NOT PINNED by the campaign policy; from {source}. "
                     + _as_the_profile_says(modes))
        if requested:
            for_modes = "    for the " + " and ".join(on_modes) + " units: " if split else "    "
            lines += [
                for_modes + "maximum anchors " + (_stated(anchors) if anchors else "Interactive's default")
                + f"; {window_text}",
                for_modes + tuning_text,
                "    fallback OFF: the runner falls back to an uncorrected run only under the campaign policy's pin",
                "    Blanks: " + (_stated(blanks) if blanks else
                                  "Interactive's default (interpolated by analytical order, whatever the order was read from)"),
            ]
    record["statement"] = lines + library_lines
    return record


# ---- the manifest ---------------------------------------------------------------------------------------

def build_manifest(
    catalog: Any,
    *,
    pool: str | None = None,
    campaign_id: str,
    analysis_purpose: str,
    workspace_root: Path,
    raw_retention_policy: str,
    pins: Mapping[str, Any],
    profile: Mapping[str, Any] | None,
    campaign_policy: policy.CampaignPolicy,
    class_decision: Callable[[str], dict[str, Any]],
    catalog_database: str,
    now: datetime | None = None,
    progress: Callable[[str], None] | None = None,
    replan: Mapping[str, Mapping[str, str]] | None = None,
    unit_ids: Sequence[str] | None = None,
    ion_mobility_evidence: Any = DETECT,
    policy_overrides: Iterable[str] = (),
    libraries_not_pinned: Iterable[str] = (),
    annotation_code: Any = DETECT,
    library_paths: Mapping[str, str] | None = None,
    triage_dir: Path | None = None,
    reopen: Mapping[str, Mapping[str, Any]] | None = None,
    download_only_held: bool = False,
    polarity_split_dir: Path | None = None,
) -> dict[str, Any]:
    """The manifest for one pool, or for a pilot of named units (`unit_ids`, pool "pilot"). `catalog` is a
    read-only Catalog; nothing is written anywhere.

    `triage_dir` plans from frozen triage files (<triage_dir>\\<accession>\\<unit_id>.json, the msdial-unit-triage
    skill's): scripts/validate-triage.py judges each accession's set, a unit whose accession does not pass is left out
    (triage_not_pass, with the validator's findings), and every planned unit carries its curated_selection (the triage
    path and sha256, the rows kept and dropped, the selection's sha256), so the digest a person approves covers the
    selection. A triage with children becomes one campaign unit per child, keyed <unit_id>-<child_key>.
    `reopen` (curated.read_reopen) names the done units of a --replan-from campaign to plan again, each with its reason
    code and evidence, into a workspace of its own (<unit_key>@<campaign_id>); it needs `triage_dir`, since a unit run
    again without a selection would run on the same files.
    `download_only_held` (plan --download-only-held, the author's decision of 2026-11-19; needs `triage_dir`) plans a
    unit the triage would leave out as triage_missing or triage_not_pass (a unit that needs a person, abstained or is out
    of scope, an mzXML-only unit, ...) as a download-only unit instead: no curated selection (the Catalog handoff's whole
    file list), and download_only {reasons, ...} (curated.download_only_record). The runner downloads it and ends it kept,
    its raw data kept; it is never run. Every other exclusion stands.
    `polarity_split_dir` (plan --polarity-split, 2026-11-19; needs `triage_dir`) is the folder whose handoffs\\ receives
    the polarity-split children of each unit held on polarity_switching alone, planned as two run units (curated
    write_polarity_split_children); the only thing the plan writes besides its manifest.

    `replan` is replan_states() of the prior campaigns whose unfinished units may be planned again.
    `ion_mobility_evidence` is the Catalog's helper, None for the fallback rule, or DETECT to look it up.
    `policy_overrides` names the policy fields a --policy file set, so the manifest can say what it changed.
    `libraries_not_pinned` names the resource map's libraries the profile does not name (split_libraries), which
    the manifest lists as left unpinned; `annotation_code` is what annotation_record reads of the pinned
    Interactive, or DETECT to read it; `library_paths` locates the pinned libraries, for annotation_record to read a
    parameter template the profile names as one, and goes into no manifest.
    """
    if catalog.connection.execute("SELECT name FROM sqlite_master WHERE name='unit_projection'").fetchone():
        raise PlanError("Schema-4 selection requires plan-schema4, never legacy _POOL_WHERE.")
    policy_overrides = sorted({str(item) for item in policy_overrides})
    if (unit_ids is None) == (pool is None or pool == PILOT):
        raise PlanError("Plan one pool, or a pilot of named units (--units), not both and not neither.")
    if not str(campaign_id or "").strip() or not re.fullmatch(r"[A-Za-z0-9._-]+", str(campaign_id)):
        raise PlanError("A campaign id is letters, digits, '.', '_' and '-'.")
    if not str(analysis_purpose or "").strip():
        raise PlanError("The campaign needs its analysis_purpose: what the reanalysis is for.")
    if raw_retention_policy not in ("keep", "delete_after_validated_output"):
        raise PlanError("raw_retention_policy is keep or delete_after_validated_output.")
    catalog_version = str((pins.get("catalog") or {}).get("version") or "")
    if catalog_version and _version(catalog_version) < MINIMUM_CATALOG_VERSION:
        # Class digests made by Catalog code older than one input per vendor container are not the
        # proposals the runner will be given (review contradiction 16).
        raise PlanError(f"Catalog {catalog_version} predates 0.6.0; its Class digests would not hold.")
    if download_only_held and triage_dir is None:
        raise PlanError("--download-only-held plans the units a triage holds; give the triage (--triage-dir).")
    if polarity_split_dir is not None and triage_dir is None:
        raise PlanError("--polarity-split splits the units a triage holds on polarity_switching; give the triage (--triage-dir).")
    if reopen and triage_dir is None:
        raise PlanError("--reopen plans done units again; give their triage (--triage-dir), or they would run on the same files.")
    if reopen and not replan:
        raise PlanError("--reopen names done units of an earlier campaign; name that campaign with --replan-from.")
    for key in reopen or {}:
        states = [found.get(key) for found in (replan or {}).values() if key in found]
        if not states or not any(state in REOPENABLE for state in states):
            raise PlanError(f"--reopen names unit {key}, which no --replan-from campaign ended done "
                            f"({', '.join(str(state) for state in states) or 'not there'}).")
    say = progress or (lambda _message: None)
    excluded: list[dict[str, Any]] = []
    if unit_ids is not None:
        pool = PILOT
        selected, outside = select_named_units(catalog.connection, unit_ids)
        requested = list(dict.fromkeys(str(item).strip() for item in unit_ids if str(item).strip()))
        for unit in outside:
            excluded.append(_exclusion(unit, ["not_in_pool"], detail=(
                f"separation {unit['separation']}, acquisition {unit['acquisition_mode']}, ion mode {unit['ion_mode']}, "
                f"untargeted {unit['untargeted']}: neither pool's rules select it"
            )))
        say(f"{len(selected)} of the {len(requested)} named units are in a pool")
    else:
        selected, outside, requested = select_units(catalog.connection, pool), [], []
        say(f"{len(selected)} units selected for the {pool} pool")
    evidence = catalog_ion_mobility_evidence() if ion_mobility_evidence is DETECT else ion_mobility_evidence
    candidates: list[dict[str, Any]] = []
    mobility: dict[str, dict[str, Any]] = {}
    fragmentation: dict[str, dict[str, Any]] = {}
    shared_by_study: dict[str, set[tuple[str, str]]] = {}

    def shared_of(study_id: str) -> Callable[[], set[tuple[str, str]]]:
        def read() -> set[tuple[str, str]]:
            if study_id not in shared_by_study:
                shared_by_study[study_id] = study_shared_attributes(catalog.connection, study_id) if study_id else set()
            return shared_by_study[study_id]
        return read

    for unit in selected:
        try:
            record: Mapping[str, Any] = catalog.get_unit(unit["unit_id"])
        except Exception as error:  # noqa: BLE001 - not read, so not excluded for it; the manifest says so
            mobility[unit["unit_id"]] = unread_ion_mobility(f"{type(error).__name__}: {error}")
            fragmentation[unit["unit_id"]] = unread_fragmentation(f"{type(error).__name__}: {error}")
        else:
            mobility[unit["unit_id"]] = ion_mobility_reading(record, evidence)
            fragmentation[unit["unit_id"]] = fragmentation_reading(
                record, unit_evidence_rows(catalog.connection, unit["unit_id"]),
                shared_of(str(record.get("study_id") or "")))
        reasons = exclusion_reasons(unit, workspace_root, replan, ion_mobility=mobility[unit["unit_id"]],
                                    fragmentation=fragmentation[unit["unit_id"]], reopen=reopen)
        if reasons:
            _reason, found = workspace_exclusion(unit, workspace_root, replan, reopen)
            said = [f"ion_mobility: {mobility[unit['unit_id']]['detail']}"] if "ion_mobility" in reasons else []
            if NOT_CID_HCD in reasons:
                said.append(f"{NOT_CID_HCD}: {fragmentation[unit['unit_id']]['detail']}")
            excluded.append(_exclusion(unit, reasons, detail="; ".join(said + ([found] if found else []))))
        else:
            candidates.append(unit)
    decisions: dict[str, dict[str, Any]] = {}
    remaining = []
    for index, unit in enumerate(candidates, start=1):
        try:
            decisions[unit["unit_id"]] = class_decision(unit["unit_id"])
        except Exception as error:  # noqa: BLE001 - one unit the Catalog cannot decide is excluded, with why
            excluded.append(_exclusion(unit, ["class_undecided"], detail=f"{type(error).__name__}: {error}"))
            continue
        remaining.append(unit)
        if index % 250 == 0:
            say(f"Class decided for {index} of {len(candidates)} units")
    triaged: dict[str, list[dict[str, Any]]] = {}
    triage_record: dict[str, Any] | None = None
    held: dict[str, dict[str, Any]] = {}
    if triage_dir is not None:
        remaining, triaged, triage_record = _plan_from_triage(
            Path(triage_dir), remaining, decisions, excluded, say, analysis_purpose=analysis_purpose,
            held=held if download_only_held else None, reopen=reopen, split_dir=polarity_split_dir)
    child_reopen, unknown_reopen = reopened_children(reopen, (unit["unit_id"] for unit in selected))
    if unknown_reopen:
        raise PlanError(f"--reopen names units this plan does not select: {', '.join(unknown_reopen[:10])}.")
    download = catalog.download_plan([unit["unit_id"] for unit in remaining])
    per_unit = {item["unit_id"]: item for item in download["units"]}
    kinds: dict[str, set[str]] = {}
    for item in download["objects"]:
        for consumer in item.get("selected_consumer_unit_ids") or []:
            kinds.setdefault(consumer, set()).add(str(item.get("kind") or ""))
    included = []
    for unit in remaining:
        planned = per_unit.get(unit["unit_id"])
        if planned is None or not planned["object_count"]:
            excluded.append(_exclusion(unit, ["no_download_object"]))
            continue
        too_small = archive_too_small(planned, kinds.get(unit["unit_id"], set()),
                                      int(decisions[unit["unit_id"]].get("assignment_count") or 0))
        if too_small:
            excluded.append(_exclusion(unit, [ARCHIVE_TOO_SMALL], detail=too_small))
            continue
        included.append((unit, planned))
    groups = {item["group_id"]: item for item in download["groups"]}
    group_order = sorted({planned["group_id"] for _unit, planned in included}, key=lambda group: _group_rank(groups[group]))
    rank = {group: index for index, group in enumerate(group_order)}
    included.sort(key=lambda pair: (rank[pair[1]["group_id"]], pair[0]["repository"], pair[0]["accession"], pair[0]["unit_id"]))
    units = []
    for order_index, (unit, planned) in enumerate(included):
        decision = decisions[unit["unit_id"]]
        own = workspace_root / str(unit["repository"]) / str(unit["accession"]) / str(unit["unit_id"])
        prior = campaign_of(own) if own.is_dir() else None
        units.append({
            "unit_id": unit["unit_id"],
            "repository": unit["repository"],
            "accession": unit["accession"],
            "order_index": order_index,
            "selection_basis": unit["pool"],
            **({"separation": unit["separation"], "chromatography": unit["chromatography"],
                person_separation.FIELD: unit[person_separation.FIELD]} if person_separation.FIELD in unit else {}),
            "group_id": planned["group_id"],
            "object_count": planned["object_count"],
            "known_bytes": planned["known_bytes"],
            "size_known": bool(planned["size_known"]),
            "unknown_size_objects": planned["unknown_size_objects"],
            "has_archive": bool(kinds.get(unit["unit_id"], set()) & ARCHIVE_KINDS),
            "instrument": str(unit["instrument"] or ""),
            "ion_mode": str(unit["ion_mode"] or ""),
            "acquisition_mode": str(unit["acquisition_mode"] or ""),
            "untargeted": unit["untargeted"],
            "target_omics": str(unit["target_omics"] or ""),
            "approved_class_digest": decision["proposal_id"],
            "class_kind": decision["kind"],
            "class_fields": list(decision.get("selected_fields") or []),
            "class_assignments": int(decision.get("assignment_count") or 0),
            **({"replanned_from": {"campaign_id": prior, "state": (replan or {}).get(prior, {}).get(unit["unit_id"])}}
               if prior else {}),
            # Something named ion mobility and the unit runs all the same (option A): what, and why it reaches
            # Interactive, whose header check decides each file.
            **({"ion_mobility_reading": {key: mobility[unit["unit_id"]][key] for key in ("evidence", "state", "detail")}}
               if mobility[unit["unit_id"]]["signal"] else {}),
            # Some of its files or rows name a fragmentation method other than CID/HCD, and not all (2026-10-29), or its
            # record could not be read for it: which, and that Interactive's lease keeps the files named so out.
            **({"fragmentation_reading": _fragmentation_entry(fragmentation[unit["unit_id"]])}
               if fragmentation[unit["unit_id"]]["signal"] or fragmentation[unit["unit_id"]]["evidence"] == "not_read"
               else {}),
        })
        if str(unit["unit_id"]) in held:
            # Downloaded and kept, never run: no curated selection, the handoff's whole file list (2026-11-19).
            units[-1]["download_only"] = held[str(unit["unit_id"])]
        elif triage_dir is not None:
            units[-1:] = _curated_units(units[-1], triaged.get(unit["unit_id"]) or [], campaign_id, replan, reopen,
                                        workspace_root=workspace_root, exclusions=excluded)
    for order_index, unit in enumerate(units):
        unit["order_index"] = order_index
    if reopen:
        order = campaign_order(workspace_root, replan or {})
        for unit in units:
            if "reopened_from" in unit:
                unit["reopened_from"] = _reopened_from(unit, workspace_root, replan, order)
    planned_keys = {str(unit.get("unit_key", unit["unit_id"])) for unit in units}
    # A child is planned, or left out with the reason (its own, or its whole unit's); one that is neither is a child this
    # plan's triage does not make, and nothing would run in its place without a word.
    no_child = [key for key, parent in child_reopen.items() if key not in planned_keys and not any(
        item.get("unit_key") == key or (item["unit_id"] == parent and not item.get("unit_key")) for item in excluded)]
    if no_child:
        raise PlanError(f"--reopen names children the triage of their unit does not make: {', '.join(no_child[:10])}.")
    not_again = _reopen_not_planned(reopen, child_reopen, excluded)
    used_groups = []
    for group in group_order:
        item = groups[group]
        members = [unit.get("unit_key", unit["unit_id"]) for unit in units if unit["group_id"] == group]
        if not members:
            continue
        used_groups.append({
            "group_id": group,
            "unit_ids": members,
            "unit_count": len(members),
            "known_bytes": item["distinct_bytes_lower_bound"],
            "size_known": item["unknown_size_objects"] == 0 and not item.get("files_without_url"),
            "object_count": item["object_count"],
            "shared_object_count": item["shared_object_count"],
        })
    too_early = _cid_hcd_interactive_problem(pins, units)
    if too_early:
        raise PlanError(too_early)
    unsupported_person_request = _person_acquisition_interactive_problem(pins, units)
    if unsupported_person_request:
        raise PlanError(unsupported_person_request)
    unsupported_reassignment = _person_reassignment_interactive_problem(pins, units)
    if unsupported_reassignment:
        raise PlanError(unsupported_reassignment)
    separation_problem = _person_separation_interactive_problem(pins, units)
    if separation_problem:
        raise PlanError(separation_problem)
    included_ids = {unit["unit_id"] for unit in units}
    objects = [item for item in download["objects"] if set(item.get("selected_consumer_unit_ids") or []) & included_ids]
    totals = _totals(selected + outside, excluded, units, used_groups, objects)
    legacy = sorted({
        f"{unit['repository']}/{unit['accession']}" for unit in units
        if legacy_accession_workspace(workspace_root, unit["repository"], unit["accession"])
    })
    excluded.sort(key=lambda item: (item["reason"], item["repository"], item["accession"], item["unit_id"]))
    return {
        "schema": MANIFEST_SCHEMA,
        "campaign_id": campaign_id,
        "pool": pool,
        "created_at": policy.iso(now or datetime.now(timezone.utc)),
        "analysis_purpose": analysis_purpose,
        "workspace_root": str(workspace_root),
        # Where the root lies that the project keeps no campaign data, as the summary says it first (review 2).
        "workspace_root_cautions": workspace_root_cautions(workspace_root),
        "raw_retention_policy": raw_retention_policy,
        "catalog": {"database": catalog_database, "version": catalog_version},
        "selection": {
            "pool": pool, "rule": SELECTION_RULES[pool],
            "exclusion_reasons": list(PILOT_EXCLUSION_REASONS if pool == PILOT else EXCLUSION_REASONS),
            # Which reading of ion mobility excluded units: the Catalog's ion_mobility_evidence, or the
            # fallback rule without it (option A, 2026-10-03).
            "ion_mobility_evidence": "fallback" if evidence is None else "catalog",
            # CID/HCD only (2026-10-29): the rule a unit's fragmentation reading was made under.
            "fragmentation_rule": CID_HCD_ONLY_RULE,
            # The bytes per sample under which a unit of archives alone is left out (2026-11-06).
            "archive_floor_bytes_per_sample": ARCHIVE_FLOOR_BYTES_PER_SAMPLE,
            # Planned from triage files (2026-11-16): the further reasons a unit is left out.
            **({"triage_exclusion_reasons": list(TRIAGE_EXCLUSION_REASONS)} if triage_dir is not None else {}),
            # plan --download-only-held (2026-11-19): the triage reasons planned download-only instead of left out.
            **({"download_only_from": list(curated.DOWNLOAD_ONLY_FROM), "download_only_rule": DOWNLOAD_ONLY_RULE}
               if download_only_held else {}),
            # plan --polarity-split (2026-11-19): the decision that splits a unit held on polarity_switching alone.
            **({"polarity_split_rule": POLARITY_SPLIT_RULE,
                "polarity_split_decision": dict(curated.validator_module().POLARITY_SPLIT_DECISION),
                "polarity_own_rule": POLARITY_OWN_RULE,
                "polarity_own_decision": dict(curated.validator_module().POLARITY_OWN_DECISION)}
               if polarity_split_dir is not None else {}),
            **({"units": requested, "pools": {name: SELECTION_RULES[name] for name in POOLS}} if pool == PILOT else {}),
        },
        "policy": campaign_policy.as_dict(),
        # The policy fields a --policy file set (empty: the default policy), and the automatic RT correction as
        # the summary states it, words included, so the digest a person approves covers both.
        "policy_overrides": policy_overrides,
        "automatic_rt_correction": automatic_rt_correction_record(campaign_policy.as_dict(), profile, policy_overrides),
        "profile": dict(profile) if profile is not None else None,
        "pins": dict(pins),
        # The libraries pinned and left unpinned, and how the pinned Interactive annotates with them, as the summary
        # states it, words included, so the digest a person approves covers both.
        "annotation": annotation_record(profile, pins.get("libraries") or [], libraries_not_pinned, annotation_code,
                                        library_paths),
        "units": units,
        "groups": used_groups,
        "exclusions": excluded,
        "totals": totals,
        # Planned units whose accession folder is an earlier accession-level run's workspace: their own
        # workspaces are made beside it, and it is left as it is.
        "legacy_accession_workspaces": legacy,
        **({"replanned_from": sorted(replan)} if replan else {}),
        # The triage the units were planned from: the directory, the validator and each accession's verdict.
        **({"triage": triage_record} if triage_record is not None else {}),
        # The done units planned again, each with its reason and evidence (plan --reopen).
        **({"reopened": [{"unit_key": key, **dict(item)} for key, item in sorted((reopen or {}).items())
                         if key in planned_keys | included_ids]} if reopen else {}),
        # The keys --reopen names that are not planned again, each with why: nothing runs in their place.
        **({"reopen_not_planned": not_again} if not_again else {}),
    }


def _reopen_not_planned(reopen: Mapping[str, Any] | None, children: Mapping[str, str],
                        excluded: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """What --reopen names and the plan leaves out: the key itself, its whole unit (`children`, reopened_children), or a
    child of a unit it names, each with the reason and the detail its exclusion gives."""
    found = {}
    for key in sorted(reopen or {}):
        for item in excluded:
            own = str(item.get("unit_key") or "")
            if own == key or str(item["unit_id"]) == children.get(key, key) and (not own or key not in children):
                found[own or key] = {"unit_key": own or key, "reason": item["reason"], "detail": str(item.get("detail") or "")}
    return [found[key] for key in sorted(found)]


def _reopened_from(unit: Mapping[str, Any], workspace_root: Path, replan: Mapping[str, Mapping[str, str]] | None,
                   order: Iterable[str]) -> dict[str, Any]:
    """A reopened unit's origin: every earlier run of it on record (earlier_runs), and as campaign_id, state and workspace
    the one it replaces, the latest that ended done (REOPENABLE) - else the latest, else the origin as it was found. With
    the parts an earlier run was split into, which a second split by the raw headers would write into: the runner holds
    the unit before that (machine._state_splitting)."""
    folder = Path(workspace_root) / str(unit["repository"]) / str(unit["accession"])
    key = str(unit.get("unit_key", unit["unit_id"]))
    runs = earlier_runs(folder, key, str(unit["unit_id"]), replan, order)
    replaced = next((item for item in reversed(runs) if item["state"] in REOPENABLE), runs[-1] if runs else None)
    parts = split_parts((entry.name for entry in folder.iterdir() if entry.is_dir()), key) if folder.is_dir() else []
    return {**unit["reopened_from"],
            **({name: replaced[name] for name in ("campaign_id", "state", "workspace")} if replaced else {}),
            "earlier_runs": runs, **({"earlier_parts": parts} if parts else {})}


def _plan_from_triage(
    triage_dir: Path, remaining: list[dict[str, Any]], decisions: Mapping[str, Mapping[str, Any]],
    excluded: list[dict[str, Any]], say: Callable[[str], None], *, analysis_purpose: str,
    held: dict[str, dict[str, Any]] | None = None,
    reopen: Mapping[str, Mapping[str, Any]] | None = None, split_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """The units that pass their triage, the campaign unit entries of each, and the manifest's triage record.

    Each accession's set is judged once by scripts/validate-triage.py; a unit is planned only where its accession
    passes, every kept row names an archive member, and its approved Class keeps its contrast once cut to the kept
    rows. Everything else is excluded with its reason and the validator's own words. An entry that keeps no sample of
    the approved Class at all has nothing left to compare: it is planned with every file in the one Class All
    (curated.keeps_no_declared_class, _curated_units), while a contrast that loses one side and keeps another still
    leaves the unit out, and so does a selection whose files may be declared samples' under another name
    (curated.may_hold_declared_samples), which the detail says.

    With `held` (plan --download-only-held), a unit left out as triage_missing or triage_not_pass is planned all the
    same, download-only: its download_only block goes into `held` by unit id (curated.download_only_record). A unit
    --reopen names, or whose child it names, is never download-only, since it would download into the workspace of the
    run it replaces, or run nothing where a run was asked for.

    With `split_dir` (plan --polarity-split), a unit of an accession that does not pass whose own payload the decision
    of 2026-11-19 splits (curated.polarity_split_refusal) has its two children written under <split_dir>\\handoffs\\
    and validated in place of the parent, one validator run per polarity and accession; each child that passes for its
    unit is an entry. A unit whose children do not both pass falls back to download-only or exclusion, as before, with
    the children's findings in the detail. A unit --reopen names is never split; one whose child it names is, since
    that is how the child is made."""
    reopened_units = set(reopen or {}) | set(
        reopened_children(reopen, (str(unit["unit_id"]) for unit in remaining))[0].values())

    def download_only(unit: Mapping[str, Any], folder: Path, reason: str, detail: str,
                      validation: Mapping[str, Any] | None) -> bool:
        if held is None or str(unit["unit_id"]) in reopened_units:
            return False
        record = curated.download_only_record(accession_dir=folder, triage_root=triage_dir, unit_id=str(unit["unit_id"]),
                                              reason=reason, detail=detail, validation=validation)
        if record is None:
            return False
        held[str(unit["unit_id"])] = record
        kept.append(unit)
        return True

    accessions: dict[str, dict[str, Any]] = {}
    sources: dict[str, Path | None] = {}
    kept: list[dict[str, Any]] = []
    entries_of: dict[str, list[dict[str, Any]]] = {}
    split_runs: dict[str, dict[str, dict[str, Any]]] = {}  # accession -> ion mode -> validation with its children
    split_files: dict[str, dict[str, dict[str, Any]]] = {}  # unit id -> ion mode -> child (write_polarity_split_children)
    split_records: dict[str, dict[str, Any]] = {}

    def split_candidates(accession: str, folder: Path) -> list[str]:
        """The units of the accession the plan selects whose payloads the decision splits, children written."""
        found = []
        for other in remaining:
            uid = str(other["unit_id"])
            if str(other["accession"]) != accession or uid in (reopen or {}):
                continue
            if uid not in split_files and not curated.polarity_split_refusal(folder, uid):
                split_files[uid] = curated.write_polarity_split_children(
                    accession_dir=folder, triage_root=triage_dir, unit_id=uid, out_dir=Path(split_dir))
            if uid in split_files:
                found.append(uid)
        return found

    def polarity_split(unit: Mapping[str, Any], folder: Path) -> tuple[list[dict[str, Any]] | None, str]:
        """The unit's two polarity-split entries, or (None, why not)."""
        accession, uid = str(unit["accession"]), str(unit["unit_id"])
        if split_dir is None or uid in (reopen or {}):
            return None, ""
        refusal = curated.polarity_split_refusal(folder, uid)
        if refusal:
            return None, ""
        candidates = split_candidates(accession, folder)
        if accession not in split_runs:
            split_runs[accession] = {}
            for mode in POLARITY_SPLIT_MODES:
                # One run per polarity with every child of that polarity: two of a split unit, one of an own-polarity
                # unit (2026-11-20), whose partner of the other polarity stands as its parent in this run.
                children = [split_files[other][mode]["path"] for other in candidates if mode in split_files[other]]
                if not children:
                    continue
                split_runs[accession][mode] = curated.run_validator(folder, polarity_split=children)
                say(f"triage {accession}: validate-triage.py with the {mode} polarity-split children of "
                    f"{len(children)} unit(s) says {split_runs[accession][mode]['verdict']}")
        modes = [mode for mode in POLARITY_SPLIT_MODES if mode in split_files[uid]]
        entries, why = [], []
        for mode in modes:
            found, reason, detail = curated.unit_entries(
                accession_dir=folder, triage_root=triage_dir, unit_id=uid, validation=split_runs[accession][mode],
                catalog=sources.get(accession), split=split_files[uid][mode])
            if reason:
                why.append(f"{mode}: {reason}: {detail}")
                continue
            entries += found
        split_records[uid] = {
            "accession": accession,
            "children": {mode: {key: (str(value) if isinstance(value, Path) else value)
                                for key, value in split_files[uid][mode].items()
                                if key in ("relative_path", "ion_mode", "partner_unit_id")}
                         for mode in modes},
            "validations": {mode: {key: split_runs[accession][mode].get(key) for key in ("verdict", "exit_code", "report_sha256")}
                            for mode in modes},
            **({"own_polarity": True} if len(modes) == 1 else {}),
            "planned": not why,
            **({"not_planned_because": why} if why else {}),
        }
        if why:
            return None, "polarity split not planned (" + "; ".join(why) + ")"
        return entries, ""

    for unit in remaining:
        accession = str(unit["accession"])
        folder = triage_dir / accession
        if not folder.is_dir():
            if download_only(unit, folder, curated.TRIAGE_MISSING, f"no triage directory {accession}", None):
                continue
            excluded.append(_exclusion(unit, [curated.TRIAGE_MISSING], detail=f"no triage directory {accession}"))
            continue
        if accession not in accessions:
            validation = curated.run_validator(folder)
            accessions[accession] = validation
            catalog, _listing_paths = curated.accession_sources(folder)
            sources[accession] = catalog
            say(f"triage {accession}: validate-triage.py says {validation['verdict']}")
        # The selection's crc32 and size come from the listing(s) the unit's decision record binds, as Interactive
        # reads them (WS0 decision 1), never from whatever TSV the accession folder holds.
        entries, reason, detail = curated.unit_entries(
            accession_dir=folder, triage_root=triage_dir, unit_id=str(unit["unit_id"]),
            validation=accessions[accession], catalog=sources[accession])
        if reason == curated.TRIAGE_NOT_PASS:
            split, why = polarity_split(unit, folder)
            if split is not None:
                entries = split
                reason = None
            elif why:
                detail = f"{detail}; {why}"
        if reason:
            if download_only(unit, folder, reason, detail,
                             accessions[accession] if reason == curated.TRIAGE_NOT_PASS else None):
                continue
            excluded.append(_exclusion(unit, [reason], detail=detail))
            continue
        lost = []
        for entry in entries:
            decision = decisions[unit["unit_id"]]
            on_rows = entry["class_on_triaged_rows"] = curated.class_on_rows(decision, entry["triage"], entry["child"])
            samples_left = ""
            if curated.keeps_no_declared_class(on_rows):
                files = curated.files_beside_the_class(decision, entry["triage"], entry["child"])
                samples_left = curated.may_hold_declared_samples(files)
                if not samples_left:
                    entry[curated.CLASS_FROM_SELECTION] = curated.class_from_selection(
                        unit_id=str(unit["unit_id"]), purpose=analysis_purpose, decision=decision, on_rows=on_rows,
                        selection=entry["curated_selection"], files=files)
                    continue
            # Members alone under a Class of several labels: Interactive refuses it once everything is downloaded.
            members_alone = bool(samples_left and not entry["curated_selection"]["rows_kept"]
                                 and len(on_rows["counts_before"]) > 1)
            if on_rows.get("evaluated") and (not on_rows["contrast_intact"] or members_alone):
                lost.append(f"{entry['curated_selection']['child_key'] or unit['unit_id']} loses "
                            f"{', '.join(on_rows['lost_classes'])}"
                            + (f", and is not planned without a contrast, since its files may be declared samples': {samples_left}"
                               if samples_left else ""))
        if lost:
            excluded.append(_exclusion(unit, [curated.CLASS_CONTRAST_LOST], detail="; ".join(lost)))
            continue
        entries_of[str(unit["unit_id"])] = entries
        kept.append(unit)
    record = {
        "directory": str(triage_dir.resolve()),
        "validator": {"path": "scripts/validate-triage.py", "sha256": curated.validator_sha256()},
        "selection_schema": curated.SELECTION_SCHEMA,
        "selection_canonical_form": curated.SELECTION_CANONICAL_FORM,
        "accessions": {
            accession: {**{key: validation.get(key) for key in ("verdict", "exit_code", "report_sha256", "catalog_source", "listings")},
                        **({"problem": validation["problem"]} if validation.get("problem") else {})}
            for accession, validation in sorted(accessions.items())
        },
        # plan --polarity-split: each unit the decision reached, its children and the validator's runs with them.
        **({"polarity_split": dict(sorted(split_records.items()))} if split_dir is not None else {}),
    }
    return kept, entries_of, record


def _curated_units(
    unit: dict[str, Any], entries: Sequence[Mapping[str, Any]], campaign_id: str,
    replan: Mapping[str, Mapping[str, str]] | None, reopen: Mapping[str, Mapping[str, Any]] | None,
    *, workspace_root: Path | None = None, exclusions: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """The campaign units one triaged Catalog unit becomes: itself, or one per child (<unit_id>-<child_key>), each
    with its curated_selection, its Class cut to the kept rows, and its workspace's name. A reopened unit's workspace
    is <unit_key>@<campaign_id>, so the outputs of the run it replaces stay as they are. --reopen names the unit, and
    every child of it is planned again, or one child by its own key, and only that one is; the others are planned or left
    out as they would be without it. A child reopened by its own key is left out all the same while a campaign has a job
    running for it, or where its workspace was made by a campaign --replan-from does not name. Any child is, reopened or
    not, where another campaign planned it again (elsewhere); and a reopened one whose earlier run the raw headers split,
    since Interactive would write the new parts into the earlier ones' workspaces (SPLIT_PART)."""
    out = []
    for entry in entries:
        child = entry["child"]
        split = entry["curated_selection"].get("polarity_split")
        key = (curated.polarity_split_key(str(unit["unit_id"]), split["ion_mode"]) if split
               else str(unit["unit_id"]) if child is None else f"{unit['unit_id']}-{child['child_key']}")
        whole = (reopen or {}).get(str(unit["unit_id"]))
        alone = (reopen or {}).get(key) if key != str(unit["unit_id"]) else None
        reopened = alone or whole
        prior = None
        folder = None if workspace_root is None else workspace_root / str(unit["repository"]) / str(unit["accession"])
        if key != str(unit["unit_id"]) and folder is not None:
            prior = campaign_of(folder / key) if (folder / key).is_dir() else None
        if key != str(unit["unit_id"]):
            completed = next(((campaign, states[key]) for campaign, states in (replan or {}).items()
                              if states.get(key) in NOT_REPLANNED), None)
            prior_state = (replan or {}).get(prior or "", {}).get(key)
            foreign = prior and (prior not in (replan or {}) or prior_state is None)
            busy = next(((campaign, states[key]) for campaign, states in (replan or {}).items()
                         if states.get(key) in NOT_REPLANNED - REOPENABLE), None)
            left_out = (busy or foreign) if alone else (completed or foreign) and not whole
            campaign, state = (busy if alone else completed) or (prior, prior_state)
            detail = (f"Child {key} was made by campaign {campaign}, where the unit is {state}"
                      if state is not None else f"Child {key} was made by campaign {campaign}")
            if not left_out and folder is not None:
                campaign, state, said = elsewhere(folder, key, replan, bool(reopened))
                left_out, detail = bool(said), f"Child {key} was {said}"
            if not left_out and reopened:
                left_out, campaign, parts = _split_before(folder, key, replan)
                state = (replan or {}).get(campaign or "", {}).get(key)
                detail = (f"Child {key} was split by its raw headers in " + (f"campaign {campaign}" if campaign else "an earlier run")
                          + (f" into {', '.join(parts)}" if parts else "")
                          + ". Interactive names a part's workspace after the unit, never after the unit's new workspace, so "
                          "a second split would write into those of the earlier run")
            if left_out:
                if exclusions is None:
                    raise PlanError(f"Child {key} cannot be skipped without an exclusions collector.")
                exclusions.append({**_exclusion(unit, ["campaign_workspace"],
                    detail=detail),
                    "unit_key": key, "campaign_id": campaign})
                continue
        item = copy.deepcopy(unit)
        item["unit_key"] = key
        item["workspace_name"] = f"{key}@{campaign_id}" if reopened else key
        parent_origin = item.get("replanned_from") or {}
        if key != str(unit["unit_id"]) and workspace_root is not None:
            item.pop("replanned_from", None)
            if prior:
                item["replanned_from"] = {"campaign_id": prior, "state": (replan or {}).get(prior, {}).get(key)}
        # The name Interactive meets as workspace_unit_key at the download (a child's, a reopened unit's): one it would
        # refuse is refused here, before a person approves it (WS0 low, 2026-11-17).
        problem = curated.workspace_name_problem(item["workspace_name"], str(unit["unit_id"]))
        if item["workspace_name"] != str(unit["unit_id"]) and problem:
            raise PlanError(f"Unit {key} would run in workspace {problem}, which Interactive refuses as a "
                            "workspace_unit_key; choose another campaign id (or child key).")
        item["curated_selection"] = dict(entry["curated_selection"])
        item["class_on_triaged_rows"] = dict(entry["class_on_triaged_rows"])
        from_selection = entry.get(curated.CLASS_FROM_SELECTION)
        if from_selection is not None:
            # The approved Class of this unit is the campaign's own abstention, not the Catalog's proposal.
            item.update(approved_class_digest=from_selection["proposal_id"], class_kind=from_selection["kind"],
                        class_fields=[], **{curated.CLASS_FROM_SELECTION: dict(from_selection)})
        if child is not None:
            item["ion_mode"] = str(child.get("ion_mode") or "").capitalize() or item["ion_mode"]
            if person_separation.FIELD not in item:
                item["acquisition_mode"] = str(child.get("acquisition_mode") or "") or item["acquisition_mode"]
        if split:
            # One polarity of a polarity-switching unit (2026-11-19): the parent and the sibling, for the summary, the
            # approval's polarity_split_planned and the runner's cross-unit check.
            item["ion_mode"] = str(split["ion_mode"]).capitalize()
            # A unit run at its own polarity (2026-11-20): its sibling is its partner's run of the other polarity.
            own = "partner_unit_id" in split
            sibling = (split["partner_unit_id"] if own else str(unit["unit_id"]))
            item["polarity_split"] = {"parent_unit_id": str(unit["unit_id"]), "ion_mode": split["ion_mode"],
                                      "sibling_unit_key": curated.polarity_split_key(str(sibling), split["sibling_ion_mode"])
                                      if sibling else None,
                                      **({"partner_unit_id": split["partner_unit_id"]} if own else {})}
        if reopened:
            origin = item.get("replanned_from") or parent_origin
            prior = origin.get("campaign_id") or (completed[0] if alone and completed else None)
            item["reopened_from"] = {"campaign_id": prior,
                                     "state": (replan or {}).get(prior or "", {}).get(key, origin.get("state")),
                                     **dict(reopened)}
        out.append(item)
    return out


def _split_before(folder: Path | None, key: str,
                  replan: Mapping[str, Mapping[str, str]] | None) -> tuple[bool, str | None, list[str]]:
    """(whether Interactive split an earlier run of `key` by the raw headers, its campaign where known, its parts): by the
    workspaces of parts beside its own, by its parts in a named campaign, or by its state there."""
    found: dict[str, str | None] = {}
    if folder is not None and folder.is_dir():
        found = {name: campaign_of(folder / name)
                 for name in split_parts((entry.name for entry in folder.iterdir() if entry.is_dir()), key)}
    ended = None
    for campaign, states in (replan or {}).items():
        found.update({name: found.get(name) or campaign for name in split_parts(states, key)})
        ended = campaign if states.get(key) == "split_done" else ended
    return bool(found or ended), ended or next((made_by for made_by in found.values() if made_by), None), sorted(found)


def _fragmentation_entry(reading: Mapping[str, Any]) -> dict[str, Any]:
    """What a planned unit's manifest entry says of its fragmentation reading: the rule, what was named, by what, and
    the analysis files Interactive's lease keeps out by their names (by base name, at most 20, with their count)."""
    files = list(reading.get("named_files") or [])
    return {
        "rule": CID_HCD_ONLY_RULE, "evidence": reading.get("evidence"), "methods": list(reading.get("methods") or []),
        "named_files": len(files), "analysis_files": int(reading.get("analysis_files") or 0),
        "named_file_names": [Path(item.replace("\\", "/")).name for item in files[:20]],
        "not_credible_files": int(reading.get("not_credible_files") or 0),
        "instrument": str(reading.get("instrument") or ""),
        "named_samples": int(reading.get("named_samples") or 0), "samples": int(reading.get("samples") or 0),
        "stated_samples": int(reading.get("stated_samples") or 0), "stated_files": int(reading.get("stated_files") or 0),
        "detail": str(reading.get("detail") or ""),
    }


def _person_separation_interactive_problem(pins: Mapping[str, Any], units: Iterable[Mapping[str, Any]]) -> str:
    for unit in units:
        if person_separation.FIELD not in unit:
            continue
        if (pins.get("interactive") or {}).get("person_decided_separation") is not True:
            return "The frozen IC decision requires Interactive capability campaign_person_decided_separation."
        if "person_decided_acquisition_request" in (unit.get("curated_selection") or {}):
            return "A person-decided IC separation requires header-first acquisition."
    return ""


def person_acquisition_required(units: Iterable[Mapping[str, Any]]) -> bool:
    """A frozen request must never silently fall back to the raw-header-only policy."""
    return any("person_decided_acquisition_request" in (unit.get("curated_selection") or {}) for unit in units)


def _person_acquisition_interactive_problem(pins: Mapping[str, Any], units: Iterable[Mapping[str, Any]]) -> str:
    if (person_acquisition_required(units)
            and (pins.get("interactive") or {}).get("person_decided_acquisition") is not True):
        return ("The manifest freezes a person_decided_acquisition_request, but the pinned Interactive does not "
                "advertise campaign_person_decided_acquisition. Pin an Interactive that applies the request "
                "and plan again; a release number alone does not establish this capability.")
    return ""


def person_reassignment_required(units: Iterable[Mapping[str, Any]]) -> bool:
    from .person_reassignment import REQUEST_FIELD
    return any(REQUEST_FIELD in (unit.get("curated_selection") or {}) for unit in units)


def _person_reassignment_interactive_problem(pins: Mapping[str, Any], units: Iterable[Mapping[str, Any]]) -> str:
    from .person_reassignment import CAPABILITY, REQUEST_FIELD
    if (person_reassignment_required(units)
            and (pins.get("interactive") or {}).get("person_member_reassignment") is not True):
        return (f"The manifest freezes a {REQUEST_FIELD}, but the pinned Interactive does not advertise "
                f"{CAPABILITY}. Pin an Interactive that applies the reassignment and plan again.")
    return ""


def _cid_hcd_interactive_problem(pins: Mapping[str, Any], units: Iterable[Mapping[str, Any]]) -> str:
    """Why the pinned Interactive cannot run a campaign under the CID/HCD-only rule, or "": every Interactive before
    CID_HCD_ONLY_INTERACTIVE runs the files a lease of 0.5.52 keeps out, and returns no polarity for a split part, so
    it is refused whatever the units (review of 2026-10-29, L2). The runner always pins the version it imports
    (ports.code_pins); a pin that states none, as only a hand-made one does, is not refused for it."""
    version = _version(str((pins.get("interactive") or {}).get("version") or ""))
    if not version or version >= CID_HCD_ONLY_INTERACTIVE:
        return ""
    named = [str(unit["unit_id"]) for unit in units if (unit.get("fragmentation_reading") or {}).get("named_files")]
    return (f"The pinned Interactive is {(pins.get('interactive') or {}).get('version')}; the campaign needs "
            f"{'.'.join(str(part) for part in CID_HCD_ONLY_INTERACTIVE)} or later, whose lease keeps out the files whose "
            "name, header or sample row names a fragmentation method other than CID/HCD and whose split returns each "
            "part's polarity" + (f" ({len(named)} planned unit(s) have such files: {', '.join(named[:5])}"
                                 f"{' ...' if len(named) > 5 else ''})" if named else "") + ". Pin a later Interactive.")


def archive_too_small(planned: Mapping[str, Any], kinds: Iterable[str], samples: int) -> str:
    """Why a unit is left out as archives too small to hold its raw data, or "" when it is not.

    `planned` is the unit's entry in the Catalog's download_plan, `kinds` the kinds of the objects it downloads and
    `samples` the samples its Class assigns. Only a unit that downloads nothing but archives, every one of known size,
    is judged: a listed raw file is read by its header in Interactive, and a size the repository did not give is no
    evidence of anything."""
    kinds = set(kinds)
    if samples <= 0 or not kinds or not kinds <= ARCHIVE_KINDS:
        return ""
    if not planned.get("size_known") or planned.get("unknown_size_objects"):
        return ""
    known = int(planned.get("known_bytes") or 0)
    if known >= samples * ARCHIVE_FLOOR_BYTES_PER_SAMPLE:
        return ""
    objects = int(planned.get("object_count") or 0)
    return (f"{known:,} bytes in {objects} archive{'s' if objects != 1 else ''} for {samples} samples, "
            f"{known // samples:,} per sample: under the floor of {ARCHIVE_FLOOR_BYTES_PER_SAMPLE:,}, no LC-MS/MS run "
            "fits in it")


def _exclusion(unit: Mapping[str, Any], reasons: list[str], detail: str = "") -> dict[str, Any]:
    record = {
        "unit_id": unit["unit_id"], "repository": unit["repository"], "accession": unit["accession"],
        "reason": reasons[0], "reasons": reasons,
        "selection_basis": unit.get("pool") or unit.get("selection_basis"),
    }
    if detail:
        record["detail"] = detail
    return record


def _group_rank(group: Mapping[str, Any]) -> tuple[bool, int, int, int, str]:
    """Where a download group runs: smallest first, and a group with an object of unknown size after every
    group whose size is known.

    An object the repository listed without a size counts 0 in distinct_bytes_lower_bound, so ranking by
    that bound alone put such a group first whatever its size. Stage 3 (2026-11-05) began with the 21
    MetaboLights units of unknown size, 17,082 objects fetched at about 0.6 MB/s, ahead of 692 units of
    known size. Among themselves those groups go by object count, the only measure of their size there is.
    """
    unknown = bool(group.get("unknown_size_objects") or group.get("files_without_url"))
    lower_bound = int(group.get("distinct_bytes_lower_bound") or 0)
    objects = int(group.get("object_count") or 0)
    return unknown, objects if unknown else lower_bound, lower_bound, objects, str(group["group_id"])


def _totals(
    selected: list[dict[str, Any]], excluded: list[dict[str, Any]], units: list[dict[str, Any]],
    groups: list[dict[str, Any]], objects: list[dict[str, Any]],
) -> dict[str, Any]:
    by_reason: dict[str, int] = {}
    for item in excluded:
        by_reason[item["reason"]] = by_reason.get(item["reason"], 0) + 1
    unknown = [item for item in objects if not item["size_known"]]
    kinds: dict[str, int] = {}
    pools: dict[str, int] = {}
    # Download-only units (plan --download-only-held, 2026-11-19), counted apart from the units that run: their bytes are
    # downloaded and kept. An object a run unit shares with one of them is in both counts (shared_with_run_units).
    held = [unit for unit in units if unit.get("download_only")]
    held_ids = {str(unit["unit_id"]) for unit in held}
    # Polarity-split children (2026-11-19): two run units of one Catalog unit, on the same files; bytes counted once.
    # Partner units run at their own polarities (2026-11-20) read one set of files too: the negative one's bytes are
    # counted with the positive one's where both are planned.
    split = [unit for unit in units if unit.get("polarity_split")]
    planned_keys = {str(unit.get("unit_key")) for unit in units}

    def counted_once(unit: Mapping[str, Any]) -> bool:
        block = unit.get("polarity_split") or {}
        return block.get("ion_mode") == "negative" and str(block.get("sibling_unit_key")) in planned_keys

    split_parents = {str(unit["unit_id"]): unit for unit in split if not counted_once(unit)}
    run_ids = {str(unit["unit_id"]) for unit in units if not unit.get("download_only")}
    held_objects = [item for item in objects if set(item.get("selected_consumer_unit_ids") or []) & held_ids]
    held_reasons: dict[str, int] = {}
    for unit in held:
        reason = str(unit["download_only"].get("plan_reason") or "")
        held_reasons[reason] = held_reasons.get(reason, 0) + 1
    for unit in units:
        kinds[unit["class_kind"]] = kinds.get(unit["class_kind"], 0) + 1
        pools[unit["selection_basis"]] = pools.get(unit["selection_basis"], 0) + 1
    return {
        "selected_units": len(selected),
        "excluded_units": len(excluded),
        "excluded_by_reason": dict(sorted(by_reason.items())),
        "planned_units": len(units),
        "download_groups": len(groups),
        "distinct_objects": len(objects),
        "distinct_bytes_known": sum(item["known_bytes"] for item in objects if item["size_known"]),
        "distinct_bytes_lower_bound": sum(item["known_bytes"] for item in objects),
        "unknown_size_objects": len(unknown),
        "empty_digest_objects": sum(
            1 for item in unknown if item.get("empty_digest_paths") == item.get("unknown_size_paths")
        ),
        "units_of_unknown_size": sum(1 for unit in units if not unit["size_known"]),
        "units_with_archives": sum(1 for unit in units if unit["has_archive"]),
        # Each planned unit's bytes, a polarity-split parent's once (its two children read the same files).
        "per_unit_known_bytes": sum(unit["known_bytes"] for unit in units if not counted_once(unit)),
        "class_kinds": dict(sorted(kinds.items())),
        "planned_by_pool": dict(sorted(pools.items())),
        **({"run_units": len(units) - len(held), "download_only": {
            "units": len(held),
            "by_plan_reason": dict(sorted(held_reasons.items())),
            "per_unit_known_bytes": sum(unit["known_bytes"] for unit in held),
            "units_of_unknown_size": sum(1 for unit in held if not unit["size_known"]),
            "distinct_objects": len(held_objects),
            "distinct_bytes_known": sum(item["known_bytes"] for item in held_objects if item["size_known"]),
            "distinct_bytes_lower_bound": sum(item["known_bytes"] for item in held_objects),
            "shared_with_run_units": sum(1 for item in held_objects
                                         if set(item.get("selected_consumer_unit_ids") or []) & run_ids),
            "raw_data": "kept",
        }} if held else {}),
        **({"polarity_split": {
            "parents": len({str(unit["unit_id"]) for unit in split}),
            "children": len(split),
            "own_polarity": sum(1 for unit in split if "partner_unit_id" in unit["polarity_split"]),
            "parent_known_bytes": sum(int(unit["known_bytes"] or 0) for unit in split_parents.values()),
            "parents_of_unknown_size": sum(1 for unit in split_parents.values() if not unit["size_known"]),
        }} if split else {}),
    }


def write_manifest(path: Path, manifest: Mapping[str, Any]) -> str:
    """Write the manifest as its canonical bytes; returns its digest."""
    from .ports import write_json_atomic

    write_json_atomic(path, manifest, canonical=True)
    return digest_of(path.read_bytes())


def read_manifest(path: Path) -> tuple[dict[str, Any], str]:
    data = Path(path).read_bytes()
    return json.loads(data.decode("utf-8")), digest_of(data)


# ---- the approval ------------------------------------------------------------------------------------------

def automatic_rt_statement_missing_problems(manifest: Mapping[str, Any]) -> list[str]:
    """Why a manifest that carries no automatic RT correction statement (one planned before the plan stated it)
    cannot be approved: always one problem, telling the person to plan again.

    Its digest covers no words about the correction, so a person who approves it has read none. Every such manifest
    is refused, with no exception (the user's answer of 2026-10-08, R2-4: the default is correction ON, so a manifest
    that says nothing is not read as "uncorrected"; one planned now with the default policy states the correction
    on). The problem names, where there are any, what the digest does cover that bears on the correction:
    - a recorded policy that names any of the fields decided on 2026-10-07 (automatic_rt_correction, its anchors
      or its fallback), pinning the correction on, turning it off, or recording a setting of it;
    - a profile that turns the correction on anywhere, as Interactive reads it (automatic_rt_correction_requested);
    - a profile that turns the anchor-library RT correction on anywhere (execute_rt_correction, read the same way).
    Where none of those holds, the units would run with no RT correction, Interactive's default for both, against
    the campaign's default of correction ON, and nobody read that either.
    """
    recorded = manifest.get("policy") if isinstance(manifest.get("policy"), Mapping) else {}
    named = sorted(key for key in AUTOMATIC_RT_DECISION if key in recorded)
    reasons = []
    if named:
        if policy.automatic_rt_correction_pinned(recorded):
            state = "pins it on"
        elif recorded.get("automatic_rt_correction") is False:
            state = "turns it off"
        else:
            state = "records it"
        reasons.append(f"its campaign policy {state} ({', '.join(named)})")
    if automatic_rt_correction_requested(manifest.get("profile")):
        reasons.append("its profile turns it on")
    if automatic_rt_correction_requested(manifest.get("profile"), ANCHOR_LIBRARY_RT_ANSWER):
        reasons.append("its profile turns the anchor-library RT correction on")
    if not reasons:
        # What runs is no RT correction at all, which the campaign's default (correction ON) is not.
        reasons.append("nothing it records turns either RT correction on, so its units would run uncorrected, "
                       "against the campaign's default of correction ON")
    return [
        "the manifest carries no automatic RT correction statement (it was planned before the plan stated the "
        f"correction), and {' and '.join(reasons)}, so the digest a person approves covers no words saying how its "
        "units are RT corrected: plan again (campaign-runner.py plan), read the automatic RT correction in the new "
        "summary, and approve the new digest"
    ]


def approval_problems(manifest: Mapping[str, Any], covers: Iterable[str]) -> list[str]:
    """Why a manifest cannot be approved as it stands, or nothing."""
    if manifest.get("dry_run") is True or manifest.get("schema") == "msdial-campaign-schema4-review.v1":
        return ["A schema-4 review bundle is not an executable campaign and cannot be approved."]
    problems = []
    libraries = manifest.get("pins", {}).get("libraries") or []
    if not libraries:
        problems.append("the manifest pins no library: plan again with --resources")
    problems.extend(profile_problems(manifest.get("profile"), [item["name"] for item in libraries]))
    problems.extend(annotation_problems(manifest))
    problems.extend(automatic_rt_correction_problems(
        manifest.get("profile"), manifest.get("pins", {}).get("console"), manifest.get("policy")
    ))
    stated = manifest.get("automatic_rt_correction")
    if stated is None:
        problems.extend(automatic_rt_statement_missing_problems(manifest))
    elif stated != automatic_rt_correction_record(
            manifest.get("policy"), manifest.get("profile"), manifest.get("policy_overrides") or []):
        # The words a person reads must be the policy and profile the runner reads.
        problems.append("the manifest's automatic RT correction statement does not match its policy and profile: plan again")
    for name in ("console", "extractor"):
        pin = manifest.get("pins", {}).get(name) or {}
        if not pin.get("exists") or not pin.get("binary_sha256"):
            problems.append(f"the manifest pins no {name} binary")
    extractor = manifest.get("pins", {}).get("extractor") or {}
    if extractor.get("exists") and extractor.get("binary_sha256") and not (
        extractor.get("provenance_status") == "verified" and extractor.get("pinned") is True
    ):
        # Interactive 0.5.17 refuses a campaign preflight by any other extractor, so every unit would stop there.
        problems.append(
            f"the extractor is not a verified build of one of Interactive's PINNED_BUILDS (provenance "
            f"{extractor.get('provenance_status') or 'unknown'}, pinned {extractor.get('pinned')})"
        )
    problems.extend(policy.pin_problems(manifest.get("pins") or {}))
    for unit in manifest.get("units") or []:
        if person_separation.FIELD in unit or unit.get("separation") == "Unknown":
            expected = person_separation.binding(unit)
            if (not expected or unit.get(person_separation.FIELD) != expected[person_separation.FIELD]
                    or unit.get("selection_basis") != "acquisition_unknown"):
                problems.append(f"Invalid person-decided separation for {unit.get('unit_id')}")
    person_problem = _person_acquisition_interactive_problem(manifest.get("pins") or {}, manifest.get("units") or [])
    separation_problem = _person_separation_interactive_problem(manifest.get("pins") or {}, manifest.get("units") or [])
    if separation_problem:
        problems.append(separation_problem)
    if person_problem:
        problems.append(person_problem)
    reassignment_problem = _person_reassignment_interactive_problem(
        manifest.get("pins") or {}, manifest.get("units") or [])
    if reassignment_problem:
        problems.append(reassignment_problem)
    curated_units = [unit for unit in manifest.get("units") or [] if unit.get("curated_selection")]
    version = _version(str((manifest.get("pins", {}).get("interactive") or {}).get("version") or ""))
    if curated_units and (not version or version < CURATED_SELECTION_INTERACTIVE):
        problems.append(
            f"{len(curated_units)} unit(s) run a curated selection, which Interactive "
            f"{'.'.join(str(part) for part in CURATED_SELECTION_INTERACTIVE)} or later applies; the pinned Interactive is "
            f"{(manifest.get('pins', {}).get('interactive') or {}).get('version') or 'unstated'}, which would run each on "
            "its whole study's files")
    beside = [str(unit.get("unit_key", unit.get("unit_id"))) for unit in curated_units
              if (unit["curated_selection"].get("members_added") and unit["curated_selection"].get("rows_kept"))
              or unit.get(curated.CLASS_FROM_SELECTION)]
    if beside and (not version or version < ADDED_MEMBERS_INTERACTIVE):
        problems.append(
            f"{len(beside)} unit(s) add archive members beside the rows they keep, or keep no declared sample "
            f"({', '.join(beside[:5])}{' ...' if len(beside) > 5 else ''}), which Interactive "
            f"{'.'.join(str(part) for part in ADDED_MEMBERS_INTERACTIVE)} or later runs; the pinned Interactive is "
            f"{(manifest.get('pins', {}).get('interactive') or {}).get('version') or 'unstated'}, which would leave the "
            "added members out")
    if not manifest.get("units"):
        problems.append("the manifest plans no unit")
    covered = {str(item) for item in covers}
    bad = sorted(covered - {"1", "3", "4", "5", "split"})
    if bad:
        problems.append(f"a campaign approval covers 1, 3, 4, 5 and split only; not {', '.join(bad)}")
    if "5" in covered and manifest.get("raw_retention_policy") != "delete_after_validated_output":
        problems.append("boundary 5 is covered only for a manifest whose retention is delete_after_validated_output")
    return problems


def authorization_record(
    manifest: Mapping[str, Any],
    manifest_path: Path,
    digest: str,
    *,
    approval_id: str,
    approved_by: str,
    approved_at: str,
    statement: str,
    covers: Iterable[str],
) -> dict[str, Any]:
    """The msdial-campaign-authorization.v1 record Interactive and the Catalog check each crossing against.

    The approval id is the one the person gave when they approved; it is never made up here.
    """
    boundaries: list[Any] = []
    for item in covers:
        text = str(item).strip()
        boundaries.append(int(text) if text.isdecimal() else text)
    contract = annotation_contract(manifest)
    return {
        "schema": AUTHORIZATION_SCHEMA,
        "approval_id": approval_id,
        "campaign_id": manifest["campaign_id"],
        "manifest_digest": digest,
        "campaign_manifest_path": str(manifest_path),
        "approved_by": approved_by,
        "approved_at": approved_at,
        "statement": statement,
        "covers": boundaries,
        # A child of a triaged unit (<unit_id>-<child_key>) is named beside its Catalog unit, whose Class is saved.
        "units": list(dict.fromkeys(name for unit in manifest["units"]
                                    for name in (unit["unit_id"], unit.get("unit_key", unit["unit_id"])))),
        "raw_retention_policy": manifest["raw_retention_policy"],
        # Each library by name and sha256, with the role it is loaded in and the ion modes whose units load it where
        # the plan recorded them (library_pins), and an MSP's library kind (acquired, or predicted for the in-silico
        # tier): the gate's LIB-2 and LIB-3 read them, and Interactive refuses only a location.
        "libraries": [{"name": item["name"], "sha256": item["sha256"],
                       **{key: item[key] for key in ("role", "ion_modes", "library_kind") if key in item}}
                      for item in manifest["pins"]["libraries"]],
        # What each ion mode's units annotate with, as the manifest states it (annotation_contract): LIB-2 holds the
        # method to it, so cutoffs, priorities or a profile other than the approved ones stop the run.
        **({"annotation": contract} if contract is not None else {}),
        "revoked_at": None,
    }


def decision_events(manifest: Mapping[str, Any], digest: str, approval: Mapping[str, Any]) -> list[tuple[str, dict[str, Any], str | None]]:
    """The decision-ledger events an approval records (kind, detail, unit key), in the order a reader follows them: for
    each unit planned from a triage file, what the agent decided (triage_recorded, a model inference) and what the
    validator said of it (triage_validated, a deterministic check); each reopened unit (unit_reopened); and the
    person-decided separation where applicable, and approval of the digest (manifest_approved)."""
    events: list[tuple[str, dict[str, Any], str | None]] = []
    triage = manifest.get("triage") if isinstance(manifest.get("triage"), Mapping) else {}
    accessions = triage.get("accessions") or {}
    selections: dict[str, str] = {}
    for unit in manifest.get("units") or []:
        if person_separation.FIELD in unit:
            events.append(("person_separation_planned", {
                "standing": curated.ACCEPTED_DECISION, "manifest_digest": digest,
                person_separation.FIELD: unit[person_separation.FIELD],
            }, str(unit.get("unit_key", unit["unit_id"]))))
        chosen = unit.get("curated_selection")
        if not isinstance(chosen, Mapping):
            continue
        key = str(unit.get("unit_key", unit["unit_id"]))
        selections[key] = str(chosen.get("selection_sha256"))
        found = accessions.get(unit["accession"]) or {}
        events.append(("triage_recorded", {
            "standing": curated.MODEL_INFERENCE, "accession": unit["accession"], "unit_id": unit["unit_id"],
            "child_key": chosen.get("child_key"), "decided_by": chosen.get("decided_by"), "phase": chosen.get("phase"),
            # The runner reads whether a unit is curated, and its workspace, from this event in the ledger, never again
            # from the manifest file (machine.Runner._approved_curated).
            "workspace_name": unit.get("workspace_name"),
            "triage_relative_path": chosen.get("triage_relative_path"), "triage_sha256": chosen.get("triage_sha256"),
            "triage_record_sha256": chosen.get("triage_record_sha256"),
            "catalog_handoff_sha256": chosen.get("catalog_handoff_sha256"), "catalog_rows_sha256": chosen.get("catalog_rows_sha256"),
            "archive_listings": found.get("listings") or [], "rows_kept": chosen.get("rows_kept"),
            "members_added": chosen.get("members_added"), "rows_dropped_by_reason": chosen.get("rows_dropped_by_reason"),
            "members_excluded_by_reason": chosen.get("members_excluded_by_reason"),
            "kept_by_basis": chosen.get("kept_by_basis"), "kept_by_confidence": chosen.get("kept_by_confidence"),
            "flags": chosen.get("flags"), "selection_sha256": chosen.get("selection_sha256"),
            "selection_canonical_form": chosen.get("selection_canonical_form"),
            "selection_listings": chosen.get("selection_listings"),
            "analysis_inputs_sha256": chosen.get("analysis_inputs_sha256"),
            # A polarity-split child (2026-11-19): its triage is derived from the parent payload named here, which is
            # the one in the triage directory (scripts/verify-decision-log.py checks the parent there).
            **({"polarity_split": dict(chosen["polarity_split"]),
                "derived_from": {name: (chosen.get("derived_from") or {}).get(name)
                                 for name in ("kind", "triage_relative_path", "triage_sha256", "triage_record_sha256")}}
               if isinstance(chosen.get("polarity_split"), Mapping) else {}),
        }, key))
        events.append(("triage_validated", {
            "standing": curated.DETERMINISTIC_CHECK, "accession": unit["accession"],
            "validator_sha256": (chosen.get("validator") or {}).get("script_sha256"),
            "verdict": (chosen.get("validator") or {}).get("verdict"),
            "report_sha256": (chosen.get("validator") or {}).get("report_sha256"),
            "review_log_head_sha256": chosen.get("review_log_head_sha256"),
            "class_on_triaged_rows": unit.get("class_on_triaged_rows"),
            # The runner reads this Class from this event, never again from the manifest file
            # (machine.Runner._class_from_selection).
            **({curated.CLASS_FROM_SELECTION: dict(unit[curated.CLASS_FROM_SELECTION])}
               if isinstance(unit.get(curated.CLASS_FROM_SELECTION), Mapping) else {}),
        }, key))
    for unit in manifest.get("units") or []:
        block = unit.get("download_only")
        if not isinstance(block, Mapping):
            continue
        # The runner reads whether a unit is download-only from this event in the ledger, never again from the manifest
        # file (machine.Runner._download_only), so an unreadable manifest can never make one a run unit.
        events.append(("download_only_planned", {
            "standing": curated.ACCEPTED_DECISION, "accession": unit["accession"], "unit_id": unit["unit_id"],
            "rule": DOWNLOAD_ONLY_RULE, **{key: block.get(key) for key in (
                "reasons", "plan_reason", "validator_verdict", "triage_status", "question_codes", "blocking_flags",
                "excluded_row_reasons", "triage_relative_path", "triage_sha256")},
        }, str(unit.get("unit_key", unit["unit_id"]))))
    for unit in manifest.get("units") or []:
        block = unit.get("polarity_split")
        chosen = unit.get("curated_selection")
        if not isinstance(block, Mapping) or not isinstance(chosen, Mapping):
            continue
        # One polarity of a polarity-switching unit, linked to its parent and sibling (the decision of 2026-11-19).
        events.append(("polarity_split_planned", {
            "standing": curated.ACCEPTED_DECISION, "accession": unit["accession"], "unit_id": unit["unit_id"],
            "parent_unit_id": block.get("parent_unit_id"), "ion_mode": block.get("ion_mode"),
            "sibling_unit_key": block.get("sibling_unit_key"),
            # A unit run at its own polarity (2026-11-20) names its partner and carries that decision.
            **({"partner_unit_id": block.get("partner_unit_id"), "rule": POLARITY_OWN_RULE,
                "decision": dict(curated.validator_module().POLARITY_OWN_DECISION)} if "partner_unit_id" in block else
               {"rule": POLARITY_SPLIT_RULE, "decision": dict(curated.validator_module().POLARITY_SPLIT_DECISION)}),
            "child_relative_path": chosen.get("triage_relative_path"), "child_sha256": chosen.get("triage_sha256"),
            "parent_relative_path": (chosen.get("derived_from") or {}).get("triage_relative_path"),
            "parent_sha256": (chosen.get("derived_from") or {}).get("triage_sha256"),
            "parent_record_sha256": (chosen.get("derived_from") or {}).get("triage_record_sha256"),
            "validator_verdict": (chosen.get("validator") or {}).get("verdict"),
        }, str(unit.get("unit_key", unit["unit_id"]))))
    for item in manifest.get("reopened") or []:
        events.append(("unit_reopened", {
            "standing": curated.ACCEPTED_DECISION, **{name: item.get(name) for name in ("reason_code", "evidence_sha256")},
            "evidence": Path(str(item.get("evidence_path") or "")).name,
            "workspaces": sorted(str(unit.get("workspace_name")) for unit in manifest.get("units") or []
                                 if item.get("unit_key") in (unit["unit_id"], unit.get("unit_key"))
                                 and unit.get("workspace_name")),
        }, str(item.get("unit_key"))))
    if events:
        events.append(("manifest_approved", {
            "standing": curated.ACCEPTED_DECISION, "manifest_digest": digest, "approval_id": approval.get("approval_id"),
            "approved_by": approval.get("approved_by"), "covers": list(approval.get("covers") or []),
            "selections": dict(sorted(selections.items())),
            "validator_sha256": (triage.get("validator") or {}).get("sha256"),
            # The units this approval covers for their download only (boundary 1), never a run or a deletion.
            **({"download_only": sorted(str(key) for kind, _detail, key in events if kind == "download_only_planned")}
               if any(kind == "download_only_planned" for kind, _detail, _key in events) else {}),
            **({"polarity_split": sorted(str(key) for kind, _detail, key in events if kind == "polarity_split_planned")}
               if any(kind == "polarity_split_planned" for kind, _detail, _key in events) else {}),
        }, None))
    return events


def ledger_rows(manifest: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The ledger's unit and download_group rows for an approved manifest."""
    units = [
        {
            "unit_key": unit.get("unit_key", unit["unit_id"]), "catalog_unit_id": unit["unit_id"],
            "repository": unit["repository"],
            "accession": unit["accession"], "order_index": unit["order_index"], "download_group_id": unit["group_id"],
            "approved_class_digest": unit["approved_class_digest"], "class_kind": unit["class_kind"],
            "known_bytes": int(unit["known_bytes"] or 0), "size_known": int(bool(unit["size_known"])),
            "has_archive": int(bool(unit["has_archive"])), "instrument": unit["instrument"], "ion_mode": unit["ion_mode"],
        }
        for unit in manifest["units"]
    ]
    groups = [
        {"group_id": group["group_id"], "unit_count": group["unit_count"], "known_bytes": int(group["known_bytes"]),
         "size_known": bool(group["size_known"])}
        for group in manifest["groups"]
    ]
    return units, groups


def summary_text(manifest: Mapping[str, Any], digest: str) -> str:
    """What a person approves. The transfer is printed as the pinned Interactive's lease makes it, which is
    the approval quantity: until the lease fetches through the download store (pins.interactive
    .lease_uses_store, plan item 15) each unit fetches its own objects, so the bytes moved and held are the
    per-unit sum, and the distinct bytes are what sharing would move. Each shared object is said to be fetched
    once only where the runner also claims it for every sibling before the first of them downloads
    (pins.interactive.pre_claim_downloads, 2026-10-24); without that claim the distinct bytes are the least the
    transfer can be, and the per-unit sum the most."""
    totals = manifest["totals"]
    version = str((manifest.get("pins", {}).get("interactive") or {}).get("version") or "?")

    def tb(value: int) -> str:
        return f"{value / 1000**4:.2f} TB"

    correction = manifest_automatic_rt_correction(manifest)
    lines = [f"Campaign {manifest['campaign_id']} ({manifest['pool']} pool): {SELECTION_RULES[manifest['pool']]}"]
    # A correction that differs from the decision is said first, then again with the rest of the correction.
    lines += [line for line in correction["statement"] if line.lstrip().startswith("!!")]
    lines += [
        f"  selected {totals['selected_units']}, excluded {totals['excluded_units']}, planned {totals['planned_units']}",
    ]
    if manifest["pool"] == PILOT:
        lines.append("  planned by pool: " + (", ".join(
            f"{name} {count}" for name, count in (totals.get("planned_by_pool") or {}).items()) or "none"))
    for reason, count in totals["excluded_by_reason"].items():
        lines.append(f"    excluded {reason}: {count}")
    evidence = (manifest.get("selection") or {}).get("ion_mobility_evidence")
    if evidence:
        lines.append("  ion mobility read from " + (
            "the Catalog's ion_mobility_evidence" if evidence == "catalog"
            else "the unit's instrument, its rows' instrument fields and its inputs' container formats (no Catalog helper)"))
    floor = (manifest.get("selection") or {}).get("archive_floor_bytes_per_sample")
    if floor:
        lines.append(f"  a unit that downloads only archives, all of known size, holding under {int(floor):,} bytes for "
                     "each of its samples is excluded as archive_too_small_for_raw_data: no LC-MS/MS run fits in it "
                     "(a study's methods or supplementary tables, 2026-11-06)")
    if (manifest.get("selection") or {}).get("fragmentation_rule"):
        lines.append("  CID/HCD only (user decision, 2026-10-29): every reference spectrum is CID/HCD-derived, so a unit "
                     "whose own record, every sample row or every analysis file name names another fragmentation "
                     "method is excluded, and a file named so is kept out by Interactive's lease; a file name counts "
                     "only where the unit's instrument could fragment so, an instrument's model name is no evidence, "
                     "absence of evidence means run, and no vendor header records the method")
    if (manifest.get("policy") or {}).get("wiff_first_for_dda") is True:
        lines.append("  .wiff first for DDA (user decision, 2026-11-04): a DDA unit or part whose every .wiff2 has its "
                     ".wiff with that .wiff's .wiff.scan beside it runs on the .wiff from the start (Interactive 0.5.58, "
                     f"{policy.WIFF_FIRST_RULE}), once each .wiff's own header reads one DDA sample in its polarity; a "
                     "DIA, SWATH or AIF unit (ZT Scan DIA can only be analysed from the .wiff2), and any unit "
                     "Interactive does not switch, runs on its .wiff2, where a failed Console job is still answered by "
                     f"the switch after failure ({policy.WIFF_FALLBACK_RULE})")
    partly = [unit for unit in manifest.get("units") or [] if (unit.get("fragmentation_reading") or {}).get("named_files")]
    if partly:
        lines.append(f"  {len(partly)} planned unit(s) run without some files whose names name another fragmentation "
                     "method: " + ", ".join(f"{unit['unit_id']} ({unit['fragmentation_reading']['named_files']} of "
                                            f"{unit['fragmentation_reading']['analysis_files']})" for unit in partly[:5])
                     + (", ..." if len(partly) > 5 else ""))
    both = [unit["unit_id"] for unit in manifest.get("units") or [] if unit.get("ion_mode") == "Both"]
    if both:
        lines.append(f"  {len(both)} planned unit(s) declare Both polarities: each file's polarity is read from its raw "
                     "header and the unit is split into single-polarity parts; a file whose scans switch polarity is "
                     "excluded (unresolved mixed polarity is out of scope) and the rest runs")
    unread = [unit["unit_id"] for unit in manifest.get("units") or []
              if (unit.get("ion_mobility_reading") or {}).get("evidence") == "not_read"]
    if unread:
        lines.append(f"  ion mobility not read for {len(unread)} planned units whose Catalog record could not be read, "
                     f"so not excluded for it ({', '.join(unread[:5])}{', ...' if len(unread) > 5 else ''})")
    # Where the raw data and outputs go, and whether the raw data stay (boundary 1 states both). The root is chosen per
    # campaign since 2026-10-24, and until the review of 2026-10-25 only the manifest named it, never these words.
    root = str(manifest.get("workspace_root") or "")
    lines.append(f"  workspace root {root}: every unit's raw data, MS-DIAL outputs and records, and this campaign's "
                 "ledger, are written under it" if root else "  workspace root: not stated")
    cautions = [str(item) for item in manifest.get("workspace_root_cautions") or []]
    if cautions:
        where = cautions[0] if len(cautions) == 1 else ", ".join(cautions[:-1]) + " and " + cautions[-1]
        lines.append(f"  THE WORKSPACE ROOT IS {where.upper()}, where the project keeps no campaign data: approve it only "
                     "if that is meant")
    retention = str(manifest.get("raw_retention_policy") or "")
    # Boundary 5 covers more than the validated case (review 2): the runner discards the raw data of a unit that ends
    # without validated outputs too (Runner._discard_raw), as decided on 2026-09-30.
    lines.append(f"  raw retention {retention or 'not stated'}" + (
        ": each unit's raw data are deleted when the unit ends (boundary 5): once its outputs are validated, and also "
        "when it ends without validated outputs (failed after its retries, excluded or skipped), so they are not kept "
        "for diagnosis" + ("; a download-only unit's raw data are kept" if any(
            unit.get("download_only") for unit in manifest.get("units") or []) else "")
        if retention == "delete_after_validated_output"
        else ": each unit's raw data are kept" if retention == "keep" else ""))
    lower = " at least" if totals["units_of_unknown_size"] else ""
    lines.append(f"  download groups {totals['download_groups']}, distinct objects {totals['distinct_objects']}")
    interactive = manifest.get("pins", {}).get("interactive") or {}
    if interactive.get("lease_uses_store") is True and interactive.get("pre_claim_downloads") is True:
        lines += [
            f"  transfer and disk:{lower} {tb(totals['distinct_bytes_known'])} of known size, each shared object fetched "
            f"once through Interactive {version}'s download store; lower bound {tb(totals['distinct_bytes_lower_bound'])}",
            "  before a unit of a download group downloads, the runner claims the group's objects in the store for every "
            "unit of it still to download, so no unit's cleanup deletes what a sibling has yet to read",
            f"  without the store the units would fetch {tb(totals['per_unit_known_bytes'])}",
        ]
    elif interactive.get("lease_uses_store") is True:
        # The store, and nothing that claims an object for a unit that has not started (a manifest planned before the
        # runner pre-claimed, 2026-10-24): an earlier sibling's cleanup may delete what the next one then fetches again.
        lines += [
            f"  transfer and disk:{lower} {tb(totals['distinct_bytes_known'])} of known size where no shared object is "
            f"fetched twice, up to {tb(totals['per_unit_known_bytes'])}: Interactive {version}'s lease fetches through "
            "the download store, but nothing claims an object for a unit that has not started, so once an earlier "
            "unit's raw data are deleted the next unit of its group may fetch it again",
        ]
    else:
        lines += [
            f"  transfer and disk:{lower} {tb(totals['per_unit_known_bytes'])}, each unit fetching its own copy of what "
            f"units share (Interactive {version}'s lease does not share objects)",
            f"  distinct bytes, once the lease shares objects through the download store: {tb(totals['distinct_bytes_known'])} "
            f"of known size; lower bound {tb(totals['distinct_bytes_lower_bound'])}",
        ]
    lines += [
        f"  unknown sizes: {totals['unknown_size_objects']} objects "
        f"({totals['empty_digest_objects']} declare the digest of zero bytes), {totals['units_of_unknown_size']} units",
        f"  units with archives {totals['units_with_archives']}; Class {totals['class_kinds']}",
    ]
    legacy = manifest.get("legacy_accession_workspaces") or []
    if legacy:
        lines.append(
            f"  planned beside an earlier accession-level workspace, left as it is: {len(legacy)} accessions "
            f"({', '.join(legacy[:5])}{', ...' if len(legacy) > 5 else ''})"
        )
    annotation = manifest.get("annotation")
    if isinstance(annotation, Mapping) and isinstance(annotation.get("statement"), list):
        lines += [str(line) for line in annotation["statement"]]
    else:
        lines.append("  libraries and annotation: not stated (the manifest was planned before the plan stated them)")
    lines += download_only_text(manifest)
    lines += polarity_split_text(manifest)
    lines += curated_selection_text(manifest)
    lines += template_pin_text(manifest)
    lines += correction["statement"]
    lines.append(multi_energy_aif_text((manifest.get("pins") or {}).get("console") or {}))
    lines.append(f"  manifest digest {digest}")
    return "\n".join(lines)


def download_only_text(manifest: Mapping[str, Any]) -> list[str]:
    """What the summary says of the download-only units (plan --download-only-held, 2026-11-19): how many, their bytes
    apart from the run units', that their raw data are kept, what the approval covers for them, and per unit why."""
    held = [unit for unit in manifest.get("units") or [] if unit.get("download_only")]
    if not held:
        return []
    block = (manifest.get("totals") or {}).get("download_only") or {}
    lower = " at least" if block.get("units_of_unknown_size") else ""
    lines = [
        f"  DOWNLOAD-ONLY {len(held)} unit(s), run units {len(manifest['units']) - len(held)}: "
        + str((manifest.get("selection") or {}).get("download_only_rule") or DOWNLOAD_ONLY_RULE),
        f"    download-only bytes:{lower} {block.get('distinct_bytes_known', 0) / 1000**4:.2f} TB distinct of known size "
        f"({block.get('distinct_objects', 0)} objects, {block.get('shared_with_run_units', 0)} shared with run units), "
        f"{block.get('per_unit_known_bytes', 0) / 1000**4:.2f} TB per unit; their raw data are KEPT whatever the "
        "campaign's retention",
        "    approving this manifest covers boundary 1 (download) for them, and never boundary 4 (a run) or 5 (a "
        "deletion) for them",
    ]
    for reason, count in (block.get("by_plan_reason") or {}).items():
        lines.append(f"    download-only {reason}: {count}")
    for unit in held[:50]:
        lines.append(f"    {unit.get('unit_key', unit['unit_id'])}: " + ", ".join(unit["download_only"].get("reasons") or []))
    if len(held) > 50:
        lines.append(f"    ... {len(held) - 50} more (the manifest lists every one)")
    return lines


def polarity_split_text(manifest: Mapping[str, Any]) -> list[str]:
    """The POLARITY-SPLIT block of the summary: each parent, its two children and its bytes, counted once."""
    split = [unit for unit in manifest.get("units") or [] if unit.get("polarity_split")]
    if not split:
        return []
    block = (manifest.get("totals") or {}).get("polarity_split") or {}
    parents: dict[str, list[Mapping[str, Any]]] = {}
    for unit in split:
        parents.setdefault(str(unit["unit_id"]), []).append(unit)
    own = {parent for parent, children in parents.items()
           if len(children) == 1 and "partner_unit_id" in children[0]["polarity_split"]}
    lines = [
        f"POLARITY-SPLIT {block.get('parents', len(parents))} unit(s) into {block.get('children', len(split))} run units, "
        f"{block.get('parent_known_bytes', 0) / 1e12:.3f} TB known (counted once): "
        + str((manifest.get("selection") or {}).get("polarity_split_rule") or POLARITY_SPLIT_RULE),
    ]
    if own:
        lines.append(f"  own polarity: {len(own)} of them run once at their own polarity beside a partner unit over the "
                     "same files: " + str((manifest.get("selection") or {}).get("polarity_own_rule") or POLARITY_OWN_RULE))
    for parent, children in sorted(parents.items()):
        first = children[0]
        if parent in own:
            block_ = first["polarity_split"]
            lines.append(f"    {first['repository']}/{first['accession']}/{parent} -> {first.get('unit_key')} (own polarity, "
                         f"partner {block_.get('partner_unit_id') or 'none'}"
                         + (f" as {block_.get('sibling_unit_key')}" if block_.get("partner_unit_id") else "")
                         + f"; {int(first['known_bytes'] or 0) / 1e9:.2f} GB, group {first['group_id']})")
            continue
        lines.append(f"    {first['repository']}/{first['accession']}/{parent} -> "
                     + ", ".join(sorted(str(child.get("unit_key")) for child in children))
                     + f" ({int(first['known_bytes'] or 0) / 1e9:.2f} GB, group {first['group_id']})")
    return lines


def curated_selection_text(manifest: Mapping[str, Any]) -> list[str]:
    """What the summary says of a plan from triage files: how the selection was made and checked, and per unit the rows
    kept and dropped, by reason, with every flag, so the digest a person approves covers the triage itself."""
    triage = manifest.get("triage")
    reopened = manifest.get("reopened") or []
    not_again = manifest.get("reopen_not_planned") or []
    if not isinstance(triage, Mapping) and not reopened and not not_again:
        return []
    lines = []
    if isinstance(triage, Mapping):
        verdicts = Counter(str(item.get("verdict")) for item in (triage.get("accessions") or {}).values())
        lines += [
            "  CURATED SELECTION (agent triage before download, decided after stage3b stopped on 2026-11-15): each unit runs "
            "only the files its "
            "triage file keeps. A triage file is a model inference (msdial-unit-triage); scripts/validate-triage.py "
            f"(sha256 {str((triage.get('validator') or {}).get('sha256'))[:12]}) judged every accession's set "
            f"({', '.join(f'{name} {count}' for name, count in sorted(verdicts.items())) or 'none'}), and only a pass is "
            "planned (a unit out of the campaign's scope holds only itself). Approving this digest makes the selections "
            "below accepted decisions; the raw headers are "
            "reconciled against them after download, and a disagreement holds the unit for a person.",
        ]
        for unit in manifest.get("units") or []:
            chosen = unit.get("curated_selection")
            if not isinstance(chosen, Mapping):
                continue
            dropped = ", ".join(f"{reason} {count}" for reason, count in (chosen.get("rows_dropped_by_reason") or {}).items())
            # Members a unit leaves out for a reason a reader must see (P1's MS1-only runs, raw files without metadata).
            members = ", ".join(f"{reason} {count}" for reason, count in (chosen.get("members_excluded_by_reason") or {}).items()
                                if reason in ("ms1_only_no_msms", "no_sample_metadata", "other", "out_of_scope"))
            cut = unit.get("class_on_triaged_rows") or {}
            alone = unit.get(curated.CLASS_FROM_SELECTION)
            lines.append(
                f"    {unit.get('unit_key', unit['unit_id'])} ({unit['accession']}): kept {chosen.get('rows_kept')} rows"
                + (f" + {chosen['members_added']} members" if chosen.get("members_added") else "")
                + f", dropped {chosen.get('rows_dropped')}" + (f" ({dropped})" if dropped else "")
                + (f"; members left out: {members}" if members else "")
                + f"; {chosen.get('ion_mode')} {chosen.get('acquisition_mode')}"
                + (f"; flags {', '.join(chosen['flags'])}" if chosen.get("flags") else "")
                + (f"; Class after the cut {cut.get('counts_after')}" if cut.get("evaluated") else "")
                + (f"; LOST CLASSES {', '.join(cut['lost_classes'])}" if cut.get("lost_classes") and not alone else "")
                + f"; selection {str(chosen.get('selection_sha256'))[:12]}")
            if isinstance(alone, Mapping):
                lines.append(f"      NO DECLARED SAMPLE LEFT, NO CONTRAST: {alone.get('statement')}. The Catalog's Class "
                             f"{(alone.get('catalog_class') or {}).get('proposal_id')} is not saved or changed; approving "
                             f"this digest approves the one Class {alone.get('class_label')} for this unit")
    for item in reopened:
        origins = [unit["reopened_from"] for unit in manifest.get("units") or [] if unit.get("reopened_from")
                   and item.get("unit_key") in (unit["unit_id"], unit.get("unit_key"))]
        replaced = sorted({f"campaign {origin.get('campaign_id')} ({origin.get('workspace') or 'its workspace is not there'})"
                           for origin in origins if origin.get("earlier_runs")})
        parts = sorted({part for origin in origins for part in origin.get("earlier_parts") or []})
        lines.append(f"  REOPENED {item.get('unit_key')}: a done unit planned again ({item.get('reason_code')}, evidence "
                     f"{Path(str(item.get('evidence_path') or '')).name} sha256 {str(item.get('evidence_sha256'))[:12]}), into "
                     "a workspace of its own; the earlier outputs are left as they are"
                     + (f"; it replaces the run of {', '.join(replaced)}" if replaced else "")
                     + (f"; an earlier run was split into {', '.join(parts)}, and the runner holds this one if its raw headers "
                        "would split it into the same" if parts else ""))
    for item in not_again:
        lines.append(f"  REOPEN NOT PLANNED {item.get('unit_key')}: {item.get('reason')}: {item.get('detail') or 'no detail'}. "
                     "Nothing runs in its place")
    return lines


def template_pin_text(manifest: Mapping[str, Any]) -> list[str]:
    """What the summary says of the LC-MS parameter templates the units take and what holds each: one the answers of
    an ion mode name, as library:<file name>, is pinned with the libraries; the template pin holds the one the other
    modes' units take (ports.PinReader.template). The template pin was said to be the run's template for a profile
    whose answers named another (review 3)."""
    profile = manifest.get("profile") if isinstance(manifest.get("profile"), Mapping) else None
    answered = {mode: str(value) for mode, value in answered_templates(profile).items()}
    lines = []
    for value in sorted(set(answered.values())):
        modes = " and ".join(mode for mode in ION_MODES if answered.get(mode) == value)
        name = _one_library(value)
        lines.append(f"  LC-MS parameter template of {modes} units {name}, which the answers name, pinned as a library "
                     "by its sha256: a change to it pauses the campaign before the next unit or Console start" if name
                     else f"  LC-MS parameter template of {modes} units {value}, which the answers name other than as "
                     "library:<file name>: NOT PINNED, so the plan is not approvable")
    others = [mode for mode in ION_MODES if mode not in answered]
    if not others:
        return lines
    template = (manifest.get("pins") or {}).get("template") or {}
    whom = f" of {' and '.join(others)} units" if answered else ""
    if template.get("sha256"):
        lines.append(f"  LC-MS parameter template{whom} {template.get('name')}"
                     f"{TEMPLATE_WHOSE.get(str(template.get('named_by')), '')}, pinned by its sha256 "
                     f"{str(template['sha256'])[:12]}...: a change to it pauses the campaign before the next unit or "
                     "Console start")
    else:
        lines.append(f"  LC-MS parameter template{whom}: not pinned, so a change to it is seen only by LIB-2, unit by unit")
    return lines


def manifest_automatic_rt_correction(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """The manifest's automatic RT correction record (automatic_rt_correction_record), as the plan wrote it; for a
    manifest planned before the record, made from its recorded policy, which overrides it does not say."""
    record = manifest.get("automatic_rt_correction")
    if isinstance(record, Mapping) and isinstance(record.get("statement"), list):
        return dict(record)
    return automatic_rt_correction_record(manifest.get("policy"), manifest.get("profile"), manifest.get("policy_overrides"))


def multi_energy_aif_text(console: Mapping[str, Any]) -> str:
    """What the pinned Console means for a multi-energy AIF unit, as its pin records Interactive's probe for
    MsdialWorkbench #825 (ports.PinReader, multi_energy_aif). Never a reason to refuse the plan: without #825
    Interactive holds such a unit, which is correct, and with it Interactive runs it as AIF."""
    record = console.get("multi_energy_aif")
    if not isinstance(record, Mapping):
        return ("  multi-energy AIF: not probed (the pinned Interactive predates 0.5.34), so such units are held "
                f"({policy.HOLD_FOR_CONSOLE})")
    if record.get("available") is True:
        return ("  multi-energy AIF: the pinned Console has MsdialWorkbench #825, so a unit whose AIF inputs record the "
                f"same energies, more than one, runs as AIF ({policy.AIF_MULTI_CE_RULE})")
    return (f"  multi-energy AIF: the pinned Console has no MsdialWorkbench #825 (probe {record.get('probe') or 'none'}), "
            f"so such units are held ({policy.HOLD_FOR_CONSOLE})")
