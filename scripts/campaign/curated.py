"""Curated selection: the frozen triage files a campaign plans from, and the records it keeps of them.

WHY THIS EXISTS. On 2026-11-15 the stage3b campaign was stopped: every unit of a multi-unit accession had run on
the whole study's files. The author approved an agent-based triage before download (the msdial-unit-triage skill,
schemas/msdial-unit-triage.v1.json, scripts/validate-triage.py). This module is the runner's side of it: it reads
the triage files of a campaign (<campaign dir>\\triage\\<accession>\\<unit_id>.json), has the validator judge each
accession's set, and turns a passing triage into the fields a plan manifest carries, so the digest a person approves
covers the selection itself (docs/llm-assisted-curation.md, section 2.5).

WHAT IT NEVER DOES. It runs no model and imports no model client: everything here is deterministic over files and
their sha256, which is what lets scripts/replay-campaign.py rebuild a unit's MS-DIAL inputs from the frozen decision
files without any LLM. It writes nothing but the review log entries and the decision ledger export it is asked to
append, and the polarity-split children plan --polarity-split derives (write_polarity_split_children, beside the
campaign's handoff copies); it never edits a triage file, a handoff or a Catalog.

LAYOUT OF ONE ACCESSION (the framework's section 2.1):

    <triage dir>\\<accession>\\
        <unit_id>.json            the payload (msdial-unit-triage.v1 or v2); a revision is <unit_id>.r<N>.json
        <unit_id>.record.json     the decision record (envelope), when one was written
        inputs\\                   what the agent read: the Catalog handoffs (<unit_id>\\handoff.json and
                                  samples.json) or a catalog.json, and the archive listing(s) (*.tsv)
        review-log.jsonl          append only, hash chained

THE SELECTION (msdial-selection-canonical.v1, WS0 decision 1). docs/llm-assisted-curation.md section 3.1 is normative,
and Interactive 0.5.69 implements it as msdial_app.curated_selection.selection_canonical. This module carries a copy of
that reference implementation unchanged (selection_canonical, selection_sha256, parse_archive_listing below), so the
plan and scripts/replay-campaign.py run without importing Interactive; tests/test_campaign_interactive_integration.py
asserts that the copy gives Interactive's value and the doc's two worked-example hashes. crc32 and size come only from
the archive listing(s) the unit's decision record binds (its inputs[] with role archive_listing, merged in order),
never from the triage and never from a download; without a record, or a record binding none, both are null. Interactive
compares the selection_sha256 the approved manifest names with its own before any byte moves
(curated_selection_selection_mismatch), so the plan must compute it exactly as Interactive does. The analysis inputs
are what Interactive declares from the selection ({kind: "file", path: member_path, sample_id, archive}, sorted by
path); their sha256 is analysis_inputs_sha256, the runner's own record. A third party recomputes both from the
released files.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

TRIAGE_SCHEMAS = ("msdial-unit-triage.v1", "msdial-unit-triage.v2")
VALIDATOR = Path(__file__).resolve().parent.parent / "validate-triage.py"
SELECTION_SCHEMA = "msdial-curated-selection.v1"
REOPEN_SCHEMA = "msdial-campaign-reopen.v1"
REVIEW_LOG = "review-log.jsonl"
DECISION_LEDGER = "decision-ledger.jsonl"

# The reasons a plan from triage files leaves a unit out (plan.TRIAGE_EXCLUSION_REASONS reads them).
TRIAGE_MISSING = "triage_missing"
TRIAGE_NOT_PASS = "triage_not_pass"
TRIAGE_UNREADABLE = "triage_unreadable"
TRIAGE_MEMBER_UNRESOLVED = "triage_member_unresolved"
# The triage's decision record names another payload, or an input it binds (an archive listing, the Catalog handoff)
# is missing or holds other bytes: Interactive refuses such a unit (curated_selection_record_mismatch), so the plan
# leaves it out before a person approves it.
TRIAGE_RECORD_MISMATCH = "triage_record_mismatch"
CLASS_CONTRAST_LOST = "class_contrast_lost_after_triage"
# The triage left the unit out by the policy of 2026-11-18 (status excluded: no file with product-ion spectra once its
# MS1-only files are left out, no raw file in the deposit, or byte-identical copies under two arms' folders until a
# post-download reassignment exists); the detail names the triage's own reason (UNIT_EXCLUSION_REASONS).
TRIAGE_UNIT_EXCLUDED = "triage_unit_excluded"
UNIT_EXCLUSION_REASONS = ("no_product_ion_files", "no_files", "shared_content_unassigned")
EXCLUSION_REASONS = (TRIAGE_MISSING, TRIAGE_UNREADABLE, TRIAGE_NOT_PASS, TRIAGE_MEMBER_UNRESOLVED, TRIAGE_RECORD_MISMATCH,
                     CLASS_CONTRAST_LOST, TRIAGE_UNIT_EXCLUDED)
SELECTION_CANONICAL_FORM = "msdial-selection-canonical.v1"
ANALYSIS_CSV_CANONICAL_FORM = "msdial-analysis-csv-canonical.v1"
# The review log's kinds and the fields each carries (docs/llm-assisted-curation.md section 2.4, WS0 decision 8). The
# runner writes only digest_approval and person_answer; the gate and header verdicts are ledger events, never here.
REVIEW_LOG_KINDS = {
    "validator_verdict": ("tool", "code_commit", "verdict", "findings_sha256", "findings"),
    "person_answer": ("by", "question_code", "answer", "channel"),
    "revision": ("supersedes", "new_decision_id", "cause"),
    "digest_approval": ("manifest_digest", "approval_id", "by"),
}

REVIEW_LOG_OPTIONAL_FIELDS = {"person_answer": ("header_event", "header_event_derivation", "acquisition_acceptance")}

# The kinds of campaign event that make up the decision ledger, and the standing of what each records
# (docs/llm-assisted-curation.md; the integration contract's B6). An event's detail carries its own standing.
SOURCE_FACT, MODEL_INFERENCE, DETERMINISTIC_CHECK, ACCEPTED_DECISION, PERSON_ANSWER = (
    "source_fact", "model_inference", "deterministic_check", "accepted_decision", "person_answer")
STANDINGS = (SOURCE_FACT, MODEL_INFERENCE, DETERMINISTIC_CHECK, ACCEPTED_DECISION, PERSON_ANSWER)
DECISION_KINDS = (
    "triage_recorded", "triage_validated", "manifest_approved", "unit_reopened", "triage_checked",
    "curated_selection_applied", "header_reconciliation", "cross_unit_verdict", "terminal_refusal", "person_answer",
    # A download-only unit (plan --download-only-held, 2026-11-19): planned so under the approval, and kept once downloaded.
    "download_only_planned", "download_only_kept",
    # A polarity-split child (plan --polarity-split, 2026-11-19): planned so under the approval, linked to its parent.
    "polarity_split_planned", "person_separation_planned",
)
# The fields of a person_answer (a named person's answer to a question the triage or a gate raised): only a request
# that carries a question_code and a named person becomes one (WS0 decision 8).
PERSON_ANSWER_CHANNEL = "conversation"

_NON_SAMPLE_CLASS = re.compile(r"(?i)^(blank|blk|qc|pooled[ _-]?qc|pool|solvent|system[ _-]?blank|all)s?$")
_REASON_CODE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
_REVISION = re.compile(r"^(?P<unit>.+)\.r(?P<n>[0-9]+)\.json$")


class TriageError(ValueError):
    """A triage file or directory that cannot be read as the contract says."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(Path(path).read_bytes())


def canonical(value: Any) -> bytes:
    """Sorted keys, no spaces, UTF-8: the serialisation every digest here is taken over."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _norm(path: str) -> str:
    return str(path or "").replace("\\", "/").strip("/")


# ---- reading one accession --------------------------------------------------------------------------------------

def payload_path(accession_dir: Path, unit_id: str) -> Path | None:
    """The unit's current payload: <unit_id>.json, or its highest revision <unit_id>.r<N>.json. None when absent."""
    base = accession_dir / f"{unit_id}.json"
    revisions = []
    for path in accession_dir.glob(f"{unit_id}.r*.json"):
        match = _REVISION.match(path.name)
        if match and match.group("unit") == unit_id and not path.name.endswith(".record.json"):
            revisions.append((int(match.group("n")), path))
    if revisions:
        return max(revisions)[1]
    return base if base.is_file() else None


def record_path(payload: Path) -> Path:
    """The decision record (envelope) beside a payload: <name>.record.json."""
    return payload.with_name(payload.name[: -len(".json")] + ".record.json")


def review_log_head(accession_dir: Path) -> str | None:
    """sha256 of the review log's last line (its bytes without the newline), or None when there is no entry."""
    path = accession_dir / REVIEW_LOG
    if not path.is_file():
        return None
    lines = [line for line in path.read_bytes().split(b"\n") if line.strip()]
    return sha256_bytes(lines[-1]) if lines else None


def accession_sources(accession_dir: Path) -> tuple[Path | None, list[Path]]:
    """(the Catalog source for the validator's --catalog, the archive listings) the accession's inputs\\ hold.

    The Catalog source is inputs\\ itself where it holds <unit_id>\\handoff.json (the handoffs the agent read,
    byte for byte), else inputs\\catalog.json (the eval fixtures' shape); the listings are inputs\\*.tsv."""
    inputs = accession_dir / "inputs"
    if not inputs.is_dir():
        return None, []
    catalog: Path | None = None
    if any(inputs.glob("*/handoff.json")):
        catalog = inputs
    elif (inputs / "catalog.json").is_file():
        catalog = inputs / "catalog.json"
    return catalog, sorted(inputs.glob("*.tsv"))


# ---- msdial-selection-canonical.v1: a copy of the doc's section 3.1 reference implementation ---------------------
# Kept as Interactive 0.5.69 has it (msdial_app.curated_selection), so that the plan, the runner, Interactive and
# replay-campaign.py give one value for one unit. Do not edit one side alone: the integration tests compare the two.

