"""Read-only schema-4 campaign review planning. Never creates an approval or a ledger.

This is a separate, deliberately non-executable review format: activating a new Catalog
and runner pin is an operator decision, not a side effect of inspecting the next pool.
Scientific values come exclusively from unit_classification, not legacy columns or text.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import person_separation

REVIEW_SCHEMA = "msdial-campaign-schema4-review.v1"
TIERS = ("decided", "header_pending", "study_text_targeted")
MIN_INTERACTIVE = (0, 5, 73)
ACQUISITIONS = {"DDA", "DIA", "AIF", "SWATH"}
SCOPE_CHANGED = {"scope_changed_after_member_reconciliation", "scope_changed_after_reparse",
                 "header_members_need_class_mapping"}
EXCLUDE_CODES = {"fullscan_only", "empty_members", "no_supported_spectral_inputs",
                 "campaign_done", "campaign_excluded", "legacy_scope_only", "superseded_by_subunits"}
REVIEW_CODES = {"contested", "duplicate_member_scope", "mixed_acquisition_requires_subunits",
                "mwtab_not_stored", "unmapped_manual_override"}


def open_readonly(path: Path) -> sqlite3.Connection:
    """A WAL-aware read transaction, never immutable and never a writing constructor."""
    path = Path(path).resolve(strict=True)
    c = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
    except BaseException:
        c.close()
        raise
    return c


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def decode_projection(payload: bytes, encoding: str, expected_hash: str) -> dict[str, Any]:
    if encoding != "gzip-json-v1":
        raise ValueError("Unsupported projection encoding")
    raw = gzip.decompress(payload)
    if hashlib.sha256(raw).hexdigest() != expected_hash:
        raise ValueError("Invalid projection checksum")
    return json.loads(raw)


def field_values(rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {}
    for row in rows:
        result[row["field"]] = {key: row[key] for key in ("value", "state", "level", "rule_version")}
        for key in ("candidates", "conflicts", "evidence_ids"):
            result[row["field"]][key] = json.loads(row[f"{key}_json"])
    return result


def classify(fields: Mapping[str, Mapping[str, Any]], dispositions: Iterable[Mapping[str, Any]],
             *, identity=None, chromatography=None) -> dict[str, Any]:
    """The author's pool policy (2026-12-07); a contested field is never guessed."""
    dispositions = list(dispositions)
    codes = {d["code"] for d in dispositions}
    excluded = sorted(d["code"] for d in dispositions if d["code"] in EXCLUDE_CODES
                      and d["scope"] != "historical-campaign")
    excluded += [d["code"] for d in dispositions if d["scope"] == "execution" and d["code"] not in EXCLUDE_CODES]
    reviews = sorted(codes & REVIEW_CODES)
    for name, value in fields.items():
        if value.get("state") == "contested":
            reviews.append(f"contested:{name}")
    separation = fields.get("separation", {})
    acquisition = fields.get("acquisition_mode", {})
    binding = {}
    if separation.get("state") == "unknown" and acquisition.get("state") == "unknown":
        binding = person_separation.binding({
            **(identity or {}), "separation": separation.get("value"), "acquisition_mode": acquisition.get("value"),
            "chromatography": chromatography,
        })
    if not binding and separation.get("state") != "contested" and (
        separation.get("state") != "decided" or separation.get("value") != "LC-MS"
    ):
        excluded.append("not_decided_lcms")
    acq = acquisition.get("value", "Unknown")
    if acquisition.get("state") == "decided" and acq not in ACQUISITIONS:
        (reviews if acq == "Mixed" else excluded).append(f"acquisition:{acq}")
    mobility = fields.get("ion_mobility", {})
    if mobility.get("state") == "decided" and mobility.get("value") == "Enabled":
        excluded.append("ion_mobility")
    fragmentation = fields.get("fragmentation", {})
    if fragmentation.get("state") == "decided" and fragmentation.get("value") not in {"CID/HCD", "CID", "HCD", "Unknown", ""}:
        excluded.append("non_cid_fragmentation")
    untargeted = fields.get("untargeted", {})
    targeted = str(untargeted.get("value", "unknown")).casefold() in {"false", "0"}
    study_text_only = targeted and untargeted.get("state") == "decided" and untargeted.get("level") == "study_text"
    if targeted and not study_text_only and untargeted.get("state") != "contested":
        excluded.append("targeted:" + str(untargeted.get("level") or "unstated"))
    ion = fields.get("ion_mode", {})
    if ion.get("state") != "contested" and ion.get("value") not in {"Positive", "Negative", "Both", "Switching"}:
        reviews.append("ion_mode_unresolved")
    # New unknown review codes fail closed; changed scope needs a new Class digest,
    # not an inherited approval. A header member without factors may abstain as All.
    handled = SCOPE_CHANGED | REVIEW_CODES | {"header_members_need_class_mapping", "untargeted_unresolved"}
    reviews += sorted(d["code"] for d in dispositions if d["scope"] == "review" and d["code"] not in handled)
    tier = "decided"
    if acquisition.get("state") != "decided" or untargeted.get("state") != "decided" or untargeted.get("value") == "unknown":
        tier = "header_pending"
    if study_text_only:
        tier = "study_text_targeted"
    return {**binding, "status": "excluded" if excluded else "review" if reviews else "candidate",
            "tier": tier, "reasons": sorted(set(excluded + reviews)),
            "class_scope": "fresh_projection" if codes & SCOPE_CHANGED else "original_scope"}