def canonical_json(value: Any) -> bytes:
    """Sorted keys, no spaces, UTF-8, no ASCII escaping: the one form every selection hash is taken over."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _selection_member(path: Any) -> str:
    return str(path or "").replace("\\", "/").strip().strip("/")


def _child_of(triage: Mapping[str, Any], child_key: str) -> dict[str, Any] | None:
    for child in triage.get("children") or []:
        if isinstance(child, dict) and str(child.get("child_key") or "") == child_key:
            return child
    return None


def _listed_member(listing: Mapping[str, Mapping[str, Any]], member: Any, archive: Any) -> Mapping[str, Any]:
    """What the listing says of a member: the named archive's own row where several archives hold the path, else the
    path's (parse_archive_listing). {} for an archive the listing does not have for a path whose archives differ, so
    that one archive's content is never stated under another's name."""
    listed = listing.get(_selection_member(member).casefold()) or {}
    others = listed.get("other_archives") or {}
    named = str(archive or "").casefold()
    if not named or named == str(listed.get("archive") or "").casefold():
        return listed
    if named in others:
        return others[named]
    content = (listed.get("crc32"), listed.get("size"))
    return listed if all((row.get("crc32"), row.get("size")) == content for row in others.values()) else {}


def selection_canonical(
    triage: Mapping[str, Any],
    listing: Mapping[str, Mapping[str, Any]] | None = None,
    child: Mapping[str, Any] | str | None = None,
) -> list[dict[str, Any]]:
    """The selection in SELECTION_CANONICAL_FORM (docs/llm-assisted-curation.md section 3.1): every item the triage keeps,
    its rows[] and its added_members[], one entry each, {unit_id (bare, also for a child), child_key, member_path,
    archive_name, crc32 and size (from `listing` only), sample_row_index}, sorted by unit_id, child_key (null as ''),
    member_path, sample_row_index (null as -1), then canonical JSON.

    `listing` is {case-folded member path: {archive, crc32, size}} from the decision record's archive listing(s)
    (record_inputs); {} or None when it binds none. `child` is one item of triage["children"], its child_key (an
    unknown key raises ValueError), or None for the whole unit."""
    if isinstance(listing, str):
        raise TypeError("selection_canonical(triage, listing, child): listing is a mapping, not a child key.")
    listing = listing or {}
    if isinstance(child, str):
        if not child:
            child = None
        else:
            found = _child_of(triage, child)
            if found is None:
                raise ValueError(f"The triage has no child {child!r}.")
            child = found
    child_key = None if child is None else str(child["child_key"])
    allowed = None if child is None else {_selection_member(p).casefold() for p in child.get("member_paths") or []}
    kept = [(item, item.get("row_index")) for item in triage.get("rows") or []]
    kept += [(item, None) for item in triage.get("added_members") or []]
    entries = []
    for item, row_index in kept:
        member = _selection_member(item.get("member_path"))
        if allowed is not None and member.casefold() not in allowed:
            continue
        listed = _listed_member(listing, member, item.get("archive"))
        crc32, size = listed.get("crc32"), listed.get("size")
        entries.append({
            "unit_id": str(triage["unit_id"]),
            "child_key": child_key,
            "member_path": member or None,
            "archive_name": item.get("archive") or listed.get("archive") or None,
            "crc32": None if crc32 in (None, "") else str(crc32).upper().zfill(8),
            "size": None if size in (None, "") else int(size),
            "sample_row_index": None if row_index is None else int(row_index),
        })
    return sorted(entries, key=lambda e: (e["unit_id"], e["child_key"] or "", e["member_path"] or "",
                                          -1 if e["sample_row_index"] is None else e["sample_row_index"],
                                          canonical_json(e)))


def selection_sha256(
    triage: Mapping[str, Any],
    listing: Mapping[str, Mapping[str, Any]] | None = None,
    child: Mapping[str, Any] | str | None = None,
) -> str:
    """sha256 of the canonical JSON of selection_canonical(triage, listing, child)."""
    return sha256_bytes(canonical_json(selection_canonical(triage, listing, child)))


def parse_archive_listing(data: bytes, listing: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """An archive listing TSV (columns archive, path, size, crc32; others ignored) as selection_canonical reads it:
    {case-folded member path: {archive, crc32, size}}. The first row of a path wins; the row another archive has for
    that path is kept beside it, in its other_archives by that archive's case-folded name. `listing` is extended in
    place when given (a record binding one listing per archive). Raises ValueError for a size that is not a whole
    number."""
    found: dict[str, dict[str, Any]] = listing if listing is not None else {}
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")), delimiter="\t")
    for record in reader:
        member = _selection_member(record.get("path"))
        if not member:
            continue
        size = str(record.get("size") or "").strip()
        if size and not size.isdigit():
            raise ValueError(f"The archive listing gives size {size!r} for {member}.")
        row = {
            "archive": str(record.get("archive") or "").strip() or None,
            "crc32": str(record.get("crc32") or "").strip() or None,
            "size": int(size) if size else None,
        }
        first = found.setdefault(member.casefold(), row)
        archive = str(row["archive"] or "").casefold()
        if archive and archive != str(first["archive"] or "").casefold():
            first.setdefault("other_archives", {}).setdefault(archive, row)
    return found


_ABSOLUTE_CELL = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)")


def _canonical_cell(cell: str, raw_directory: str) -> str:
    text = cell.strip()
    if not _ABSOLUTE_CELL.match(text) or not raw_directory:
        return cell
    path = text.replace("\\", "/")
    raw = str(raw_directory).replace("\\", "/").rstrip("/")
    unit = raw.rsplit("/", 1)[0] if "/" in raw else raw
    if path.casefold() == raw.casefold():
        return "."
    if path.casefold().startswith(raw.casefold() + "/"):
        return path[len(raw) + 1:]
    if path.casefold().startswith(unit.casefold() + "/"):
        return "../" + path[len(unit) + 1:]
    return "<external>/" + path.rsplit("/", 1)[-1]


def canonical_analysis_csv(data: bytes, raw_directory: str) -> bytes:
    """An analysis CSV in ANALYSIS_CSV_CANONICAL_FORM (section 3.2), as Interactive 0.5.69 computes it: every absolute
    path relative to the unit's raw directory (elsewhere in the unit workspace as ../<path>, outside it as
    <external>/<name>), forward slashes, blank lines dropped, LF, UTF-8 without a byte-order mark; cells split on ','."""
    text = data.decode("utf-8-sig")
    lines = [",".join(_canonical_cell(cell, raw_directory) for cell in line.split(","))
             for line in text.splitlines() if line.strip()]
    return ("\n".join(lines) + "\n").encode("utf-8")


# ---- the decision record a triage is bound to -----------------------------------------------------------------------

def record_inputs(record: Path, triage_sha256: str) -> dict[str, Any]:
    """What a decision record (msdial-llm-decision-record.v1) binds, read as Interactive reads it
    (curated_selection.read_decision_record): {listing, archive_listings [{path, sha256, entries}], catalog_handoff
    ({path, sha256} or None), sha256, problem}. `problem` is "" where the record holds; otherwise it says why Interactive
    would refuse the unit (curated_selection_record_mismatch): a record that is not JSON, names another payload, or binds
    an input that is missing or holds other bytes. Inputs are read relative to the record's own directory."""
    out: dict[str, Any] = {"listing": {}, "archive_listings": [], "catalog_handoff": None, "sha256": None, "problem": ""}
    try:
        data = Path(record).read_bytes()
        value = json.loads(data.decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return {**out, "problem": f"the decision record {Path(record).name} cannot be read as JSON: {error}"}
    out["sha256"] = sha256_bytes(data)
    if not isinstance(value, dict):
        return {**out, "problem": f"the decision record {Path(record).name} is not one JSON object"}
    payload = value.get("payload") if isinstance(value.get("payload"), dict) else {}
    named = str(payload.get("sha256") or "").strip().casefold()
    if named != triage_sha256:
        return {**out, "problem": f"the decision record {Path(record).name} names payload {named or '(none)'}, not the "
                                  f"triage's {triage_sha256}"}
    listing: dict[str, dict[str, Any]] = {}
    for item in [entry for entry in value.get("inputs") or [] if isinstance(entry, dict)]:
        role = str(item.get("role") or "")
        if role not in ("archive_listing", "catalog_handoff"):
            continue
        text = str(item.get("path") or "").strip()
        expected = str(item.get("sha256") or "").strip().casefold()
        if not text or not expected:
            return {**out, "problem": f"the decision record binds a {role} input without a path and sha256"}
        location = Path(text) if Path(text).is_absolute() else Path(record).parent / text
        if role == "catalog_handoff":
            # Resolved, and read only where Interactive compares a handoff copy with it; recorded here as named.
            out["catalog_handoff"] = {"path": text, "sha256": expected}
            continue
        try:
            content = location.read_bytes()
        except OSError as error:
            return {**out, "problem": f"the archive listing {text} the decision record binds cannot be read: {error}"}
        if sha256_bytes(content) != expected:
            return {**out, "problem": f"the archive listing {text} hashes to {sha256_bytes(content)}; the record names {expected}"}
        before = len(listing)
        try:
            parse_archive_listing(content, listing)
        except (UnicodeDecodeError, ValueError) as error:
            return {**out, "problem": f"the archive listing {text} cannot be read: {error}"}
        out["archive_listings"].append({"path": text, "sha256": expected, "entries": len(listing) - before})
    out["listing"] = listing
    return out


# ---- paths a released record may hold ----------------------------------------------------------------------------

_ABSOLUTE_TEXT = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/(?!/))")


def portable_path(text: str, root: str | Path | None) -> str:
    """A path as a released record may hold it (WS0 decision 8, section 5.3): under `root`, relative to it with forward
    slashes; any other absolute path, <external>/<file name>; anything else as it is."""
    value = str(text or "")
    if not _ABSOLUTE_TEXT.match(value):
        return value
    path = value.replace("\\", "/")
    base = str(root or "").replace("\\", "/").rstrip("/")
    if base and (path.casefold() == base.casefold() or path.casefold().startswith(base.casefold() + "/")):
        return path[len(base):].lstrip("/") or "."
    return "<external>/" + path.rstrip("/").rsplit("/", 1)[-1]


def portable(value: Any, root: str | Path | None) -> Any:
    """`value` with every string that is an absolute path made portable (portable_path), recursively."""
    if isinstance(value, str):
        return portable_path(value, root)
    if isinstance(value, Mapping):
        return {key: portable(item, root) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [portable(item, root) for item in value]
    return value


def release_projection(manifest: Any, workspace_root: str | Path, base: str | Path,
                       libraries: Mapping[str, str] | None = None) -> Any:
    """A manifest as it is released (section 5.3, `<name>.release.json`): every absolute path under the workspace root
    made relative to `base` (the unit's directory; the campaign directory for the campaign manifest), any other path
    reduced to <external>/<file name>, and every library path named by file name and sha256 (`libraries`: {file name:
    sha256}) as <library:<name> sha256=<sha256>>. Pure."""
    root = str(workspace_root or "").replace("\\", "/").rstrip("/")
    anchor = str(base or "").replace("\\", "/").rstrip("/")
    named = {str(name).casefold(): str(sha) for name, sha in (libraries or {}).items()}

    def one(text: str) -> str:
        if not _ABSOLUTE_TEXT.match(text):
            return text
        path = text.replace("\\", "/")
        name = path.rstrip("/").rsplit("/", 1)[-1]
        if name.casefold() in named:
            return f"<library:{name} sha256={named[name.casefold()]}>"
        if root and path.casefold().startswith(root.casefold() + "/"):
            relative = os.path.relpath(path, anchor or root).replace("\\", "/")
            return relative
        return "<external>/" + name

    def walk(value: Any) -> Any:
        if isinstance(value, str):
            return one(value)
        if isinstance(value, Mapping):
            return {key: walk(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [walk(item) for item in value]
        return value

    return walk(manifest)


RELEASE_INDEX = "release-index.json"
RELEASE_INDEX_SCHEMA = "msdial-release-index.v1"

# The redaction check of section 5.3 is scripts/check-release-redaction.py; the release command calls it here, on the
# bundle it writes, and decides with its three path rules (drive letter, UNC, user profile; as text and as JSON escapes)
# which triage inputs it projects.
REDACTION_SCRIPT = Path(__file__).resolve().parent.parent / "check-release-redaction.py"
_REDACTION_MODULE: Any = None


def redaction_check() -> Any:
    """scripts/check-release-redaction.py, loaded once as a module."""
    global _REDACTION_MODULE
    if _REDACTION_MODULE is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("check_release_redaction", REDACTION_SCRIPT)
        if spec is None or spec.loader is None:
            raise TriageError(f"{REDACTION_SCRIPT.name} cannot be loaded.")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _REDACTION_MODULE = module
    return _REDACTION_MODULE


def release_redaction_findings(bundle: Path, limit: int = 20, library_names: Iterable[str] = ()) -> list[dict[str, Any]]:
    """scripts/check-release-redaction.py over every file of `bundle` (section 5.3): a drive letter, UNC or user profile
    path, a library file named with a path, and in a transcript a block from a context file or memory.
    [{file (bundle-relative), rule, at (byte offset), line}], at most `limit`."""
    return redaction_check().check_bundle(Path(bundle), library_names=library_names, limit=limit)


def _holds_absolute_path(data: bytes) -> bool:
    return bool(redaction_check().holds_absolute_path(data))


def _protected_triage_file(relative: str) -> bool:
    """A triage-directory file whose own bytes the manifest, a record or the replay binds (the payloads and their
    revisions, the decision records, the review log): it is released byte for byte, never projected."""
    name = relative.rsplit("/", 1)[-1]
    if name == REVIEW_LOG or name.endswith(".record.json"):
        return True
    return "/inputs/" not in f"/{relative}" and name.endswith(".json")


def write_release(
    *, campaign_dir: Path, out: Path, workspace_root: str | Path, approved_digest: str,
    run_manifests: Iterable[tuple[str, Path, Path]] = (), libraries: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Write the release bundle section 5.3 defines into `out` (an empty or new folder), which scripts/replay-campaign.py
    replays: campaign-manifest.release.json and units\\<unit key>\\run-manifest.release.json (release_projection, as
    canonical JSON), the triage directory the manifest names (as triage\\), decision-ledger.jsonl as it is, and
    release-index.json, which lists per manifest the sha256 of its original (checkable only here) and of its projection,
    with the digest the person approved. `run_manifests` are (unit key, run manifest path, unit workspace).

    THE TRIAGE INPUTS (WS0 decision C, 2026-11-17). The triage directory is copied byte for byte, except a JSON file
    under an inputs\\ folder that holds an absolute path: the Catalog writes its handoff's sidecar paths
    (file_manifest_path, sample_table_path, analysis_input_manifest_path) as resolved drive-letter paths, which the
    redaction check refuses. Such a file is released as its release_projection (canonical JSON, paths relative to its
    own folder or <external>/<name>) at the same path, and release-index.json's triage_inputs lists it with the sha256
    of its original bytes (the value the triage's catalog_handoff_sha256 and the decision record bind, kept with the
    original bytes on the producing machine) and of the released bytes. A payload, a decision record or the review log
    that holds an absolute path cannot be projected without breaking the hashes the replay checks, so the bundle is
    refused. Last, the whole bundle is checked by scripts/check-release-redaction.py (release_redaction_findings, with the
    pinned libraries' names); a bundle with a finding is refused and gets no release-index.json."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise TriageError(f"{out} is not empty; a release bundle is written into an empty folder.")
    entries = []
    triage_inputs: list[dict[str, Any]] = []

    def project(name: str, data: bytes, base: Path, target: str) -> None:
        value = json.loads(data.decode("utf-8-sig"))
        released = canonical_json(release_projection(value, workspace_root, base, libraries))
        path = out / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(released)
        entries.append({"name": name, "release": target, "original_sha256": "sha256:" + sha256_bytes(data),
                        "release_sha256": sha256_bytes(released)})

    manifest_path = Path(campaign_dir) / "campaign-manifest.json"
    data = manifest_path.read_bytes()
    manifest = json.loads(data.decode("utf-8-sig"))
    if "sha256:" + sha256_bytes(data) != approved_digest:
        raise TriageError("The campaign manifest differs from the approved digest.")
    project("campaign-manifest.json", data, Path(campaign_dir), "campaign-manifest.release.json")
    for unit_key, path, workspace in run_manifests:
        if Path(path).is_file():
            project(f"units/{unit_key}/run-manifest.json", Path(path).read_bytes(), Path(workspace),
                    f"units/{unit_key}/run-manifest.release.json")
    triage = Path(str((manifest.get("triage") or {}).get("directory") or ""))
    if (manifest.get("triage") or {}).get("directory") and triage.is_dir():
        for source in sorted(triage.rglob("*")):
            if not source.is_file():
                continue
            relative = source.relative_to(triage).as_posix()
            target = out / "triage" / Path(relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            data = source.read_bytes()
            if not _holds_absolute_path(data):
                target.write_bytes(data)
                continue
            if _protected_triage_file(relative) or not source.name.endswith(".json"):
                raise TriageError(
                    f"triage/{relative} holds an absolute path, and its bytes are bound as they are (a payload, a "
                    "decision record, the review log, or a file that is not JSON): it cannot be released projected; "
                    "write it again without the path.")
            try:
                value = json.loads(data.decode("utf-8-sig"))
            except (UnicodeDecodeError, ValueError) as error:
                raise TriageError(f"triage/{relative} holds an absolute path and is not JSON: {error}") from error
            released = canonical_json(release_projection(value, workspace_root, source.parent, libraries))
            target.write_bytes(released)
            triage_inputs.append({"name": f"triage/{relative}", "release": f"triage/{relative}",
                                  "original_sha256": sha256_bytes(data), "release_sha256": sha256_bytes(released),
                                  "projection": "release_projection"})
    ledger = Path(campaign_dir) / DECISION_LEDGER
    if ledger.is_file():
        (out / DECISION_LEDGER).write_bytes(ledger.read_bytes())
    findings = release_redaction_findings(out, library_names=list((libraries or {}).keys()))
    if findings:
        raise TriageError("The release bundle fails the redaction check and is not complete (no release-index.json): "
                          + "; ".join(f"{item['file']} ({item['rule']})" for item in findings[:5]))
    index = {"schema": RELEASE_INDEX_SCHEMA, "approved_manifest_digest": approved_digest, "manifests": entries,
             "triage_inputs": triage_inputs}
    (out / RELEASE_INDEX).write_bytes(canonical_json(index))
    return index


def released_triage_inputs(bundle: Path) -> dict[str, dict[str, Any]]:
    """The triage inputs a release bundle holds as projections (release-index.json triage_inputs), by bundle-relative
    path: {name, release, original_sha256, release_sha256}. {} for a campaign directory or a bundle without any."""
    index = Path(bundle) / RELEASE_INDEX
    if not index.is_file():
        return {}
    value = json.loads(index.read_text(encoding="utf-8-sig"))
    return {str(item["release"]): dict(item) for item in value.get("triage_inputs") or []
            if isinstance(item, Mapping) and item.get("release")}


def released_catalog(bundle: Path, accession_dir: Path) -> tuple[dict[str, Any] | None, list[str]]:
    """For an accession of a release bundle whose inputs\\<unit_id>\\handoff.json were released as projections: the
    catalog.json form of the same Catalog rows (validate-triage --catalog reads it as it reads a handoffs directory),
    each projected handoff's sha256 the original's that the release index names, once its released bytes are checked
    against the index's release_sha256. (None, []) where nothing was projected; (None, problems) where a released
    projection is not the bytes the index names (the replay then differs; the original's sha256 is never taken on
    trust)."""
    bundle = Path(bundle)
    projected = released_triage_inputs(bundle)
    inputs = Path(accession_dir) / "inputs"
    handoffs = sorted(inputs.glob("*/handoff.json")) if inputs.is_dir() else []
    # A triage folder outside the bundle (a campaign directory replayed with its triage kept elsewhere) holds nothing
    # released as a projection: its handoffs are read as they are, never refused for where they are.
    named = {path: (projected.get(path.relative_to(bundle).as_posix()) if path.is_relative_to(bundle) else None)
             for path in handoffs}
    if not any(named.values()):
        return None, []
    units, problems = [], []
    for path, entry in named.items():
        data = path.read_bytes()
        if entry is not None and sha256_bytes(data) != str(entry.get("release_sha256") or ""):
            problems.append(f"{path.relative_to(bundle).as_posix()} hashes to {sha256_bytes(data)}, not the release "
                            f"index's {entry.get('release_sha256')}")
            continue
        value = json.loads(data.decode("utf-8-sig"))
        technical = value.get("technical_settings") or {}
        units.append({"unit_id": path.parent.name, "rows": handoff_rows(path),
                      "declared": {key: technical.get(key) for key in ("chromatography", "ion_mode", "acquisition_mode")},
                      "handoff_sha256": str(entry["original_sha256"]) if entry is not None else sha256_bytes(data),
                      "accession": value.get("accession")})
    return ({"units": units} if not problems else None), problems


def catalog_rows(catalog: Path | None, unit_id: str) -> list[dict[str, Any]] | None:
    """The unit's Catalog sample rows as the triage was made against them, or None when the source has none."""
    if catalog is None:
        return None
    if catalog.is_dir():
        unit_dir = catalog / unit_id
        if not (unit_dir / "handoff.json").is_file():
            return None
        return handoff_rows(unit_dir / "handoff.json")
    data = json.loads(catalog.read_text(encoding="utf-8"))
    for unit in data.get("units") or []:
        if unit.get("unit_id") == unit_id:
            return list(unit.get("rows") or [])
    return None


# ---- the triaged handoff against the one taken at run time (WS0 decision F, 2026-11-17) -----------------------------
# Interactive 0.5.69's curated_selection.verify_handoff_copy binds the handoff a runner passes to the triaged original by
# value. Decision F (superseding decision A's ratification-only scope): the triage binds the evidence it read; the Class
# binds through its own ratification. The triage runs before any Class is saved (it reads the Catalog's rows, files and
# listing, never the Class), so the handoff it names normally carries no Class or an unratified one, and this runner's
# boundary-3 save (_state_pending) settles and ratifies the Class afterwards. So the comparison leaves out what the
# Class decides, exactly as msdial_repository_catalog's msdial_catalog_reanalysis_handoff derives it (4ffa0ff):
#
# - "keys": the whole class_proposal object (the proposal, assignments, contrast, status, ratification, ratified_by);
# - "blocking_reason_codes": the blocking_reasons codes the builder adds from the Class alone. blocking_reasons is
#   compared with only these removed: any other code (technical_metadata:*, analysis_input:*, an unknown
#   class_proposal:*) appearing or disappearing is still a difference;
# - "readiness_keys": next_action and ready_for_download_planning, left out only where the remaining (non-Class)
#   blocking_reasons are equal on both sides, and compared like any key otherwise.
#
# Everything else is compared: the files, the sample rows, the technical settings, the sidecars' contents, the unit and
# accession, every other top-level key. HANDOFF_COPY_REWRITTEN_KEYS and HANDOFF_CLASS_KEYS are Interactive's, copied
# so the runner decides at its handoff step exactly what Interactive will decide at the download;
# tests/test_campaign_interactive_integration.py asserts both equal Interactive's own. The Class itself is bound by
# class_binding below (the copy's proposal is the approved one, accepted and ratified under this campaign's approval)
# and by _state_pending's class-digest drift stop.
HANDOFF_COPY_REWRITTEN_KEYS = ("file_manifest_path", "sample_table_path", "analysis_input_manifest_path")
HANDOFF_CLASS_KEYS: dict[str, tuple[str, ...]] = {
    "keys": ("class_proposal",),
    "blocking_reason_codes": ("class_proposal:missing", "class_proposal:not_accepted", "class_proposal:other_unit"),
    "readiness_keys": ("next_action", "ready_for_download_planning"),
}


def handoff_class_split(blocking_reasons: Any) -> tuple[Any, list[str]]:
    """blocking_reasons without the Class-derived codes (HANDOFF_CLASS_KEYS), and those codes in their order. A value
    that is not a list is returned as it is, with no Class code: it is compared whole (as in Interactive)."""
    if not isinstance(blocking_reasons, list):
        return blocking_reasons, []
    codes = set(HANDOFF_CLASS_KEYS["blocking_reason_codes"])
    return ([item for item in blocking_reasons if str(item) not in codes],
            [str(item) for item in blocking_reasons if str(item) in codes])


def handoff_differing_keys(original: Mapping[str, Any], copy: Mapping[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """The top-level keys in which `copy` is not `original` as a triage binds it, and the Class record: Interactive's
    curated_selection.handoff_differing_keys, the same rule over the same keys. The record is {excluded_keys,
    excluded_blocking_reason_codes, readiness_keys, readiness_left_out, original, copy (each {class_proposal,
    class_blocking_reasons, and the readiness keys' values}), differs (whether the two class_proposal values differ)}.
    Pure; the sidecars are handoff_difference's."""
    left_out = set(HANDOFF_COPY_REWRITTEN_KEYS) | set(HANDOFF_CLASS_KEYS["keys"])
    readiness = HANDOFF_CLASS_KEYS["readiness_keys"]
    original_rest, original_codes = handoff_class_split(original.get("blocking_reasons"))
    copy_rest, copy_codes = handoff_class_split(copy.get("blocking_reasons"))
    readiness_left_out = canonical_json(original_rest) == canonical_json(copy_rest)
    differing: list[str] = []
    for key in sorted((set(original) | set(copy)) - left_out):
        if key in readiness and readiness_left_out:
            continue
        same = (readiness_left_out if key == "blocking_reasons"
                else canonical_json(original.get(key)) == canonical_json(copy.get(key)))
        if not same:
            differing.append(key)

    def side(handoff: Mapping[str, Any], codes: list[str]) -> dict[str, Any]:
        return {"class_proposal": handoff.get("class_proposal"), "class_blocking_reasons": codes,
                **{key: handoff.get(key) for key in readiness}}

    return differing, {
        "excluded_keys": list(HANDOFF_CLASS_KEYS["keys"]),
        "excluded_blocking_reason_codes": list(HANDOFF_CLASS_KEYS["blocking_reason_codes"]),
        "readiness_keys": list(readiness),
        "readiness_left_out": readiness_left_out,
        "original": side(original, original_codes),
        "copy": side(copy, copy_codes),
        "differs": canonical_json(original.get("class_proposal")) != canonical_json(copy.get("class_proposal")),
    }


def _sidecar_value(value: Any) -> tuple[str | None, bytes | None]:
    text = str(value or "").strip()
    path = Path(text).expanduser() if text else None
    if path is None or not path.is_file():
        return None, None
    content = path.read_bytes()
    try:
        return sha256_bytes(content), canonical_json(json.loads(content.decode("utf-8-sig")))
    except (UnicodeDecodeError, ValueError):
        return sha256_bytes(content), content


def handoff_difference(triaged: Path, current: Path) -> dict[str, Any]:
    """Whether the handoff taken now is the triaged one in every value Interactive compares (verify_handoff_copy):
    {"same", "differing_keys", "sidecar" (the first sidecar whose contents differ or is missing on a side, or None),
    "problem", "class" (handoff_differing_keys's record, or None where a handoff cannot be read)}. Pure over the two
    files and their sidecars."""
    out: dict[str, Any] = {"same": False, "differing_keys": [], "sidecar": None, "problem": "", "class": None}
    try:
        original = json.loads(Path(triaged).read_bytes().decode("utf-8-sig"))
        now = json.loads(Path(current).read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return {**out, "problem": f"a handoff cannot be read: {type(error).__name__}"}
    if not isinstance(original, dict) or not isinstance(now, dict):
        return {**out, "problem": "a handoff is not one JSON object"}
    out["differing_keys"], out["class"] = handoff_differing_keys(original, now)
    for key in HANDOFF_COPY_REWRITTEN_KEYS:
        if not (original.get(key) or now.get(key)):
            continue
        _sha, original_value = _sidecar_value(original.get(key))
        _sha, now_value = _sidecar_value(now.get(key))
        if original_value is None or now_value is None or original_value != now_value:
            out["sidecar"] = key
            out["problem"] = f"the {key} sidecar " + ("is missing on a side" if original_value is None or now_value is None
                                                      else "holds other contents")
            break
    out["same"] = not out["differing_keys"] and out["sidecar"] is None and not out["problem"]
    return out


# What the runner's boundary-3 save (_state_pending) passes as the ratification, and so what the copy's Class must
# carry (msdial_repository_catalog's ratification_record stores them as passed): the approval, the manifest digest,
# the authorization and the campaign. The proposal id is checked against the approved Class digest.
CLASS_RATIFICATION_KEYS = ("approval_id", "manifest_digest", "authorization_sha256", "campaign_id")
ACCEPTED_CLASS_STATUS = "accepted"


def class_binding(handoff: Mapping[str, Any], *, unit_id: str, approved_proposal_id: str,
                  ratification: Mapping[str, Any]) -> dict[str, Any]:
    """Whether the Class a handoff copy carries is the one this campaign ratified (WS0 decision F): the approved
    proposal (its id is the approved Class digest), saved for this unit, accepted, and ratified under this campaign's
    approval (ratified_by and the ratification record name it), a ratified abstention included. Returns {"bound",
    "reason", "detail", ...}: reason "" where bound; "class_digest_changed" for another proposal (the drift stop);
    "class_not_ratified" for no proposal, or the approved one saved for another unit, not accepted, or not ratified
    under this approval. A handoff with no class_proposal key at all (the Catalog always writes the key, null where no
    proposal is named) carries no Class either, so it is class_not_ratified too, never bound: a copy edited to drop the
    key, its class_proposal:* codes and its readiness would otherwise run with no Class and no Class blocker."""
    out: dict[str, Any] = {"bound": False, "reason": "", "detail": ""}
    if "class_proposal" not in handoff:
        return {**out, "reason": "class_not_ratified", "class_proposal_key": False,
                "detail": "the handoff carries no class_proposal key, so no Class"}
    proposal = handoff.get("class_proposal")
    if not isinstance(proposal, Mapping):
        return {**out, "reason": "class_not_ratified", "detail": "the handoff carries no Class proposal"}
    found_id = str(proposal.get("proposal_id") or "")
    if found_id != str(approved_proposal_id or ""):
        return {**out, "reason": "class_digest_changed", "approved": approved_proposal_id, "now": found_id,
                "detail": "the handoff carries a Class proposal other than the approved one"}
    problems: list[str] = []
    if str(proposal.get("unit_id") or "") != unit_id:
        problems.append(f"it was saved for unit {proposal.get('unit_id')!r}")
    if str(proposal.get("status") or "") != ACCEPTED_CLASS_STATUS:
        problems.append(f"it reads {proposal.get('status')!r}, not {ACCEPTED_CLASS_STATUS!r}")
    if str(proposal.get("ratified_by") or "") != str(ratification.get("approval_id") or ""):
        problems.append("its ratified_by is not this campaign's approval")
    record = proposal.get("ratification")
    if not isinstance(record, Mapping):
        problems.append("it carries no ratification record")
    else:
        for key in CLASS_RATIFICATION_KEYS:
            if str(record.get(key) or "") != str(ratification.get(key) or ""):
                problems.append(f"its ratification's {key} is not this campaign's")
        if str(record.get("proposal_id") or "") != found_id:
            problems.append("its ratification names another proposal")
    if problems:
        return {**out, "reason": "class_not_ratified", "problems": problems,
                "detail": "the handoff's Class is the approved proposal but is not accepted and ratified under this "
                          "campaign's approval: " + "; ".join(problems)}
    return {**out, "bound": True, "abstention": bool(isinstance(record, Mapping) and record.get("abstention"))}


def triaged_handoff_candidates(triage_path: Path, catalog_unit_id: str, record_sha256: str | None,
                               triage_sha256: str) -> list[Path]:
    """Where the bytes a triage was made from may be kept: the decision record's catalog_handoff input (read relative to
    the record, as Interactive reads it), then the accession's inputs\\<unit_id>\\handoff.json (section 2.1)."""
    found: list[Path] = []
    if record_sha256:
        record = record_path(Path(triage_path))
        named = (record_inputs(record, triage_sha256) or {}).get("catalog_handoff") if record.is_file() else None
        if isinstance(named, Mapping) and named.get("path"):
            location = Path(str(named["path"]))
            found.append(location if location.is_absolute() else record.parent / location)
    found.append(Path(triage_path).parent / "inputs" / str(catalog_unit_id) / "handoff.json")
    return found


# ---- a workspace name Interactive accepts (WS0 low, 2026-11-17) -----------------------------------------------------
# Interactive 0.5.69's repository_reanalysis.validate_workspace_unit_key, which a child (<unit_id>-<child_key>) or a
# reopened unit (<unit_key>@<campaign_id>) meets as its workspace_unit_key: checked at plan time, so a name Interactive
# would refuse at the download (a plain ValueError reply, retried as an ordinary failure) is never approved.
_WORKSPACE_UNIT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@+-]{0,127}")
_WORKSPACE_UNIT_KEY_SEPARATORS = "-_.@+"


def workspace_name_problem(name: str, catalog_unit_id: str) -> str:
    """Why Interactive would refuse `name` as the workspace of Catalog unit `catalog_unit_id`, or "" where it accepts it.
    (Interactive's reserved names all start with '_', which the first character already refuses.)"""
    text = str(name or "").strip()
    unit = str(catalog_unit_id or "").strip()
    if not _WORKSPACE_UNIT_KEY.fullmatch(text) or ".." in text or text.endswith("."):
        return (f"{text!r} is not one folder name of letters, digits and '. _ - @ +' (at most 128 characters, no '..', "
                "not ending in '.')")
    if not unit or not (text == unit or (text.startswith(unit) and text[len(unit)] in _WORKSPACE_UNIT_KEY_SEPARATORS)):
        return f"{text!r} does not start with the Catalog unit id {unit!r} and a separator"
    return ""


def handoff_rows(handoff: Path) -> list[dict[str, Any]]:
    """A handoff's sample rows: samples.json beside it, else its sample_metadata (the validator reads them so)."""
    samples = handoff.parent / "samples.json"
    if samples.is_file():
        return list(json.loads(samples.read_text(encoding="utf-8-sig")))
    data = json.loads(handoff.read_text(encoding="utf-8-sig"))
    return list(data.get("sample_metadata") or [])


def rows_sha256(rows: Sequence[Mapping[str, Any]] | None) -> str | None:
    """sha256 of the rows a triage's row_index names: [[sample_id, raw_file], ...] in handoff order.

    The validator ties every row_index to exactly these two fields (T-COVER), so two handoffs with the same rows
    are the same thing to a triage even where the Catalog rewrote other parts of the file (its paths, its Class)."""
    if rows is None:
        return None
    return sha256_bytes(canonical([[str(row.get("sample_id") or ""), str(row.get("raw_file") or "")] for row in rows]))


# ---- the validator ------------------------------------------------------------------------------------------------

def validator_sha256() -> str:
    return sha256_file(VALIDATOR)


def run_validator(accession_dir: Path, *, python: str | None = None, timeout: float = 600.0,
                  catalog_override: Path | None = None, polarity_split: Sequence[Path] = (),
                  code_root: Path | None = None) -> dict[str, Any]:
    """scripts/validate-triage.py --json on one accession's directory, with the Catalog and listings its inputs\\
    hold: {verdict, exit_code, report, report_sha256, validator_sha256, catalog_source, listings}. `catalog_override`
    is a catalog.json read in place of inputs\\ (the replay's, for a release bundle whose handoffs were released as
    projections: released_catalog). `polarity_split` names polarity-split children the validator checks in place of
    their parents' payloads (--polarity-split); `code_root` the released code the records name, read in place of git
    (--code-root).

    A verdict other than pass, a report that does not parse, or a validator that cannot run is never taken for a
    pass: verdict is "error" then, with why."""
    catalog, listings = accession_sources(accession_dir)
    if catalog_override is not None:
        catalog = Path(catalog_override)
    command = [python or sys.executable, "-I", str(VALIDATOR), str(accession_dir), "--json"]
    if catalog is not None:
        command += ["--catalog", str(catalog)]
    for listing in listings:
        command += ["--archive-listing", str(listing)]
    for child in polarity_split:
        command += ["--polarity-split", str(child)]
    if code_root is not None:
        command += ["--code-root", str(code_root)]
    record: dict[str, Any] = {
        "validator_sha256": validator_sha256(),
        "catalog_source": None if catalog is None else (
            "released_catalog" if catalog_override is not None else catalog.relative_to(accession_dir).as_posix()),
        "listings": [{"name": item.relative_to(accession_dir).as_posix(), "sha256": sha256_file(item)} for item in listings],
    }
    try:
        done = subprocess.run(command, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        return {**record, "verdict": "error", "exit_code": None, "report": None, "report_sha256": None,
                "problem": f"the validator did not run: {type(error).__name__}: {error}"}
    stdout = done.stdout or b""
    try:
        report = json.loads(stdout.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {**record, "verdict": "error", "exit_code": done.returncode, "report": None, "report_sha256": None,
                "problem": "the validator's report did not parse: " + (done.stderr or b"").decode("utf-8", "replace")[-300:]}
    verdict = str(report.get("verdict") or "error")
    expected = {"pass": 0, "hold": 1, "error": 2}.get(verdict)
    if expected is None or expected != done.returncode:
        verdict = "error"
    return {**record, "verdict": verdict, "exit_code": done.returncode, "report": report,
            "report_sha256": sha256_bytes(canonical(report))}


def finding_lines(report: Mapping[str, Any] | None, limit: int = 5) -> list[str]:
    findings = [item for item in (report or {}).get("findings") or [] if isinstance(item, Mapping)]
    lines = [f"[{item.get('level')}] {item.get('check')} {item.get('unit') or '-'}: {item.get('message')}" for item in findings[:limit]]
    if len(findings) > limit:
        lines.append(f"... {len(findings) - limit} more")
    return lines


# ---- one unit's selection -----------------------------------------------------------------------------------------

def kept_items(triage: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every file the unit keeps: its rows (with their row_index) and its added members."""
    out = []
    for row in triage.get("rows") or []:
        out.append({"member_path": row.get("member_path"), "archive": row.get("archive"), "sample_id": row.get("sample_id"),
                    "row_index": row.get("row_index"), "raw_file": row.get("raw_file"), "role": row.get("role"),
                    "ion_mode": row.get("ion_mode"), "acquisition_mode": row.get("acquisition_mode"),
                    "basis": row.get("basis"), "confidence": row.get("confidence")})
    for member in triage.get("added_members") or []:
        out.append({"member_path": member.get("member_path"), "archive": member.get("archive"), "sample_id": None,
                    "row_index": None, "raw_file": None, "role": member.get("role"), "ion_mode": member.get("ion_mode"),
                    "acquisition_mode": member.get("acquisition_mode"), "basis": member.get("basis"),
                    "confidence": member.get("confidence")})
    return out


def children(triage: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [dict(item) for item in triage.get("children") or [] if isinstance(item, Mapping)]


def in_child(item: Mapping[str, Any], child: Mapping[str, Any] | None) -> bool:
    if child is None:
        return True
    paths = {_norm(path).casefold() for path in child.get("member_paths") or []}
    return _norm(str(item.get("member_path") or "")).casefold() in paths


def selection(triage: Mapping[str, Any], listing: Mapping[str, Mapping[str, Any]] | None,
              child: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """The unit's (or one child's) selection in msdial-selection-canonical.v1 (selection_canonical)."""
    return selection_canonical(triage, listing or {}, child)


def bound_listing(payload: Path, triage_sha256: str) -> dict[str, Any]:
    """record_inputs of the decision record beside a payload (<name>.record.json), or, without one, an empty listing:
    the listing a selection is computed over is the one the record binds, never a TSV that merely lies in inputs\\."""
    record = record_path(payload)
    if not record.is_file():
        return {"listing": {}, "archive_listings": [], "catalog_handoff": None, "sha256": None, "problem": "",
                "record": None}
    return {**record_inputs(record, triage_sha256), "record": record.name}


def analysis_inputs(triage: Mapping[str, Any], child: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """What Interactive declares from the selection (the integration contract's A2): one file input per kept file."""
    inputs = [{"kind": "file", "path": _norm(str(item["member_path"])), "sample_id": item.get("sample_id"),
               "archive": item.get("archive"), "row_index": item.get("row_index")}
              for item in kept_items(triage) if item.get("member_path") and in_child(item, child)]
    return sorted(inputs, key=lambda entry: (entry["path"].casefold(), entry["path"]))


def unresolved_rows(triage: Mapping[str, Any]) -> list[str]:
    """Kept rows that name no archive member: Interactive refuses them (curated_selection_member_unresolved)."""
    return [f"row {row.get('row_index')} ({row.get('raw_file')})" for row in triage.get("rows") or [] if not row.get("member_path")]


def class_on_rows(decision: Mapping[str, Any], triage: Mapping[str, Any], child: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The approved Class cut to the kept rows (the integration contract's B2 interim): the Catalog saves a Class for
    the whole unit only, so the plan keeps that digest and records here what the cut leaves. A declared contrast that
    loses a side excludes the unit (class_contrast_lost_after_triage)."""
    assignments = decision.get("assignments")
    if not isinstance(assignments, list):
        return {"evaluated": False, "why": "the Class decision lists no assignment"}
    label_of = {str(sample): str(label) for sample, label in assignments}
    kept = [str(item["sample_id"]) for item in kept_items(triage) if item.get("sample_id") is not None and in_child(item, child)]
    before = Counter(label_of.values())
    after = Counter(label_of[sample] for sample in kept if sample in label_of)
    contrast_before = sorted(label for label in before if not _NON_SAMPLE_CLASS.match(label))
    contrast_after = sorted(label for label in after if not _NON_SAMPLE_CLASS.match(label))
    lost = sorted(set(contrast_before) - set(contrast_after))
    intact = decision.get("kind") != "proposal" or len(contrast_before) < 2 or len(contrast_after) >= 2
    return {
        "evaluated": True, "kind": decision.get("kind"),
        "counts_before": dict(sorted(before.items())), "counts_after": dict(sorted(after.items())),
        "unassigned_kept_rows": sum(1 for sample in kept if sample not in label_of),
        "lost_classes": lost, "contrast_intact": bool(intact),
    }


# THE CLASS OF A SELECTION THAT KEEPS NO DECLARED SAMPLE (2026-12-28). The approved Class names a unit's Catalog
# samples. A selection that keeps none of them that carries a Class other than a QC's or a blank's (ST001882: 49 samples
# measured in MS1 only are left out, and the pooled DDA runs, which no Catalog row names, are kept) has no side of the
# contrast left, so nothing is compared at all. Such a unit runs as an abstention does: every file in the one Class All,
# no contrast. This holds only where every kept file is known to be no declared sample's (files_beside_the_class): a kept
# row the Class does not know, a file of role sample or of no known role, or an added member a declared sample's row
# names may be such a sample under another name (ST002772: 32 of the 38 added members of its negative child are the
# negative-mode files of the 32 declared samples), and the unit is refused as before. The Catalog cannot record it (its abstention is refused where a declared factor defines a Class), so the
# decision is the campaign's: the plan derives it, says so in words, and the digest a person approves covers it; the
# runner derives it again from the Catalog's decision of that moment, and writes it, ratified under that approval, into
# the campaign's own handoff copy. The Catalog's Class is neither changed nor saved.
CLASS_FROM_SELECTION = "class_from_selection"
CLASS_FROM_SELECTION_SCHEMA = "msdial-class-from-selection.v1"
NO_DECLARED_CLASS_IN_SELECTION = "no_declared_class_in_selection"
CLASS_FROM_SELECTION_MODEL = "campaign-plan-class-from-selection"
NO_CONTRAST_CLASS = "All"
CLASS_PROPOSAL_MISSING = "class_proposal:missing"


def declared_classes(counts: Mapping[str, Any]) -> list[str]:
    """The labels of a Class count that name samples: neither a QC's nor a blank's."""
    return sorted(label for label, count in counts.items() if count and not _NON_SAMPLE_CLASS.match(label))


def keeps_no_declared_class(on_rows: Mapping[str, Any]) -> bool:
    """Whether a Class cut to the kept rows (class_on_rows) is a proposal with nothing left to compare at all: it named
    samples, and no kept row carries one of their Classes. One side lost while another stays is not this."""
    return bool(on_rows.get("evaluated") and on_rows.get("kind") == "proposal"
                and declared_classes(on_rows.get("counts_before") or {})
                and not declared_classes(on_rows.get("counts_after") or {}))


# The roles a kept file has that is no sample's; any other (sample, unknown, none) may be a declared sample's own file.
_ROLES_OF_NO_SAMPLE = ("blank", "other", "qc")


def _names_the_file(raw_file: Any, member_path: Any) -> bool:
    """Whether a Catalog row's raw_file names this archive member: its file name, or that without its container suffix, as
    a whole name in the text (a row may list several, mwTab's "x.raw RAW_FILE_NAME=x.mzML")."""
    name = str(member_path or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].casefold()
    stem = name.rsplit(".", 1)[0]
    text = str(raw_file or "").casefold()
    return any(re.search(rf"(?:^|[\s/\\=,;|\"']){re.escape(form)}(?=$|[\s/\\,;|\"']|\.[a-z0-9]+(?:$|[\s/\\,;|\"'.]))", text)
               for form in {name, stem} if form)


def files_beside_the_class(decision: Mapping[str, Any], triage: Mapping[str, Any],
                           child: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """What the files of a selection are that keeps no declared Class (keeps_no_declared_class), counted: its rows and its
    added members by role, the kept rows the Class decision does not name (a row without a sample id is one), and the
    added members the raw_file of a declared sample's row names, whichever child that row is of."""
    label_of = {str(sample): str(label) for sample, label in decision.get("assignments") or []}
    mine = [item for item in kept_items(triage) if in_child(item, child)]
    rows = [item for item in mine if item.get("row_index") is not None]
    members = [item for item in mine if item.get("row_index") is None]
    declared = [row.get("raw_file") or row.get("sample_id")
                for row in [*(triage.get("rows") or []), *(triage.get("excluded_rows") or [])]
                if str(row.get("sample_id")) in label_of and not _NON_SAMPLE_CLASS.match(label_of[str(row.get("sample_id"))])]
    return {
        "rows_by_role": dict(sorted(Counter(str(item.get("role") or "unknown") for item in rows).items())),
        "members_by_role": dict(sorted(Counter(str(item.get("role") or "unknown") for item in members).items())),
        "rows_unknown_to_the_class": sum(1 for item in rows if str(item.get("sample_id")) not in label_of),
        "members_of_declared_samples": sum(1 for item in members
                                           if any(_names_the_file(raw_file, item["member_path"]) for raw_file in declared)),
    }


def may_hold_declared_samples(files: Mapping[str, Any]) -> str:
    """Why the files of a selection that keeps no declared Class may be declared samples' all the same, or ""."""
    said = []
    if files.get("rows_unknown_to_the_class"):
        said.append(f"{files['rows_unknown_to_the_class']} kept row(s) the approved Class does not name")
    for kind, key in (("kept row(s)", "rows_by_role"), ("added member(s)", "members_by_role")):
        said += [f"{count} {kind} of role {role}" for role, count in (files.get(key) or {}).items()
                 if role not in _ROLES_OF_NO_SAMPLE]
    if files.get("members_of_declared_samples"):
        said.append(f"{files['members_of_declared_samples']} added member(s) named by the raw_file of a declared sample's row")
    return ", ".join(said)


def class_from_selection_id(*, unit_id: str, purpose: str, catalog_proposal_id: str, selection_sha256: str) -> str:
    """The id of the campaign's Class decision for such a selection: a digest of what it rests on, so another Catalog
    Class or another selection gives another id, which the runner refuses as class_digest_changed."""
    return "selection-" + sha256_bytes(canonical_json({
        "schema": CLASS_FROM_SELECTION_SCHEMA, "unit_id": unit_id, "purpose": purpose,
        "catalog_proposal_id": catalog_proposal_id, "reason": NO_DECLARED_CLASS_IN_SELECTION,
        "class_label": NO_CONTRAST_CLASS, "selection_sha256": selection_sha256,
    }))[:20]


def class_from_selection(*, unit_id: str, purpose: str, decision: Mapping[str, Any], on_rows: Mapping[str, Any],
                         selection: Mapping[str, Any], files: Mapping[str, Any]) -> dict[str, Any]:
    """What the manifest records of the Class of a unit whose selection keeps no declared sample
    (keeps_no_declared_class, and `files`, files_beside_the_class, holding none that may be one's): the decision, what it
    rests on, and the sentence a person reads before approving it."""
    problem = may_hold_declared_samples(files)
    if problem:
        raise ValueError(f"The selection of {unit_id} may keep declared samples: {problem}.")
    before = dict(on_rows.get("counts_before") or {})
    declared = declared_classes(before)

    def said(key: str) -> str:
        found = files.get(key) or {}
        return f" ({', '.join(f'{role} {count}' for role, count in found.items())})" if found else ""

    kept, added = (sum((files.get(key) or {}).values()) for key in ("rows_by_role", "members_by_role"))
    return {
        "schema": CLASS_FROM_SELECTION_SCHEMA, "kind": "abstention", "reason": NO_DECLARED_CLASS_IN_SELECTION,
        "class_label": NO_CONTRAST_CLASS,
        "proposal_id": class_from_selection_id(
            unit_id=unit_id, purpose=purpose, catalog_proposal_id=str(decision["proposal_id"]),
            selection_sha256=str(selection["selection_sha256"])),
        "selection_sha256": str(selection["selection_sha256"]),
        "catalog_class": {"proposal_id": str(decision["proposal_id"]),
                          "selected_fields": list(decision.get("selected_fields") or []),
                          "counts": before, "counts_kept": dict(on_rows.get("counts_after") or {}),
                          "unassigned_kept_rows": int(files.get("rows_unknown_to_the_class") or 0)},
        "files": {key: dict(value) if isinstance(value, Mapping) else value for key, value in files.items()},
        "statement": (
            f"the Class {', '.join(map(str, decision.get('selected_fields') or [])) or 'the Catalog declares'} "
            f"({', '.join(declared)}) names {sum(before[label] for label in declared)} sample(s), and this selection "
            f"keeps none of them: it runs on {kept} Catalog row(s) of no such Class{said('rows_by_role')} and {added} archive "
            f"member(s) the triage added{said('members_by_role')}, none of which has the role of a sample or is named by a "
            f"declared sample's row. Nothing is compared: every file is in the one Class {NO_CONTRAST_CLASS}, with no contrast"),
    }


def selection_class_proposal(block: Mapping[str, Any], *, unit_id: str, purpose: str, sample_ids: Iterable[str],
                             ratification: Mapping[str, Any], at: str) -> dict[str, Any]:
    """The Class record of class_from_selection in the Catalog's form (an accepted, ratified abstention), for the
    campaign's own handoff copy: Interactive cuts it to the kept rows and gives the added members its one label, as it
    does with an abstention of the Catalog's."""
    label, catalog_class = str(block["class_label"]), dict(block["catalog_class"])
    identifier = str(block["proposal_id"])
    return {
        "proposal_id": identifier, "unit_id": unit_id, "purpose": purpose, "selected_fields": [],
        "assignments": [{"sample_id": sample, "class_label": label, "values": {}}
                        for sample in dict.fromkeys(str(item) for item in sample_ids)],
        "rationale": f"In this unit {block['statement']}.",
        "contrast_definition": {"kind": "abstention", "reason": str(block["reason"]), "class_label": label,
                                "considered": [], "catalog_class": catalog_class,
                                "selection_sha256": str(block["selection_sha256"])},
        "model": CLASS_FROM_SELECTION_MODEL, "prompt_hash": "", "status": ACCEPTED_CLASS_STATUS,
        "warnings": [f"The run carries no contrast: every sample takes the one Class '{label}'. The Catalog's Class "
                     f"({catalog_class.get('proposal_id')}) keeps no sample in the curated selection; it was not changed."],
        "ratified_by": str(ratification.get("approval_id") or ""),
        "ratification": {"kind": "campaign_approval", "authorization_schema": "msdial-campaign-authorization.v1",
                         "boundary": 3, **dict(ratification), "proposal_id": identifier, "abstention": True,
                         "ratified_at": at},
    }


def handoff_with_class(payload: Mapping[str, Any], proposal: Mapping[str, Any]) -> dict[str, Any]:
    """A handoff the Catalog wrote with no Class, carrying `proposal`: the Class, the blocking reason it settles and the
    two readiness keys, each as msdial_catalog_reanalysis_handoff writes them for a saved Class. Nothing else changes."""
    if payload.get("class_proposal") is not None:
        raise ValueError("The handoff already carries a Class proposal; the campaign puts none in its place.")
    out = dict(payload)
    blocking = [item for item in payload.get("blocking_reasons") or [] if str(item) != CLASS_PROPOSAL_MISSING]
    out.update(class_proposal=dict(proposal), blocking_reasons=blocking, ready_for_download_planning=not blocking)
    if not blocking:
        out["next_action"] = "Pass this handoff to MS-DIAL Interactive for bounded download planning."
    return out


def _counts(items: Iterable[Mapping[str, Any]], key: str) -> dict[str, int]:
    return dict(sorted(Counter(str(item.get(key)) for item in items if item.get(key) is not None).items()))


def unit_entries(
    *, accession_dir: Path, triage_root: Path, unit_id: str, validation: Mapping[str, Any], catalog: Path | None,
    split: Mapping[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], str | None, str]:
    """(campaign unit entries, exclusion reason or None, detail) for one Catalog unit planned from its triage.

    One entry for a unit without children; one per child for a unit split into single-polarity, single-acquisition
    children, keyed <unit_id>-<child_key> as a split part is. Every entry carries the curated_selection block the
    manifest records; the plan adds the rest of the unit's fields.

    `split` ({path, relative_path, parent_path, parent_relative_path}, write_polarity_split_children) plans one
    polarity-split child in place of the parent's payload: `validation` is the validator's run with the child
    (--polarity-split), judged for this unit alone (polarity_split_verdict), and the selection binds no decision record
    beside the child, so its crc32 and size are null, as Interactive reads a triage without one."""
    beside: list[str] = []
    payload = Path(split["path"]) if split is not None else payload_path(accession_dir, unit_id)
    if payload is None:
        return [], TRIAGE_MISSING, f"no triage file {accession_dir.name}/{unit_id}.json"
    raw = payload.read_bytes()
    try:
        triage = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        return [], TRIAGE_UNREADABLE, f"{payload.name} is not readable JSON: {error}"
    if not isinstance(triage, dict) or triage.get("schema") not in TRIAGE_SCHEMAS or triage.get("unit_id") != unit_id:
        return [], TRIAGE_UNREADABLE, f"{payload.name} is not a triage of {unit_id} ({', '.join(TRIAGE_SCHEMAS)})"
    if split is not None:
        verdict, said = polarity_split_verdict(validation, unit_id)
        if verdict != "pass":
            return [], TRIAGE_NOT_PASS, (f"validate-triage.py says {verdict} for the {triage.get('unit_technical', {}).get('ion_mode')} "
                                         f"polarity-split child of {unit_id}" + (f": {said}" if said else ""))
    elif validation.get("verdict") != "pass" and not (beside := out_of_scope_units_beside(validation, unit_id)):
        said = "; ".join(finding_lines(validation.get("report"))) or str(validation.get("problem") or "")
        return [], TRIAGE_NOT_PASS, f"validate-triage.py says {validation.get('verdict')} for {accession_dir.name}" + (f": {said}" if said else "")
    if triage.get("status") == "excluded":
        exclusion = triage.get("exclusion") if isinstance(triage.get("exclusion"), Mapping) else {}
        # What the unit left out, by reason, so that a reader of the plan sees which files went and why.
        left = {"rows": _counts(triage.get("excluded_rows") or [], "reason"),
                "members": _counts(triage.get("excluded_members") or [], "reason")}
        counts = "; ".join(f"{kind} " + ", ".join(f"{reason} {n}" for reason, n in found.items())
                           for kind, found in left.items() if found)
        return [], TRIAGE_UNIT_EXCLUDED, (f"{exclusion.get('reason')}: {exclusion.get('detail')}"
                                          + (f" (left out: {counts})" if counts else ""))
    unresolved = unresolved_rows(triage)
    if unresolved:
        return [], TRIAGE_MEMBER_UNRESOLVED, f"{len(unresolved)} kept row(s) name no archive member: {', '.join(unresolved[:5])}"
    record = record_path(payload)
    bound = bound_listing(payload, sha256_bytes(raw))  # none beside a polarity-split child
    if bound["problem"]:
        return [], TRIAGE_RECORD_MISMATCH, bound["problem"]
    listing = bound["listing"]
    rows = catalog_rows(catalog, unit_id)
    kept = kept_items(triage)
    dropped = list(triage.get("excluded_rows") or [])
    from .person_acquisition import REQUEST_FIELD, request_for_members, resolve_triage_request
    from . import person_reassignment
    try:
        person_request = resolve_triage_request(triage, sha256_bytes(raw), accession_dir)
    except (ValueError, OSError, KeyError, StopIteration) as error:
        return [], TRIAGE_NOT_PASS, f"Person acquisition evidence does not bind: {error}"
    try:
        reassignment = person_reassignment.resolve_triage_request(triage, sha256_bytes(raw), accession_dir)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
        return [], TRIAGE_NOT_PASS, f"Person reassignment evidence does not bind: {error}"
    base = {
        **({REQUEST_FIELD: person_request} if person_request is not None else {}),
        "schema": str(triage["schema"]),
        "triage_path": str(payload.resolve()),
        "triage_relative_path": (str(split["relative_path"]) if split is not None
                                 else payload.resolve().relative_to(triage_root.resolve()).as_posix()),
        "triage_sha256": sha256_bytes(raw),
        "triage_record_sha256": sha256_file(record) if record.is_file() else None,
        # The listing(s) the record binds, which give the selection its crc32 and size (section 3.1).
        "selection_listings": list(bound["archive_listings"]),
        "selection_canonical_form": SELECTION_CANONICAL_FORM,
        "review_log_head_sha256": review_log_head(accession_dir),
        "catalog_handoff_sha256": triage.get("catalog_handoff_sha256"),
        "catalog_rows_sha256": rows_sha256(rows),
        "catalog_row_count": triage.get("catalog_row_count"),
        "validator": {"script_sha256": validation.get("validator_sha256"),
                      "verdict": (polarity_split_verdict(validation, unit_id)[0] if split is not None
                                  else "pass" if beside else validation.get("verdict")),
                      "report_sha256": validation.get("report_sha256"),
                      # A polarity-split child's verdict is the unit's in the validator's run with the child.
                      **({"scope": "polarity_split_unit", "accession_verdict": validation.get("verdict")}
                         if split is not None else {}),
                      # The study is held by the units it has out of the campaign's scope alone: the verdict is this unit's.
                      **({"scope": BESIDE_OUT_OF_SCOPE, "accession_verdict": validation.get("verdict"),
                          "out_of_scope_units": beside} if beside else {})},
        "decided_by": dict(triage.get("decided_by") or {}),
        "phase": triage.get("phase"),
        "standing": "model_inference",
        "unit_technical": {key: (triage.get("unit_technical") or {}).get(key)
                           for key in ("ion_mode", "chromatography", "acquisition_mode")},
        "flags": sorted({str(flag.get("code")) for flag in triage.get("flags") or [] if isinstance(flag, Mapping)}),
        "rows_dropped": len(dropped),
        "rows_dropped_by_reason": _counts(dropped, "reason"),
        "members_excluded": len(triage.get("excluded_members") or []),
        "members_excluded_by_reason": _counts(triage.get("excluded_members") or [], "reason"),
    }
    if split is not None:
        # The contract Interactive reads (polarity_split), and the parent the child was derived from: its payload in the
        # accession directory (whose inputs\ and review log the runner reads) and its decision record.
        base["polarity_split"] = dict(triage["polarity_split"])
        base["derived_from"] = {**dict(triage["derived_from"]), "triage_path": str(Path(split["parent_path"]).resolve())}
    entries = []
    for child in children(triage) or [None]:
        mine = [item for item in kept if in_child(item, child)]
        claims = person_reassignment.request_for_members(reassignment, [r["member_path"] for r in mine])
        chosen = selection(triage, listing, child)
        inputs = analysis_inputs(triage, child)
        entries.append({
            "child": child,
            "curated_selection": {
                **base,
                **({person_reassignment.REQUEST_FIELD: claims} if claims else {}),
                **({REQUEST_FIELD: request_for_members(person_request, [str(r["member_path"]) for r in mine])}
                   if person_request is not None and child is not None else {}),
                # The contract's name for the same value, read by Interactive's campaign check (A2).
                "sha256": base["triage_sha256"],
                "child_key": None if child is None else str(child.get("child_key")),
                "ion_mode": (child or {}).get("ion_mode") or base["unit_technical"]["ion_mode"],
                "acquisition_mode": (child or {}).get("acquisition_mode") or base["unit_technical"]["acquisition_mode"],
                "rows_kept": sum(1 for item in mine if item.get("row_index") is not None),
                "members_added": sum(1 for item in mine if item.get("row_index") is None),
                "kept_by_basis": _counts(mine, "basis"),
                "kept_by_confidence": _counts(mine, "confidence"),
                "kept_by_role": _counts(mine, "role"),
                "selection_count": len(chosen),
                "selection_sha256": sha256_bytes(canonical_json(chosen)),
                "analysis_inputs_sha256": sha256_bytes(canonical(inputs)),
            },
            "triage": triage,
        })
    return entries, None, ""


# ---- a unit split by polarity (plan --polarity-split) ---------------------------------------------------------------

# The author's decision of 2026-11-19: "Polarity switching units are analysed: for each file run a POS process and a NEG
# process separately." validate-triage.py holds the rule (polarity_split_refusal) and the derivation
# (derive_polarity_split); this side writes the two children and reads the validator's verdict on them. A unit the
# decision of 2026-11-20 runs at its own polarity beside a partner unit over the same files (polarity_own_refusal) gets
# one child of its own polarity naming the partner (polarity_derivations), written and checked the same way.
POLARITY_SPLIT_FILE = "{unit_id}.polarity-split.json"
POLARITY_SPLIT_KEY_SUFFIX = {"positive": "pos", "negative": "neg"}


def polarity_split_key(unit_id: str, ion_mode: str) -> str:
    """A polarity-split child's unit key and workspace name: <unit_id>-pos or <unit_id>-neg."""
    return f"{unit_id}-{POLARITY_SPLIT_KEY_SUFFIX[ion_mode]}"


def polarity_split_refusal(accession_dir: Path, unit_id: str) -> str:
    """Why the unit's current payload is neither split by polarity nor run at its own polarity (validate-triage.py
    polarity_derivations, beside the accession's other current payloads), or ""."""
    payload = payload_path(accession_dir, unit_id) if accession_dir.is_dir() else None
    if payload is None:
        return "no triage file"
    try:
        triage = json.loads(payload.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        return f"{payload.name} is not readable JSON: {error}"
    if not isinstance(triage, dict) or triage.get("unit_id") != unit_id:
        return f"{payload.name} is not a triage of {unit_id}"
    module = validator_module()
    return str(module.polarity_derivations(triage, {**module.accession_payloads(accession_dir), unit_id: triage})[1])


def write_polarity_split_children(*, accession_dir: Path, triage_root: Path, unit_id: str, out_dir: Path
                                  ) -> dict[str, dict[str, Any]]:
    """Write the unit's two polarity-split children, <out_dir>\\handoffs\\<unit_id>-pos|neg\\<unit_id>.polarity-split.json
    (beside the copy the runner makes there at the handoff, <unit_id>.json), or its one child at its own polarity
    (2026-11-20, with partner_unit_id in the split), and return {ion_mode: split} for unit_entries. Each is derive_polarity_split of the current payload, deterministic, so a plan made again writes the
    same bytes. Raises TriageError where the payload is not split (polarity_split_refusal says why)."""
    refusal = polarity_split_refusal(accession_dir, unit_id)
    if refusal:
        raise TriageError(f"{unit_id} is not split by polarity: {refusal}")
    payload = payload_path(accession_dir, unit_id)
    assert payload is not None
    raw = payload.read_bytes()
    triage = json.loads(raw.decode("utf-8"))
    record = record_path(payload)
    relative = payload.resolve().relative_to(triage_root.resolve()).as_posix()
    module = validator_module()
    derivations, _ = module.polarity_derivations(triage, {**module.accession_payloads(accession_dir), unit_id: triage})
    out: dict[str, dict[str, Any]] = {}
    for mode, options in derivations:
        child = module.derive_polarity_split(
            triage, mode, triage_relative_path=relative, triage_sha256=sha256_bytes(raw),
            triage_record_sha256=sha256_file(record) if record.is_file() else None, **options)
        folder = Path(out_dir) / "handoffs" / polarity_split_key(unit_id, mode)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / POLARITY_SPLIT_FILE.format(unit_id=unit_id)
        data = json.dumps(child, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
        if not path.is_file() or path.read_bytes() != data:
            temporary = path.with_name(path.name + ".tmp")
            temporary.write_bytes(data)
            os.replace(temporary, path)
        out[mode] = {"path": path, "relative_path": f"handoffs/{folder.name}/{path.name}", "parent_path": payload,
                     "parent_relative_path": relative, "ion_mode": mode, **options}
    return out


def polarity_split_verdict(validation: Mapping[str, Any], unit_id: str) -> tuple[str, str]:
    """(verdict, why) for one polarity-split child in the validator's run with it (--polarity-split): pass only where the
    run reported, nothing in the accession is an error, nothing is said of this unit and nothing of the accession as a
    whole; a hold or an error another unit of the accession carries alone (one still waiting for a person, which the plan
    leaves out or downloads only) does not hold the child."""
    report = validation.get("report")
    if not isinstance(report, Mapping):
        return "error", str(validation.get("problem") or "the validator gave no report")
    findings = [item for item in report.get("findings") or [] if isinstance(item, Mapping)]
    errors = [item for item in findings if item.get("level") == "error"]
    mine = [item for item in findings if item.get("level") in ("error", "hold") and item.get("unit") in (unit_id, None)]
    unit = (report.get("units") or {}).get(unit_id) or {}
    if errors or mine:
        shown = (errors + [item for item in mine if item not in errors])[:5]
        return ("error" if errors else "hold"), "; ".join(
            f"[{item.get('level')}] {item.get('check')} {item.get('unit') or '-'}: {item.get('message')}" for item in shown)
    if unit.get("status") != "ready":
        return "error", f"the child's status in the report is {unit.get('status')!r}, not ready"
    return "pass", ""


# The scope of a selection's validator verdict where the accession is held by its out_of_scope units alone.
BESIDE_OUT_OF_SCOPE = "unit_beside_out_of_scope"


def out_of_scope_units_beside(validation: Mapping[str, Any], unit_id: str) -> list[str]:
    """The out_of_scope units that alone hold the accession of `unit_id`, or [] where anything else does.

    An out_of_scope unit (MS1 only, SRM, a fixed list of targets, ...) is a decision, not a question: it is never run, and
    waiting does not change it. It holds itself, and no longer the units of the study that passed every check. An error
    anywhere, a finding about the accession as a whole or about this unit, a unit that waits for a person or abstained,
    and any finding about an out_of_scope unit other than its status (T-QUEUE) hold the whole accession as before."""
    report = validation.get("report")
    if validation.get("verdict") != "hold" or not isinstance(report, Mapping):
        return []
    units = report.get("units") or {}
    if (units.get(unit_id) or {}).get("status") not in ("ready", "excluded"):
        return []
    holding: set[str] = set()
    for item in report.get("findings") or []:
        if not isinstance(item, Mapping):
            return []
        if item.get("level") == "note":
            continue
        unit = item.get("unit")
        if (item.get("level") != "hold" or item.get("check") != "T-QUEUE" or not unit or unit == unit_id
                or (units.get(unit) or {}).get("status") != "out_of_scope"):
            return []
        holding.add(str(unit))
    return sorted(holding)


def triage_home(selection: Mapping[str, Any]) -> tuple[Path, str | None, str | None]:
    """(the payload in its accession directory, its sha256, its decision record's sha256) a selection was made from: the
    triage itself, or a polarity-split child's parent, whose directory holds the inputs\\ and the review log."""
    derived = selection.get("derived_from")
    if isinstance(derived, Mapping) and derived.get("triage_path"):
        return (Path(str(derived["triage_path"])), derived.get("triage_sha256"), derived.get("triage_record_sha256"))
    return (Path(str(selection.get("triage_path") or "")), selection.get("triage_sha256"),
            selection.get("triage_record_sha256"))


# ---- a unit held for a person, planned download-only (plan --download-only-held) ------------------------------------

# The plan reasons a unit may be planned download-only for instead of being left out (the author's decision of
# 2026-11-19: in Pool A a doubtful or hard unit may be downloaded and kept without a run, provided each is recorded with
# its reason; an mzXML-only unit is downloaded and kept, its conversion to mzML comes later). Every other reason
# (triage_unreadable, triage_member_unresolved, triage_record_mismatch, class_contrast_lost_after_triage,
# triage_unit_excluded) still leaves the unit out.
DOWNLOAD_ONLY_FROM = (TRIAGE_MISSING, TRIAGE_NOT_PASS)
# The triage statuses that wait for a person: a unit planned download-only for one of them says so in its reasons.
HELD_STATUSES = ("needs_person", "abstained", "out_of_scope")
_VALIDATOR_MODULE: Any = None


def validator_module() -> Any:
    """scripts/validate-triage.py, loaded once as a module (its blocking flags, blocking_flags_for)."""
    global _VALIDATOR_MODULE
    if _VALIDATOR_MODULE is None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("validate_triage", VALIDATOR)
        if spec is None or spec.loader is None:
            raise TriageError(f"{VALIDATOR.name} cannot be loaded.")
        module = importlib.util.module_from_spec(spec)
        # Its dataclasses look their module up in sys.modules as they are made.
        sys.modules.setdefault(spec.name, module)
        spec.loader.exec_module(module)
        _VALIDATOR_MODULE = module
    return _VALIDATOR_MODULE


def download_only_record(
    *, accession_dir: Path, triage_root: Path, unit_id: str, reason: str, detail: str,
    validation: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """The download_only block of a unit the plan would leave out as `reason` (DOWNLOAD_ONLY_FROM), or None where it
    stays out: a reason not in DOWNLOAD_ONLY_FROM, or a triage whose own status is excluded (the triage policy of
    2026-11-18 leaves such a unit out whatever its accession's verdict).

    reasons lists, as codes: the plan reason, the validator's verdict (validator:<verdict>), the triage's status
    (status:<status>), each question for a person (question:<code>), each blocking flag (blocking_flag:<code>) and each
    reason rows were left out for (excluded_rows:<reason>, requires_conversion and polarity_switching among them). The
    rest of the block is the same, structured, with the triage's path and sha256 where there is one. Nothing here is a
    decision: it records why the unit is not run, for the person who will decide."""
    if reason not in DOWNLOAD_ONLY_FROM:
        return None
    reasons = [reason]
    verdict = None if validation is None else str(validation.get("verdict") or "error")
    if verdict is not None:
        reasons.append(f"validator:{verdict}")
    block: dict[str, Any] = {
        "plan_reason": reason, "detail": detail, "validator_verdict": verdict, "triage_status": None,
        "question_codes": [], "blocking_flags": [], "excluded_row_reasons": {}, "triage_relative_path": None,
        "triage_sha256": None,
    }
    payload = payload_path(accession_dir, unit_id) if accession_dir.is_dir() else None
    triage: Any = None
    if payload is not None:
        raw = payload.read_bytes()
        try:
            triage = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            triage = None
        block["triage_relative_path"] = payload.resolve().relative_to(triage_root.resolve()).as_posix()
        block["triage_sha256"] = sha256_bytes(raw)
    if isinstance(triage, Mapping) and triage.get("unit_id") == unit_id:
        status = str(triage.get("status") or "")
        if status == "excluded":
            return None
        block["triage_status"] = status or None
        questions = sorted({str(item.get("code")) for item in triage.get("needs_person") or []
                            if isinstance(item, Mapping) and item.get("code")})
        flags = {str(item.get("code")) for item in triage.get("flags") or [] if isinstance(item, Mapping) and item.get("code")}
        try:
            blocking = sorted(flags & set(validator_module().blocking_flags_for(dict(triage))))
        except Exception:  # noqa: BLE001 - the validator's own list unreadable: every flag is named, none dropped
            blocking = sorted(flags)
        rows = _counts(triage.get("excluded_rows") or [], "reason")
        block.update(question_codes=questions, blocking_flags=blocking, excluded_row_reasons=rows)
        if status:
            reasons.append(f"status:{status}")
        reasons += [f"question:{code}" for code in questions]
        reasons += [f"blocking_flag:{code}" for code in blocking]
        reasons += [f"excluded_rows:{code}" for code in rows]
    return {"reasons": list(dict.fromkeys(reasons)), **block}


# ---- --reopen ------------------------------------------------------------------------------------------------------

def read_reopen(path: Path) -> dict[str, dict[str, Any]]:
    """The units of `plan --reopen <tsv>` (columns unit_key, reason_code, evidence_path; '#' starts a comment):
    {unit_key: {reason_code, evidence_path, evidence_sha256}}. Only these done units of a campaign named by
    --replan-from are planned again, each into a workspace of its own; the earlier outputs are never changed."""
    path = Path(path)
    out: dict[str, dict[str, Any]] = {}
    lines = [line for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        raise TriageError(f"{path.name} names no unit to reopen.")
    reader = csv.DictReader(lines, delimiter="\t")
    missing = {"unit_key", "reason_code", "evidence_path"} - set(reader.fieldnames or [])
    if missing:
        raise TriageError(f"{path.name} needs the columns unit_key, reason_code and evidence_path (missing {', '.join(sorted(missing))}).")
    for row in reader:
        key = str(row.get("unit_key") or "").strip()
        code = str(row.get("reason_code") or "").strip()
        evidence = str(row.get("evidence_path") or "").strip()
        if not key:
            continue
        if not _REASON_CODE.match(code):
            raise TriageError(f"{path.name}: unit {key} has no reason code (lower-case letters, digits and '_').")
        evidence_path = (path.parent / evidence) if evidence and not Path(evidence).is_absolute() else Path(evidence)
        if not evidence or not evidence_path.is_file():
            raise TriageError(f"{path.name}: unit {key}'s evidence {evidence or '(none)'} is not a file.")
        if key in out:
            raise TriageError(f"{path.name} names unit {key} twice.")
        out[key] = {"reason_code": code, "evidence_path": str(evidence_path.resolve()), "evidence_sha256": sha256_file(evidence_path)}
    if not out:
        raise TriageError(f"{path.name} names no unit to reopen.")
    return out


# ---- the review log ------------------------------------------------------------------------------------------------

def append_review_log(accession_dir: Path, kind: str, decision_id: str | None, at: str, **fields: Any) -> dict[str, Any]:
    """Append one entry to the accession's review-log.jsonl: seq, at, kind, decision_id and prev_sha256 (sha256 of the
    previous line's bytes, null for the first), with the kind's fields. Never rewrites a line.

    Only the kinds and fields section 2.4 allows (REVIEW_LOG_KINDS, WS0 decision 8): anything else raises TriageError
    and writes nothing, so a header verdict or an operator's request can never land here."""
    allowed = REVIEW_LOG_KINDS.get(kind)
    if allowed is None:
        raise TriageError(f"{kind} is not a review log kind ({', '.join(REVIEW_LOG_KINDS)}).")
    extra = sorted(set(fields) - set(allowed) - set(REVIEW_LOG_OPTIONAL_FIELDS.get(kind, ())))
    if extra:
        raise TriageError(f"a {kind} entry carries {', '.join(allowed)}, not {', '.join(extra)}.")
    if kind == "person_answer" and not (str(fields.get("by") or "").strip() and str(fields.get("question_code") or "").strip()):
        raise TriageError("a person_answer names the person (by) and the question it answers (question_code).")
    path = accession_dir / REVIEW_LOG
    previous = path.read_bytes().split(b"\n") if path.is_file() else []
    lines = [line for line in previous if line.strip()]
    seq = 1
    if lines:
        try:
            seq = int(json.loads(lines[-1].decode("utf-8")).get("seq") or len(lines)) + 1
        except (UnicodeDecodeError, ValueError):
            seq = len(lines) + 1
    entry = {**fields, "seq": seq, "at": at, "kind": kind, "decision_id": decision_id,
             "prev_sha256": sha256_bytes(lines[-1]) if lines else None}
    data = canonical(entry)
    prefix = b"" if not previous or previous[-1] == b"" else b"\n"
    with path.open("ab") as handle:
        handle.write(prefix + data + b"\n")
    return entry


def verify_review_log(path: Path) -> tuple[list[str], list[str]]:
    """(why the review log's chain does not hold, the sha256 of each of its lines): each line parses, its seq counts up
    from 1, and its prev_sha256 is the sha256 of the line before it (null for the first)."""
    problems: list[str] = []
    shas: list[str] = []
    previous = None
    for index, line in enumerate([item for item in Path(path).read_bytes().split(b"\n") if item.strip()], start=1):
        try:
            entry = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            entry = None
            problems.append(f"line {index} does not parse")
        if isinstance(entry, dict):
            if entry.get("seq") != index:
                problems.append(f"line {index} has seq {entry.get('seq')}")
            if entry.get("prev_sha256") != previous:
                problems.append(f"line {index} does not chain to line {index - 1}")
        previous = sha256_bytes(line)
        shas.append(previous)
    return problems, shas


# ---- the decision ledger export -----------------------------------------------------------------------------------

def decision_lines(events: Iterable[Mapping[str, Any]]) -> list[bytes]:
    """The decision ledger's lines from the campaign's events (DECISION_KINDS), in event order, each chained to the one
    before it by prev_sha256 (sha256 of that line's bytes)."""
    lines: list[bytes] = []
    for event in events:
        if event.get("kind") not in DECISION_KINDS:
            continue
        detail = event.get("detail_json")
        detail = json.loads(detail) if isinstance(detail, str) else dict(detail or {})
        standing = detail.pop("standing", None)
        entry = {"seq": len(lines) + 1, "event_seq": event.get("seq"), "at": event.get("at"), "kind": event.get("kind"),
                 "unit_key": event.get("unit_key"), "standing": standing, "detail": detail,
                 "prev_sha256": sha256_bytes(lines[-1]) if lines else None}
        lines.append(canonical(entry))
    return lines


def export_decision_ledger(path: Path, events: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Write the decision ledger, append only: lines already on disk must be exactly the ones the ledger renders, and
    only the new ones are appended. Raises TriageError, writing nothing, where a line on disk differs."""
    lines = decision_lines(events)
    existing = [line for line in path.read_bytes().split(b"\n") if line.strip()] if path.is_file() else []
    for index, line in enumerate(existing):
        if index >= len(lines) or line != lines[index]:
            raise TriageError(f"{path.name} line {index + 1} is not what the campaign ledger records; nothing was written.")
    new = lines[len(existing):]
    if new or not path.is_file():
        with path.open("ab") as handle:
            handle.write(b"".join(line + b"\n" for line in new))
    return {"path": str(path), "lines": len(lines), "appended": len(new),
            "head_sha256": sha256_bytes(lines[-1]) if lines else None}


def verify_decision_ledger(path: Path) -> list[str]:
    """Why the exported decision ledger's chain does not hold, or nothing."""
    problems = []
    previous = None
    for index, line in enumerate([item for item in Path(path).read_bytes().split(b"\n") if item.strip()], start=1):
        try:
            entry = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            problems.append(f"line {index} does not parse")
            previous = sha256_bytes(line)
            continue
        if entry.get("seq") != index:
            problems.append(f"line {index} has seq {entry.get('seq')}")
        if entry.get("prev_sha256") != previous:
            problems.append(f"line {index} does not chain to line {index - 1}")
        if entry.get("standing") not in STANDINGS:
            problems.append(f"line {index} has no standing")
        previous = sha256_bytes(line)
    return problems