def estimate_hours(acquisition: str, samples: int, runs: int = 1) -> dict[str, Any]:
    """Measured rates, not a claim that raw bytes predict Console time."""
    count = max(0, samples) * runs
    rates = {"DDA": (81, 81), "DIA": (36, 36), "SWATH": (36, 36), "AIF": (15, 30)}
    slow, fast = rates.get(acquisition, (15, 81))
    return {"console_hours_min": count / fast, "console_hours_max": count / slow,
            "estimate_basis": f"{slow}-{fast} files/h" if slow != fast else f"{slow} files/h",
            "estimated_files": count, "file_count_known": samples > 0}


def execution_estimate(view: Mapping[str, Any], fields: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Count primary files, not biological rows; ambiguous Both polarity has a range."""
    rows = view.get("samples") or []
    inputs = {i["path"] for i in view.get("analysis_inputs") or [] if i.get("path")}
    basis = "canonical analysis inputs"
    if not inputs:
        inputs = {str(r.get("raw_file") or "") for r in rows if r.get("raw_file")}
        basis = "declared distinct input paths (not header-verified)"
    polarities: dict[str, set[str]] = defaultdict(set)
    for row in rows:
        ion = row.get("ion_mode") or (row.get("attributes") or {}).get("ion_mode")
        if ion in {"Positive", "Negative", "Switching"}:
            polarities[str(row.get("raw_file") or "")].add(ion)
    mode = fields["ion_mode"]["value"]
    low = high = 0
    for path in inputs:
        file_modes = polarities.get(path, set())
        if mode not in {"Both", "Switching"}:
            low += 1
            high += 1
        elif mode == "Switching" or file_modes == {"Switching"}:
            low += 2
            high += 2
        elif len(file_modes) == 1:
            low += 1
            high += 1
        else:
            low += 1
            high += 2
    acquisition = fields.get("acquisition_mode", {}).get("value", "Unknown")
    minimum = estimate_hours(acquisition, low)
    maximum = estimate_hours(acquisition, high)
    return {"primary_input_count": len(inputs), "file_count_basis": basis,
            "estimated_files_min": low, "estimated_files_max": high,
            "processed_file_count_known": low == high and bool(inputs),
            "file_count_known": bool(inputs), "estimate_basis": minimum["estimate_basis"],
            "console_hours_min": minimum["console_hours_min"] if inputs else None,
            "console_hours_max": maximum["console_hours_max"] if inputs else None}


def run_parts(unit_id: str, fields: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Reuse stage4b's polarity keys and parent/sibling contract; never duplicate bytes."""
    from .curated import polarity_split_key

    mode = fields["ion_mode"]["value"]
    if mode not in {"Both", "Switching"}:
        return [{"unit_key": unit_id, "ion_mode": mode}]
    return [{"unit_key": polarity_split_key(unit_id, value), "ion_mode": value.title(),
             "polarity_split": {"ion_mode": value, "reason": "polarity_switching",
                                "parent_unit_id": unit_id,
                                "sibling_ion_mode": sibling,
                                "sibling_unit_key": polarity_split_key(unit_id, sibling)}}
            for value, sibling in (("positive", "negative"), ("negative", "positive"))]


class Reader:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()
        self.connection = open_readonly(self.path)
        try:
            version = self.connection.execute("SELECT version FROM schema_info LIMIT 1").fetchone()
            if version is None or version[0] != 4:
                raise ValueError("plan-schema4 requires schema 4; no migration or legacy fallback is performed")
            self.aliases = {r[0]: r[1] for r in self.connection.execute("SELECT old_unit_id,canonical_unit_id FROM unit_alias")}
            self.transfer_cache: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
            self.fields: dict[str, dict[str, Any]] = defaultdict(dict)
            for row in self.connection.execute("SELECT * FROM unit_classification"):
                self.fields[row["unit_id"]].update(field_values([row]))
            self.dispositions: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for row in self.connection.execute("SELECT * FROM unit_disposition"):
                self.dispositions[row["unit_id"]].append({"code": row["code"], "scope": row["scope"],
                                                       "details": json.loads(row["details_json"])})
        except BaseException:
            self.close()
            raise

    def close(self):
        self.connection.close()

    def resolve(self, unit_id: str) -> str:
        return self.aliases.get(unit_id, unit_id)

    def unit(self, unit_id: str) -> dict[str, Any]:
        unit_id = self.resolve(unit_id)
        row = self.connection.execute(
            "SELECT p.source_hash,b.encoding,b.payload,s.repository,s.accession,s.title,s.description,s.public_url "
            "FROM unit_projection p JOIN source_blob b USING(source_hash) JOIN analysis_unit u USING(unit_id) "
            "JOIN study s USING(study_id) WHERE p.unit_id=?", (unit_id,)).fetchone()
        if row is None:
            raise KeyError(f"{unit_id} has no current projection; its old parent scope is not substituted")
        unit = decode_projection(row["payload"], row["encoding"], row["source_hash"])
        unit.update({k: row[k] for k in ("repository", "accession", "title", "description", "public_url", "source_hash")})
        unit.update(unit_id=unit_id, classification=self.fields.get(unit_id, {}),
                    dispositions=self.dispositions.get(unit_id, []))
        return unit

    def identities(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.connection.execute(
            "SELECT p.unit_id,s.repository,s.accession,p.source_hash FROM unit_projection p "
            "JOIN analysis_unit u USING(unit_id) JOIN study s USING(study_id) ORDER BY s.repository,s.accession,p.unit_id")]

    def objects(self, unit: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        """A URL transfers the whole object, including members owned by other units."""
        key = unit["repository"], unit["accession"]
        if key not in self.transfer_cache:
            whole: dict[str, dict[str, Any]] = {}
            for row in self.connection.execute(
                "SELECT b.payload,b.encoding,p.source_hash FROM unit_projection p JOIN source_blob b USING(source_hash) "
                "JOIN analysis_unit u USING(unit_id) JOIN study s USING(study_id) WHERE s.repository=? AND s.accession=?", key):
                other = decode_projection(row["payload"], row["encoding"], row["source_hash"])
                merge_objects(whole, objects_for(other, all_files=True))
            self.transfer_cache[key] = whole
        selected = objects_for(unit)
        return {url: self.transfer_cache[key][url] for url in selected}

    def class_unit(self, unit: dict[str, Any], scope: str) -> dict[str, Any]:
        """Fresh scopes never read saved Class approvals; unchanged scopes retain their rows."""
        from msdial_repository_catalog.class_proposal import normalize_analysis_unit

        source = unit
        if scope == "original_scope":
            saved = list(self.connection.execute(
                "SELECT legacy_unit_json FROM unit_alias WHERE canonical_unit_id=? ORDER BY old_unit_id", (unit["unit_id"],)))
            originals = [json.loads(r[0]) for r in saved]
            # legacy_unit_json stores identity columns, not samples. Original rows
            # are keyed by the canonical id after migration; read them without Catalog().
            samples = []
            for r in self.connection.execute("SELECT * FROM sample WHERE unit_id=? ORDER BY sample_id,raw_file", (unit["unit_id"],)):
                sample = dict(r)
                attributes = json.loads(sample.get("attributes_json") or "{}")
                attributes.update({v[0]: v[1] for v in self.connection.execute(
                    "SELECT field_name,raw_value FROM sample_attribute WHERE sample_pk=?", (sample["sample_pk"],))})
                samples.append({**sample, "attributes": attributes})
            if samples:
                original_files = [dict(r) for r in self.connection.execute(
                    "SELECT path,role,size_bytes,checksum,download_url,sample_id FROM raw_file WHERE unit_id=? ORDER BY path",
                    (unit["unit_id"],))]
                if not original_files:
                    raise ValueError("Original Class input scope is unavailable; no substitution with a different file listing")
                source = {**unit, "samples": samples, "files": original_files}
            elif originals and any(o.get("sample_count", 0) for o in originals):
                raise ValueError("original Class scope unavailable; review rather than inherit another unit's scope")
        if "samples" not in source:
            source = {**source, "samples": [
                {"sample_id": r.get("sample_id", ""), "source_name": r.get("source_name", ""),
                 "raw_file": r.get("raw_file", ""), "attributes": r.get("values") or r.get("attributes") or {}}
                for r in unit.get("sample_metadata") or []]}
        files = [{**f, "path": f.get("path") or f.get("name") or "",
                  "download_url": f.get("download_url") or f.get("url") or ""} for f in source.get("files") or []]
        return normalize_analysis_unit({**source, "files": files})


def class_identity(unit: Mapping[str, Any]) -> dict[str, Any]:
    """Lack of biological correspondence is not permission to label different files All."""
    header = unit.get("raw_header") or {}
    selected = {(m.get("url", ""), m.get("member", "")) for m in header.get("selected_members") or []}
    return {"mapping_required": bool(header.get("class_decision_required")),
            "selected_member_count": len(selected), "matched_declared_members": header.get("matched_members"),
            "expected_declared_members": header.get("expected_members"),
            "partial_header_coverage": header.get("partial")}


def class_proposal(reader: Reader, unit: dict[str, Any], scope: str, purpose: str) -> dict[str, Any]:
    identity = class_identity(unit)
    if identity["mapping_required"]:
        raise ValueError("Selected raw inputs have no verified complete biological sample mapping; "
                         "Class All cannot resolve identity. Review header member mapping before proposing Class: "
                         + json.dumps(identity, sort_keys=True))
    from dataclasses import asdict

    from msdial_repository_catalog import class_selection

    normalized = reader.class_unit(unit, scope)
    proposal, decision = class_selection.automatic_class_proposal(normalized, purpose)
    kind = "proposal"
    if proposal is None:
        proposal, decision = class_selection.abstention_record(normalized, purpose)
        kind = "abstention"
    if proposal is None or not proposal.assignments:
        raise ValueError("No sample-scoped Class proposal or ratifiable All abstention")
    return {"kind": kind, "scope": scope, "requires_approval": True, "approved": False,
            "reason": decision.get("reason", ""), "proposal_id": proposal.proposal_id,
            "assignment_count": len(proposal.assignments), "proposal": asdict(proposal),
            "sample_scope_sha256": digest(sorted((s.get("sample_id", ""), s.get("raw_file", ""))
                                                for s in normalized.get("samples") or []))}


def _finish_object(obj: dict[str, Any]) -> None:
    empty_digests = {hashlib.md5(b"").hexdigest(), hashlib.sha1(b"").hexdigest(), hashlib.sha256(b"").hexdigest()}
    known_bytes, unknown, conflicts = 0, 0, 0
    for entry in obj["paths"].values():
        sizes = entry["sizes"]
        positive = {n for n in sizes if n > 0}
        conflict = len(positive) > 1
        empty = not positive and bool(entry["checksums"]) and set(entry["checksums"]) <= empty_digests
        conflicts += conflict
        unknown += (not positive and not empty) or conflict
        if positive and not conflict:
            known_bytes += next(iter(positive))
    obj.update(known_bytes=known_bytes, size_known=unknown == 0, size_conflict=conflicts > 0,
               unknown_size_paths=unknown)


def objects_for(unit: Mapping[str, Any], *, all_files: bool = False) -> dict[str, dict[str, Any]]:
    """Group URL -> distinct member paths -> size claims; dependencies are not samples."""
    objects: dict[str, dict[str, Any]] = {}
    filtered = (unit.get("download") or {}).get("role_filtered")
    files = list(unit.get("files") or [])
    paths = {str(f.get("name") or f.get("path") or "").replace("\\", "/").casefold() for f in files}
    samples = [str(s.get("raw_file") or "").replace("\\", "/").casefold().rstrip("/")
               for s in unit.get("sample_metadata") or []]
    for f in files:
        path = str(f.get("path") or f.get("name") or "")
        normalized = path.replace("\\", "/").casefold()
        dependency = (normalized.endswith((".wiff.scan", ".wiff2.scan")) and normalized[:-5] in paths) or any(
            sample.endswith((".d", ".raw", ".fid")) and normalized.startswith(sample + "/") for sample in samples)
        if not all_files and not dependency and f.get("role") in {
            "documentation", "processed", "results", "raw_alternate", "auxiliary",
            "vendor_internal", "converted_unsupported", "unsupported_spectra_archive"
        }:
            continue
        url = str(f.get("url") or f.get("download_url") or "").strip()
        if not url:
            continue
        if not all_files and not dependency and filtered is not None and url not in filtered:
            continue
        size = f.get("size_bytes")
        size = size if isinstance(size, int) and not isinstance(size, bool) and size >= 0 else 0
        item = objects.setdefault(url, {"url": url, "paths": {}})
        entry = item["paths"].setdefault(path or url, {"sizes": [], "checksums": []})
        if size not in entry["sizes"]:
            entry["sizes"].append(size)
        checksum = str(f.get("checksum") or "").strip().casefold()
        if checksum and checksum not in entry["checksums"]:
            entry["checksums"].append(checksum)
    for obj in objects.values():
        declared = (unit.get("download") or {}).get("declared", {}).get(obj["url"])
        if len(obj["paths"]) == 1 and isinstance(declared, int) and declared > 0:
            entry = next(iter(obj["paths"].values()))
            if not any(entry["sizes"]):
                entry["sizes"] = [declared]
        _finish_object(obj)
    return objects


def merge_objects(target: dict[str, dict[str, Any]], incoming: Mapping[str, Mapping[str, Any]]) -> None:
    for url, obj in incoming.items():
        if url not in target:
            target[url] = {"url": url, "paths": {}}
        for path, entry in obj["paths"].items():
            kept = target[url]["paths"].setdefault(path, {"sizes": [], "checksums": []})
            for key in ("sizes", "checksums"):
                kept[key] = sorted(set(kept[key]) | set(entry[key]))
        _finish_object(target[url])


def object_totals(objects: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    return {"distinct_objects": len(objects),
            "known_bytes_lower_bound": sum(o["known_bytes"] for o in objects.values()),
            "unknown_size_objects": sum(not o["size_known"] for o in objects.values()),
            "conflicting_size_objects": sum(o["size_conflict"] for o in objects.values())}


def ledger_rows(paths: Iterable[Path], reader: Reader) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows, snapshots = [], []
    for path in paths:
        with closing(open_readonly(path)) as c:
            own = [dict(r) for r in c.execute("SELECT * FROM unit")]
            # The digest describes the consistent read transaction, including WAL,
            # not a hash of just the SQLite base file while its runner writes WAL.
            snapshots.append({"path": str(Path(path).resolve()), "unit_count": len(own),
                              "unit_rows_sha256": digest(own), "read_mode": "mode=ro;query_only;transaction"})
            for row in own:
                original = str(row.get("catalog_unit_id") or row.get("unit_id") or row["unit_key"])
                rows.append({**row, "legacy_unit_id": original, "canonical_unit_id": reader.resolve(original),
                             "campaign": Path(path).parent.name})
    return rows, snapshots


def history_reviews(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    # Identity is not coverage. Only execution-scoped Catalog dispositions can
    # prove completion here; a historical subset or one polarity cannot do so.
    scientific = [r for r in rows if r.get("state") in {"done", "split_done", "excluded"}
                  and r.get("terminal_reason") not in {"operator_skip", "cancelled", "canceled", "approval_revoked"}]
    return ["historical_scope_unverified"] if scientific else []


def order_units(units: list[dict[str, Any]]) -> None:
    units.sort(key=lambda u: (TIERS.index(u["tier"]), u["large_aif"],
                              u["console_hours_max"] if u["console_hours_max"] is not None else float("inf"),
                              u["repository"], u["accession"], u["unit_id"]))
    for index, row in enumerate(units):
        row["order_index"] = index


def review_plan(reader: Reader, *, purpose: str, interactive_pin: Mapping[str, Any],
                catalog_pin: Mapping[str, Any] | None = None,
                ledgers: Iterable[Path] = (), proposal_sink=None, handoff_sink=None) -> dict[str, Any]:
    if not purpose.strip():
        raise ValueError("State the analysis purpose")
    version = tuple(int(p) for p in re.findall(r"\d+", str(interactive_pin.get("version") or ""))[:3])
    if version < MIN_INTERACTIVE or not interactive_pin.get("commit"):
        raise ValueError("A recorded Interactive commit with version >=0.5.73 is required")
    observed, snapshots = ledger_rows(ledgers, reader)
    by_unit: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in observed:
        by_unit[row["canonical_unit_id"]].append(row)
    units, review, excluded, proposals, summary_objects = [], [], [], [], defaultdict(dict)
    identities = reader.identities()
    for identity in identities:
        unit_id = identity["unit_id"]
        fields = reader.fields.get(unit_id, {})
        dispositions = reader.dispositions.get(unit_id, [])
        key = (identity["repository"], identity["accession"], unit_id)
        projection = reader.unit(unit_id) if key in person_separation.UNITS else None
        result = classify(fields, dispositions, identity=identity,
                          chromatography=(projection or {}).get("chromatography"))
        history = history_reviews(by_unit[unit_id])
        if history and result["status"] != "excluded":
            result["status"] = "review"
            result["reasons"] += history
        row = {**identity, **result, "classification": fields, "dispositions": dispositions,
               "prior_campaigns": [{k: r.get(k) for k in ("campaign", "unit_key", "state", "legacy_unit_id", "terminal_reason")}
                                   for r in by_unit[unit_id]]}
        if result["status"] != "candidate":
            (review if result["status"] == "review" else excluded).append(row)
            continue
        unit = projection or reader.unit(unit_id)
        objects = reader.objects(unit)
        raw_samples = unit.get("sample_metadata") or []
        row["sample_count"] = len({(s.get("sample_id"), s.get("raw_file")) for s in raw_samples})
        row["run_parts"] = run_parts(unit_id, fields)
        try:
            row.update(execution_estimate(reader.class_unit(unit, "fresh_projection"), fields))
        except (ValueError, KeyError, TypeError) as error:
            row.update(status="review", reasons=["class_needed"], detail=f"Current primary input scope: {error}")
            review.append(row)
            continue
        row.update(object_totals(objects))
        row["class_identity"] = class_identity(unit)
        if not objects:
            row.update(status="review", reasons=["no_download_objects"])
            review.append(row)
            continue
        try:
            proposal = class_proposal(reader, unit, row["class_scope"], purpose)
            if proposal_sink:
                proposal_sink(unit_id, proposal)
            proposals.append({k: proposal[k] for k in ("kind", "scope", "proposal_id", "assignment_count", "requires_approval")}
                             | {"unit_id": unit_id})
            row["class_decision"] = {k: v for k, v in proposal.items() if k != "proposal"}
        except (ValueError, KeyError, TypeError) as error:
            row.update(status="review", reasons=["class_needed"], detail=str(error))
            review.append(row)
            continue
        if handoff_sink:
            # Frozen source classifications remain separate from per-run polarity.
            handoff_sink(unit_id, {"schema": "msdial-repository-reanalysis-handoff-review.v1", "draft": True,
                                  "execution_allowed": False, "repository": row["repository"],
                                  "accession": row["accession"], "analysis_unit_id": unit_id,
                                  "source_subrecord_id": unit.get("source_subrecord_id"),
                                  "catalog_source_hash": row["source_hash"], "classification": fields,
                                  **({person_separation.FIELD: row[person_separation.FIELD]}
                                     if person_separation.FIELD in row else {}),
                                  "dispositions": dispositions,
                                  "technical_settings": {**{k: v["value"] for k, v in fields.items()},
                                                         **({"chromatography": unit["chromatography"]}
                                                            if person_separation.FIELD in row else {})},
                                  "files": unit.get("files") or [], "sample_metadata": raw_samples,
                                  "class_proposal": proposal["proposal"], "run_parts": row["run_parts"],
                                  "blocking_reasons": ["campaign_approval_missing"], "ready_for_download_planning": False})
        row["status"] = "planned_for_review"
        row["large_aif"] = (fields.get("acquisition_mode", {}).get("value") == "AIF"
                            and row["console_hours_max"] is not None and row["console_hours_max"] >= 24)
        units.append(row)
        merge_objects(summary_objects[(row["repository"], row["tier"])], objects)
    order_units(units)
    summary = []
    for (repository, tier), objects in sorted(summary_objects.items()):
        members = [u for u in units if u["repository"] == repository and u["tier"] == tier]
        summary.append({"repository": repository, "tier": tier, "units": len(members),
                        "run_parts": sum(len(u["run_parts"]) for u in members), **object_totals(objects),
                        "console_hours_min": sum(u["console_hours_min"] or 0 for u in members),
                        "console_hours_max": sum(u["console_hours_max"] or 0 for u in members),
                        "units_without_file_count": sum(not u["file_count_known"] for u in members)})
    all_objects: dict[str, dict[str, Any]] = {}
    for objects in summary_objects.values():
        merge_objects(all_objects, objects)
    known_units = {r[0] for r in reader.connection.execute("SELECT unit_id FROM analysis_unit")}
    unresolved = sorted({r["legacy_unit_id"] for r in observed if r["canonical_unit_id"] not in known_units})
    return {"schema": REVIEW_SCHEMA, "dry_run": True, "execution_allowed": False, "approval": None,
            "created_at": datetime.now(timezone.utc).isoformat(), "analysis_purpose": purpose,  # noqa: UP017 - Python 3.10
            "catalog_database": str(reader.path), "catalog_schema": 4,
            "catalog_projection_manifest_sha256": digest(identities),
            "pins": {"interactive": dict(interactive_pin), "catalog": dict(catalog_pin or {})},
            "policy": {"scope": "LC-MS/MS DDA/DIA/AIF/SWATH", "minimum_interactive": "0.5.73",
                       "large_aif_threshold_hours": 24, "unknown_acquisition_estimate": "15-81 files/h, not a mode prediction"},
            "ledger_snapshots": snapshots,
            "ledger_resolution": {"rows": len(observed), "distinct_legacy_ids": len({r["legacy_unit_id"] for r in observed}),
                                  "unresolved": unresolved},
            "units": units, "review": review, "excluded": excluded,
            "class_proposals": proposals, "summary": summary,
            "totals": {"current_units": len(identities), "planned_for_review": len(units), "review": len(review),
                       "excluded": len(excluded), "class_proposals": len(proposals),
                       "class_kinds": dict(Counter(p["kind"] for p in proposals)),
                       "class_scopes": dict(Counter(p["scope"] for p in proposals)), **object_totals(all_objects)},
            "activation_requirements": ["WS0 and author review", "separate approved executable campaign manifest",
                                        "schema-4 handoff/Class ratification integration and polarity triage",
                                        "new backend/runner pin; never repin stage4 or stage4b"]}


def write_tsv(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in row.items()})


def write_review(reader: Reader, output: Path, **kwargs) -> dict[str, Any]:
    """Write only a NEW review directory. No overwrite, Catalog writes or campaigns."""
    output = Path(output).resolve()
    if output.exists():
        raise ValueError(f"Review output already exists; choose a new directory: {output}")
    if "_campaigns" in {p.casefold() for p in output.parts} or output.is_relative_to(reader.path.parent):
        raise ValueError("Use a new review directory outside campaign and Catalog storage")
    output.mkdir(parents=True)

    def sink(folder):
        def save(unit_id, payload):
            path = output / folder / f"{unit_id}.json"
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return save

    result = review_plan(reader, proposal_sink=sink("class-proposals"), handoff_sink=sink("handoffs"), **kwargs)
    (output / "manifest.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write_tsv(output / "repository-tiers.tsv", result["summary"],
              ["repository", "tier", "units", "run_parts", "distinct_objects", "known_bytes_lower_bound",
               "unknown_size_objects", "conflicting_size_objects", "console_hours_min", "console_hours_max", "units_without_file_count"])
    columns = ["repository", "accession", "unit_id", "status", "tier", "reasons", "class_scope", "detail"]
    write_tsv(output / "review.tsv", result["review"], columns)
    write_tsv(output / "excluded.tsv", result["excluded"], columns)
    write_tsv(output / "class-proposals.tsv", result["class_proposals"],
              ["unit_id", "kind", "scope", "proposal_id", "assignment_count", "requires_approval"])
    (output / "summary.md").write_text(
        "# Schema-4 dry-run review\n\nNo approval, ledger, download or Console run was created.\n\n"
        + json.dumps(result["totals"], indent=2) + "\n\n"
        + "Hours estimate Console processing only, not download, annotation-library cost or review. Unknown file counts are not zero-hour estimates.\n"
        + "Object bytes are distinct URL lower bounds; objects shared across tiers occur in each tier, but only once in totals.\n"
        + "Class records and handoffs are unapproved drafts. Existing polarity keys are retained; triage and activation remain gated.\n",
        encoding="utf-8")
    return result


def write_inventory(review: Mapping[str, Any], output: Path, *, aif_manifest: Path | None = None) -> dict[str, Any]:
    """A local inventory derived from the SAME frozen read as the dry-run review."""
    output = Path(output).resolve()
    if output.exists() or "_campaigns" in {p.casefold() for p in output.parts}:
        raise ValueError("Inventory output must be a new directory outside _campaigns")
    output.mkdir(parents=True)
    write_tsv(output / "repository-tiers.tsv", review["summary"],
              ["repository", "tier", "units", "run_parts", "distinct_objects", "known_bytes_lower_bound",
               "unknown_size_objects", "console_hours_min", "console_hours_max", "units_without_file_count"])
    all_rows = [*review["units"], *review["review"], *review["excluded"]]
    remaining = [u for u in all_rows if u["repository"] in {"metabobank", "mb_post"} and u["status"] != "excluded"]
    columns = ["repository", "accession", "unit_id", "status", "tier", "reasons", "class_scope",
               "sample_count", "known_bytes_lower_bound", "unknown_size_objects", "console_hours_min", "console_hours_max"]
    write_tsv(output / "metabobank-mbpost-remaining.tsv", remaining, columns)
    write_tsv(output / "all-units.tsv", all_rows, columns)
    reasons = Counter((u["repository"], reason) for u in [*review["review"], *review["excluded"]]
                      for reason in u["reasons"])
    write_tsv(output / "blockers.tsv", [{"repository": repo, "reason": reason, "units": n}
                                         for (repo, reason), n in sorted(reasons.items())], ["repository", "reason", "units"])
    held = []
    if aif_manifest is not None:
        original = json.loads(Path(aif_manifest).read_text(encoding="utf-8-sig"))
        for u in original["units"]:
            if u.get("download_only") and u.get("acquisition_mode") == "AIF":
                samples = int(u.get("class_assignments") or 0)
                held.append({"repository": u["repository"], "accession": u["accession"], "unit_id": u["unit_id"],
                             "group_id": u.get("group_id"),
                             "known_bytes": u["known_bytes"], "size_known": u["size_known"],
                             "file_count_proxy": samples, "file_count_basis": "frozen manifest Class assignments; not header-verified",
                             **estimate_hours("AIF", samples)})
    write_tsv(output / "stage4b-download-only-aif.tsv", held,
              ["repository", "accession", "unit_id", "group_id", "known_bytes", "size_known", "file_count_proxy", "file_count_basis",
               "console_hours_min", "console_hours_max", "file_count_known"])
    counts = {repo: dict(Counter((r["status"] + ":" + r["tier"]) for r in remaining if r["repository"] == repo))
              for repo in ("metabobank", "mb_post")}
    summary = {"review_totals": review["totals"], "remaining": counts,
               "stage4b_download_only_aif": {"units": len(held),
                    "console_hours_min": sum(u["console_hours_min"] for u in held),
                    "console_hours_max": sum(u["console_hours_max"] for u in held)},
               "ledger_snapshots": review["ledger_snapshots"]}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    (output / "summary.md").write_text(inventory_summary(summary, review["summary"]), encoding="utf-8")
    return summary


def inventory_summary(summary: Mapping[str, Any], tiers: list[dict[str, Any]]) -> str:
    totals = summary["review_totals"]
    lines = ["# Next-campaign inventory", "", "Read-only review, not an approval or a runnable campaign.", "",
             f"- Current units: {totals['current_units']:,}.",
             f"- Proposed for review: {totals['planned_for_review']:,}; review-blocked: {totals['review']:,}; excluded: {totals['excluded']:,}.",
             f"- Distinct transfer objects: {totals['distinct_objects']:,}; known lower bound: {totals['known_bytes_lower_bound'] / 1024**4:.2f} TiB; unknown-size objects: {totals['unknown_size_objects']:,}.",
             "", "## Pools", "",
             "| Repository | Tier | Units | Known TiB | Unknown objects | Console hours |",
             "| --- | --- | ---: | ---: | ---: | ---: |"]
    for row in tiers:
        lines.append(f"| {row['repository']} | {row['tier']} | {row['units']} | "
                     f"{row['known_bytes_lower_bound'] / 1024**4:.2f} | {row['unknown_size_objects']} | "
                     f"{row['console_hours_min']:.1f}-{row['console_hours_max']:.1f} |")
    lines += ["", ("Hours exclude download and review. Unknown modes and ambiguous Both inputs have ranges; "
              "missing file counts are flagged in repository-tiers.tsv, not priced as zero work."),
              "Shared URLs can appear in multiple tier rows. Do not sum tier bytes as global distinct bytes.",
              "", "## Completion Goals", ""]
    for repo, counts in summary["remaining"].items():
        planned = sum(n for state, n in counts.items() if state.startswith("planned_for_review:"))
        reviewed = sum(n for state, n in counts.items() if state.startswith("review:"))
        lines.append(f"- {repo}: {planned} proposed, {reviewed} review-blocked. See metabobank-mbpost-remaining.tsv.")
    aif = summary["stage4b_download_only_aif"]
    lines += ["", "## Download-only AIF", "",
              f"{aif['units']} frozen stage4b units: {aif['console_hours_min']:.1f}-{aif['console_hours_max']:.1f} Console hours at 15-30 files/h.",
              ("This is a frozen Class-assignment proxy, not a header-verified primary-file count. "
              "Per-unit archive claims can share one transfer; inspect group_id and do not add them as distinct bytes."),
              "", "## Review Boundaries", "",
              ("Class records are unapproved proposals. Unknown acquisition is header-first, never a guessed mode. "
              "Historical done/excluded rows require current scope/polarity coverage proof; administrative skips are not permanent exclusions. "
              "Class All cannot substitute for missing sample identity."),
              "", ("blockers.tsv lists all reasons; all-units.tsv includes finished/excluded scopes. "
              "summary.json records the per-ledger read snapshot digests. No raw data were downloaded or analyzed."), ""]
    return "\n".join(lines)
