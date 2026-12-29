"""Fake ports for the campaign runner's tests: a backend, a Catalog, a gate, a disk, a clock and pins.

Nothing here downloads a byte or starts a Console. The fake backend keeps what the real one keeps, where
the real one keeps it: jobs in a registry that outlives the runner process, and the unit manifest on
disk, with the lease owner, the run attempts and the boundary-4 crossing Interactive writes before a
job exists. That is what lets tests/test_campaign_resume.py stop the runner at any commit and check that
it resumes without a second download or a second Console.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from campaign import ledger as ledger_module  # noqa: E402
from campaign import machine, plan, policy, ports  # noqa: E402
from campaign import curated as curated_module  # noqa: E402

SHA = {name: hashlib.sha256(name.encode()).hexdigest() for name in ("console", "extractor", "positive", "negative", "lbm", "auth")}
POSITIVE_MSP = "SyntheticPositive.msp"
NEGATIVE_MSP = "SyntheticNegative.msp"
LBM = "Synthetic.lbm2"


class Crash(BaseException):
    """A runner process stopping dead at a commit. BaseException, so no step's handler catches it."""


class FakeClock:
    def __init__(self) -> None:
        self.moment = datetime(2026, 10, 1, tzinfo=timezone.utc)
        self.slept = 0.0

    def now(self) -> datetime:
        return self.moment

    def sleep(self, seconds: float) -> None:
        self.slept += seconds
        self.moment += timedelta(seconds=max(1.0, float(seconds)))


class FakeDisk:
    def __init__(self, free: int = 10 * 1000**4, total: int = 20 * 1000**4) -> None:
        self.free = free
        self.total = total

    def usage(self, _path: str) -> tuple[int, int]:
        return self.free, self.total

    def tree_bytes(self, path: str) -> int:
        root = Path(path)
        if not root.exists():
            return 0
        return sum(item.stat().st_size for item in root.rglob("*") if item.is_file())


@dataclass
class UnitScript:
    """What the fake backend does for one unit, attempt by attempt."""

    # ok; fail (HTTP 503); corrupt (a checksum that does not match, not the network); stall; hold (bytes keep
    # arriving and the job never ends until it is cancelled); blocked; interrupt; shared (waiting for another
    # unit's lease to fetch a shared object, no bytes of its own, then ok); unsupported_inputs (the attribute stage
    # finds that every declared input is an archive holding no file MS-DIAL opens, and the failed-lease record
    # carries the exclusion disposition of the contract of 2026-10-15); unsupported_inputs_legacy (the same
    # failure as an Interactive before the contract records it: no disposition); content_mismatch (Interactive 0.5.88:
    # a kept member is not the file its listing was approved with, found once the archives are expanded: the store
    # holds the object, the unit's claim on it is still pending, and nothing is linked into its raw tree)
    downloads: list[str] = field(default_factory=lambda: ["ok"])
    # run, split, skip, exclude, none, malformed; aif_hold (Interactive 0.5.31: a skip with hold true for a
    # multi-collision-energy AIF unit, aif_multi_ce_awaiting_console); aif_multi_ce (Interactive 0.5.34: such a unit
    # decided for the Console the preflight is given, else the saved one (World.saved_console): run as AIF under
    # multi_ce_aif_with_console_825 where that Console is in World.consoles_825, held as aif_hold otherwise);
    # aif_multi_ce_differing (the same, its inputs' energy sets differing: Interactive 0.5.36 runs it on record,
    # 0.5.34-0.5.35 held it as aif_collision_energies_differ_between_inputs, World.differing_sets_run)
    disposition: str = "run"
    # Whether the preflight applies its disposition (a campaign unit, Interactive 0.5.17), and whether
    # classify_preflight then does; held: what disposition_hold holds the unit for, if anything.
    applied: bool = True
    classify_applies: bool = True
    held: str = ""
    split_modes: tuple[str, ...] = ("DDA", "SWATH")
    diagnostics: list[str] = field(default_factory=lambda: ["ok"])  # ok, timeout, fail, lose_reply
    # ok, timeout, fail, invalid (an mzTab-M that does not validate), late_fail (the mzTab-M validated and
    # the job failed after), hold, lose_reply, busy_reply; rt_fail (the Console could not select anchors for
    # automatic RT correction: exit -1, no output, its line in the job's log above finalisation's)
    runs: list[str] = field(default_factory=lambda: ["ok"])
    cleanup: str = "ok"  # ok, blocked, unsupported (an Interactive whose cleanup takes no approval)
    # How long each job runs, in 30-second polls of fake time. A job ends when its time is up, whether or
    # not anyone is polling it, as a real job does while the runner is down.
    ticks: int = 2
    # What Interactive's size checks see: the preview's required_download_bytes (size_limit:exceeded above
    # maximum_gb) and the bytes the lease streams (it stops past maximum_gb). 0 is small.
    required_bytes: int = 0
    remote_bytes: int = 0
    # The analytical-order record the prepared metadata's preview carries (Interactive's with_order_source): its
    # order_source, or None for a record that names none; the key is left out when no_order_record.
    order_source: str | None = None
    no_order_record: bool = False
    # The warnings Interactive's guided plan validation raises (level warning; they stop nothing).
    plan_warnings: list[str] = field(default_factory=list)
    # A SCIEX unit deposited as S.wiff2 beside S.wiff (MB-POST MPST000048): its lease gives .wiff2 input candidates
    # (a split part takes its parent's), and Interactive 0.5.55's switch to the .wiff (2026-10-31) reads the unit's
    # acquisition and whether each .wiff has its .wiff.scan beside it.
    wiff2: bool = False
    acquisition: str = "DDA"
    wiff_scan: bool = True
    # Whether the lease downloaded each .wiff as its own object (its download record is the switch's provenance), and
    # what the extractor's read of each .wiff header gives: ok, or anything else for a header that refuses the switch.
    wiff_downloaded: bool = True
    wiff_header: str = "ok"
    # Interactive 0.5.69's comparison of each admitted input's header with the unit's triage (the integration
    # contract's A4): "" for what 0.5.69 records by default ("agree" for a unit whose lease applied a curated
    # selection, nothing for any other), "agree", "disagree" (a skip with hold true, triage_header_disagreement), or
    # "none" for an Interactive that records no reconciliation at all.
    reconciliation: str = ""


def unsupported_inputs_failure(unit: str, *, disposition: bool = True) -> dict[str, Any]:
    """The download_failure Interactive's lease writes when its attribute stage finds that every declared analysis
    input it lacks is a declared archive the extract stage expanded that holds no file MS-DIAL opens
    (match_declared_inputs). With `disposition`, as the contract of 2026-10-15 has it (DeclaredInputsUnsupportedError:
    retryable false and the exclude disposition); without, the plain ValueError of an Interactive before it."""
    reason = (f"Analysis unit {unit} declares its analysis inputs, and 2 of its 2 declared analysis inputs are not in "
              "the download: FILES/batch1.zip, FILES/batch2.zip; 2 of them were archives inside FILES that the extract "
              "stage expanded, and none of the files they held is one MS-DIAL opens (.wiff: 24, .wiff.scan: 24). "
              "Refusing to run it without them.")
    record: dict[str, Any] = {
        "reason": reason, "error_type": "DeclaredInputsUnsupportedError" if disposition else "ValueError",
        "objects_completed": 1, "objects_declared": 1, "stage": "attribute",
    }
    if disposition:
        record["retryable"] = False
        record["disposition"] = {
            "decision": "exclude", "reason": "declared_inputs_unsupported_format",
            "inputs": [
                {"declared": "FILES/batch1.zip", "archive": "FILES/batch1.zip", "files": 24,
                 "suffixes": {".wiff": 12, ".wiff.scan": 12}},
                {"declared": "FILES/batch2.zip", "archive": "FILES/batch2.zip", "files": 24,
                 "suffixes": {".wiff": 12, ".wiff.scan": 12}},
            ],
        }
    return record


# The curated selection arguments of msdial_download_repository_raw (Interactive 0.5.69) the fake records per download.
CURATED_ARGUMENTS = ("curated_selection_path", "original_handoff_sha256", "original_handoff_path", "decision_record_path",
                     "curated_selection_child_key", "curated_selection_validator", "workspace_unit_key")


def reconciliation_block(applied: dict[str, Any], mode: str) -> dict[str, Any]:
    """Interactive 0.5.69's curated_selection_reconciliation for an applied selection, every kept row's header agreeing
    with the triage ("agree"), or the first row's polarity the other one ("disagree"), in the nested per-file shape
    reconcile_curated_selection writes (WS0 decision 3)."""
    technical = applied.get("applied_technical") or {}
    rows = list(applied.get("rows_kept") or []) or [{"row_index": 0, "member_path": "Pos/S1.raw", "basis": "declared"}]
    files = []
    for position, row in enumerate(rows):
        ion = str(row.get("ion_mode") or technical.get("ion_mode") or "positive")
        acquisition = str(row.get("acquisition_mode") or technical.get("acquisition_mode") or "DDA")
        header = ion.capitalize()
        if mode == "disagree" and position == 0:
            header = "Negative" if ion.casefold() == "positive" else "Positive"
        polarity = "agree" if header.casefold() == ion.casefold() else "disagree"
        files.append({"file": str(row.get("member_path")), "member_path": row.get("member_path"),
                      "row_index": row.get("row_index"), "basis": row.get("basis") or "declared", "outcome": "ok",
                      "ion_mode": {"triage": ion, "triage_basis": "row" if row.get("ion_mode") else "unit", "header": header,
                                   "result": polarity},
                      "acquisition_mode": {"triage": acquisition, "triage_basis": "row" if row.get("acquisition_mode") else "unit",
                                           "header": acquisition.upper(), "result": "agree"},
                      "result": "agree" if polarity == "agree" else "disagree",
                      **({"reasons": ["polarity"]} if polarity != "agree" else {})})
    disagree = sum(1 for item in files if item["result"] == "disagree")
    return {"schema": "msdial-curated-selection-reconciliation.v1", "triage_sha256": applied.get("triage_sha256"),
            "analysis_unit_key": applied.get("analysis_unit_key"), "verdict": "disagree" if disagree else "agree",
            "reason": "triage_header_disagreement" if disagree else "", "inspected": len(files),
            "agree": len(files) - disagree, "disagree": disagree, "kept_rows_not_inspected": [], "files": files,
            "retryable": False}


def fake_handoff(unit_id: str, class_proposal_id: str, rows: list[dict[str, Any]] | None = None,
                 extra: dict[str, Any] | None = None, class_proposal: dict[str, Any] | None = None) -> dict[str, Any]:
    """The handoff FakeCatalog writes for a unit (deterministic, so a test can name its sha256 in a triage). It always
    carries the class_proposal key, as the Catalog writes it: null before any Class is saved (the handoff a triage is
    made from), and at run time the proposal with the ratification the runner's boundary-3 save stored
    (fake_class_proposal)."""
    return {"analysis_unit_id": unit_id, "class_proposal_id": class_proposal_id, **dict(extra or {}),
            "class_proposal": class_proposal, **({"sample_metadata": rows} if rows is not None else {})}


def fake_class_proposal(unit_id: str, proposal_id: str, ratification: dict[str, Any] | None) -> dict[str, Any] | None:
    """The class_proposal FakeCatalog's plain handoff carries once save_class ratified it (catalog_ratification), in
    the keys curated.class_binding reads; None before any save."""
    if not ratification:
        return None
    return {"proposal_id": proposal_id, "unit_id": unit_id, "status": "accepted",
            "ratified_by": ratification.get("approval_id", ""), "ratification": ratification}


def catalog_ratification(ratification: dict[str, Any], abstention: bool, at: str) -> dict[str, Any]:
    """msdial_repository_catalog's ratification_record for a ratification as the runner passes it."""
    return {"kind": "campaign_approval", "authorization_schema": "msdial-campaign-authorization.v1", "boundary": 3,
            "approval_id": ratification["approval_id"], "manifest_digest": ratification["manifest_digest"],
            "authorization_sha256": ratification["authorization_sha256"], "campaign_id": ratification["campaign_id"],
            "proposal_id": ratification["proposal_id"], "abstention": bool(abstention), "ratified_at": at}


CATALOG_NEXT_ACTIONS = {
    "inputs": "The sample table and the file listing disagree about the analysis inputs; see analysis_input_issues.",
    "ready": "Pass this handoff to MS-DIAL Interactive for bounded download planning.",
    "resolve": "Resolve required technical metadata and confirm a Class proposal first.",
}


def catalog_shaped_handoff(folder: Path, unit_id: str, class_proposal_id: str | None, rows: list[dict[str, Any]],
                           ratification: dict[str, Any] | None, extra: dict[str, Any] | None = None,
                           assignments: list[dict[str, Any]] | None = None, *, status: str = "accepted",
                           required_review: Sequence[str] = (), input_issues: Sequence[dict[str, Any]] = ()
                           ) -> dict[str, Any]:
    """A handoff in the shape msdial_catalog_reanalysis_handoff writes it (msdial_repository_catalog 4ffa0ff): the
    sample rows, three sidecars written into `folder` and named by absolute paths, the Class proposal as
    Catalog.get_class_proposal returns it (the row's columns with `status`, ratified_by holding the ratification's
    approval_id, the ratification record, the assignments; null where no `class_proposal_id` is named, as before any
    Class is saved), and the readiness fields the builder derives: required_review, blocking_reasons (the
    technical_metadata:* codes, then class_proposal:missing or class_proposal:not_accepted, then analysis_input:* for
    each blocking `input_issues` item), ready_for_download_planning and next_action. Synthetic."""
    folder.mkdir(parents=True, exist_ok=True)
    sidecars = {"file_manifest_path": (f"{unit_id}.files.json", [{"path": "archive.zip", "role": "shared_raw_archive"}]),
                "sample_table_path": (f"{unit_id}.samples.json", rows),
                "analysis_input_manifest_path": (f"{unit_id}.inputs.json", [])}
    named = {}
    for key, (name, value) in sidecars.items():
        target = folder / name
        target.write_text(json.dumps(value, indent=1, sort_keys=True), encoding="utf-8")
        named[key] = str(target.resolve())
    proposal = None if not class_proposal_id else {
        "proposal_id": class_proposal_id, "unit_id": unit_id, "purpose": "Synthetic purpose.", "rationale": "",
        "status": status, "created_at": "2026-11-16T01:00:00+00:00",
        "ratified_by": (ratification or {}).get("approval_id", ""), "selected_fields": [],
        "contrast_definition": {"kind": "abstention"}, "warnings": [], "ratification": ratification,
        "assignments": assignments if assignments is not None else sorted(
            ({"sample_id": str(row.get("sample_id") or ""), "class_label": "All", "values": {}} for row in rows),
            key=lambda item: item["sample_id"]),
    }
    blocking = [f"technical_metadata:{field}" for field in required_review]
    if proposal is None:
        blocking.append("class_proposal:missing")
    elif status != "accepted":
        blocking.append("class_proposal:not_accepted")
    blocking.extend(f"analysis_input:{item['code']}" for item in input_issues if item.get("blocking"))
    next_action = (CATALOG_NEXT_ACTIONS["inputs"] if any(item.get("blocking") for item in input_issues)
                   else CATALOG_NEXT_ACTIONS["ready"] if not required_review and proposal is not None
                   else CATALOG_NEXT_ACTIONS["resolve"])
    return {"analysis_unit_id": unit_id, **dict(extra or {}), "sample_metadata": rows, "class_proposal": proposal,
            "analysis_input_issues": list(input_issues), "required_review": list(required_review),
            "blocking_reasons": blocking, "ready_for_download_planning": not blocking, "next_action": next_action,
            **named}


def handoff_bytes(value: dict[str, Any]) -> bytes:
    """The bytes _write gives a JSON value (FakeCatalog's handoff file)."""
    return json.dumps(value, indent=1, sort_keys=True).encode("utf-8")


def _write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=1, sort_keys=True), encoding="utf-8")


def _read(path: str | Path) -> dict[str, Any] | None:
    location = Path(str(path or ""))
    if not str(path or "").strip() or not location.is_file():
        return None
    return json.loads(location.read_text(encoding="utf-8"))


class ManifestStore:
    """The backend's unit manifests. Held in memory, because opening files is most of a test's time on
    Windows; each manifest file is created on disk once, so the runner's own existence checks see it."""

    def __init__(self) -> None:
        self.values: dict[str, dict[str, Any]] = {}

    @staticmethod
    def key(path: str | Path) -> str:
        return str(Path(str(path))).casefold()

    def write(self, path: str | Path, value: dict[str, Any]) -> None:
        location = Path(str(path))
        if self.key(path) not in self.values and not location.is_file():
            _write(location, {"note": "the fake backend holds this manifest in memory"})
        self.values[self.key(path)] = json.loads(json.dumps(value))

    def read(self, path: str | Path) -> dict[str, Any] | None:
        if not str(path or "").strip():
            return None
        value = self.values.get(self.key(path))
        return json.loads(json.dumps(value)) if value is not None else None


class FakeInteractive:
    def __init__(self, world: "World") -> None:
        self.world = world
        self.jobs: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.download_starts: list[str] = []
        self.console_starts: list[tuple[str, str]] = []
        self.cancels: list[tuple[str, str]] = []
        self.split_release_supported = False
        # Whether discard and release_split_parent take release_disposition_hold (the agreed contract of
        # 2026-10-07); False plays an Interactive 0.5.31 before it, which has the hold and no way to release it.
        self.release_hold_supported = True
        self.split_parts: dict[str, list[str]] = {}
        self.store = ManifestStore()
        self._counter = 0
        self._tries: dict[tuple[str, str], int] = {}
        # Consoles a backend restart left running (restart(orphan_consoles=True)), by job id: the unit and when
        # the Console ends by itself (None: never). Whether the backend that started one still runs, whether
        # kill_orphan can stop one, the orphans it stopped, and every Console start made while another Console
        # (a job's or an orphan's) was still running.
        self.orphans: dict[str, dict[str, Any]] = {}
        self.orphan_backend_alive = False
        self.orphan_unkillable = False
        self.kills: list[str] = []
        self.overlapping_starts: list[tuple[str, list[str]]] = []
        # Interactive 0.5.28's step rule (2026-10-06, msdial-interactive-app#61): the family step of the
        # instrument family it reads from the file (world.instrument_family) is always the coarse step, and a
        # requested step is only recorded (requested_threshold_step), never searched. step_fallback: no multiple
        # of the family step lands in range, and the estimate falls back to a tenth of it (threshold_step the
        # step used, coarse_threshold_step the family step searched first). legacy_estimate: an Interactive
        # before 0.5.28, which searches the step it is asked for (100 unasked) and records threshold_step
        # alone. estimate_patch overrides fields of every estimate.
        self.step_fallback = False
        self.legacy_estimate = False
        self.estimate_patch: dict[str, Any] = {}
        # The accession download store (plan item 15), as far as the runner meets it, for the units whose lease
        # fetches through it (world.unit_objects): each unit's claim on each URL, {state, source, reason}; the URLs
        # whose object the store holds; every fetch a lease made, (unit, url); and what its gc collected. A lease
        # claims its URLs as it starts (a live claim is kept as it is), fetches an object the store does not hold
        # and reuses one it does, and materializes its claims as it completes. Interactive's cleanup and discard
        # release the unit's claims with its raw tree, and the gc then collects every object no live claim keeps,
        # as the real store's does under a campaign approval that deletes raw data. pre_claim_supported false plays
        # an Interactive without pre_claim_downloads.
        self.claims: dict[tuple[str, str], dict[str, Any]] = {}
        self.objects: set[str] = set()
        self.fetches: list[tuple[str, str]] = []
        self.collected: list[str] = []
        self.pre_claim_supported = True
        # Interactive 0.5.55's switch from .wiff2 to .wiff (2026-10-31): whether it has the tool, and whether the reply
        # to a switch it made is lost on the way back.
        self.wiff_fallback_supported = True
        # Interactive 0.5.58's second rule (wiff_first_for_dda, 2026-11-04): false plays an Interactive whose tool takes
        # no rule, which the port answers unsupported for.
        self.wiff_first_supported = True
        self.lose_switch_reply = False
        # The extractor each switch was given to read the .wiff headers with.
        self.switch_extractors: list[str] = []
        # Interactive 0.5.69 (the integration contract's A): whether the download takes a curated selection, whether
        # its lease records the selection it applied, the curated arguments of each download, whether it has the
        # cross-unit check, each check's manifests, and the units it refuses there (unit: (reason code, rule)).
        self.curated_supported = True
        self.curated_recorded = True
        # The triage sha256 the lease records as applied, where a test makes it another than the file's.
        self.curated_recorded_sha: str | None = None
        # The selection_sha256 it records, where a test makes it another than msdial-selection-canonical.v1 gives.
        self.curated_recorded_selection: str | None = None
        self.curated_downloads: list[dict[str, Any]] = []
        self.cross_unit_supported = True
        self.cross_unit_calls: list[list[str]] = []
        self.cross_unit_refusals: dict[str, tuple[str, str]] = {}

    # ---- the download store ----
    def _claim(self, url: str, unit: str, source: str) -> dict[str, Any]:
        claim = self.claims.get((url, unit))
        if claim is None or claim["state"] not in ("pending", "materialized"):
            claim = {"state": "pending", "source": source, "reason": None}
            self.claims[(url, unit)] = claim
        return claim

    def _gc(self) -> None:
        for url in sorted(self.objects):
            if not any(claim["state"] in ("pending", "materialized")
                       for (claimed, _unit), claim in self.claims.items() if claimed == url):
                self.objects.discard(url)
                self.collected.append(url)

    def _release_unit(self, unit: str, reason: str) -> None:
        for (_url, claimant), claim in self.claims.items():
            if claimant == unit and claim["state"] in ("pending", "materialized"):
                claim.update(state="released", reason=reason)
        self._gc()

    def _fetch_or_reuse(self, unit: str) -> dict[str, Any] | None:
        """The store stage of a lease that completed: the unit manifest's download_cache, or None for a unit whose
        lease does not fetch through the store."""
        urls = self.world.unit_objects.get(unit) or []
        if not urls:
            return None
        objects = []
        for url in urls:
            self._claim(url, unit, "lease")
            fetched = url not in self.objects
            action = "reused"
            if fetched:
                action = "refetched" if any(item == url for _unit, item in self.fetches) else "fetched"
                self.fetches.append((unit, url))
                self.objects.add(url)
            self.claims[(url, unit)]["state"] = "materialized"
            objects.append({"url": url, "action": action, "cache_hit": not fetched,
                            "transferred_bytes": 1000 if fetched else 0})
        return {"transferred_bytes": sum(item["transferred_bytes"] for item in objects),
                "objects_fetched": sum(1 for item in objects if not item["cache_hit"]),
                "cache_hits": sum(1 for item in objects if item["cache_hit"]), "objects": objects}

    def pre_claim(self, *, workspace_root: str, units: list[dict[str, Any]]) -> dict[str, Any]:
        self.calls.append(("pre_claim", {"units": [item["analysis_unit_id"] for item in units]}))
        if not self.pre_claim_supported:
            return {"ok": False, "reason": "unsupported", "detail": "Interactive has no pre_claim_downloads (plan item 15)."}
        claimed = []
        for item in units:
            states = [self._claim(entry["url"], item["analysis_unit_id"], "batch_plan")["state"] for entry in item["objects"]]
            claimed.append({"analysis_unit_id": item["analysis_unit_id"], "claims": len(states), "live": len(states)})
        return {"ok": True, "claimed": claimed}

    def release_claims(self, *, workspace_root: str, repository: str, accession: str, unit_id: str, reason: str,
                       authorization_path: str = "") -> dict[str, Any]:
        self.calls.append(("release_claims", {"unit_id": unit_id, "reason": reason,
                                              "authorization_path": authorization_path}))
        released = 0
        for (_url, claimant), claim in self.claims.items():
            if claimant == unit_id and claim["state"] == "pending":
                claim.update(state="released", reason=reason)
                released += 1
        before = len(self.collected)
        if authorization_path:
            self._gc()
        return {"ok": True, "released": released, "collected": self.collected[before:], "kept": [], "refused": []}

    # ---- helpers ----
    def _job_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}{self._counter:04d}"

    def _next(self, unit: str, kind: str, outcomes: list[str]) -> str:
        index = self._tries.get((unit, kind), 0)
        self._tries[(unit, kind)] = index + 1
        return outcomes[min(index, len(outcomes) - 1)]

    def _workspace(self, repository: str, accession: str, unit: str) -> Path:
        return self.world.workspace_root / repository / accession / unit

    def _unit_of_manifest(self, manifest_path: str) -> str:
        return str(((self.store.read(manifest_path) or {}).get("project") or {}).get("analysis_unit_id") or "")

    def _update(self, manifest_path: str | Path, change) -> dict[str, Any]:
        manifest = self.store.read(manifest_path) or {}
        change(manifest)
        self.store.write(manifest_path, manifest)
        return manifest

    def _stamp(self) -> str:
        return policy.iso(self.world.clock.now())

    # ---- ports interface ----
    def read_manifest(self, manifest_path: str) -> dict[str, Any] | None:
        return self.store.read(manifest_path)

    def download(self, **arguments: Any) -> dict[str, Any]:
        self.calls.append(("download", arguments))
        unit = Path(arguments["handoff_path"]).parent.name
        script = self.world.scripts.setdefault(unit, UnitScript())
        if "curated_selection_path" in arguments and not self.curated_supported:
            # An Interactive before 0.5.69: the port's call of a tool that takes no such parameter.
            return {"ok": False, "reason": "unsupported", "tool": "msdial_download_repository_raw",
                    "detail": "msdial_download_repository_raw takes no curated_selection_path, original_handoff_sha256; "
                              "this Interactive predates the campaign contract."}
        outcome = self._next(unit, "download", script.downloads)
        if outcome == "blocked":
            return {"ok": False, "reason": "blocked", "blocking_reasons": ["analysis_input:container_shared_by_samples"]}
        if outcome == "refused_curated":
            # Interactive 0.5.69 refuses a curated selection before any byte (a ValueError of the download tool).
            return {"ok": False, "reason": "exception", "error_type": "ValueError", "tool": "msdial_download_repository_raw",
                    "detail": "curated_selection_not_approved: the triage's sha256 is not the one the approved manifest names"}
        maximum = int(float(arguments["maximum_gb"]) * 1000**3)
        if script.required_bytes > maximum:
            return {"ok": False, "reason": "blocked", "blocking_reasons": ["size_limit:exceeded"],
                    "required_download_bytes": script.required_bytes, "maximum_gb": arguments["maximum_gb"]}
        self.curated_downloads.append({key: value for key, value in arguments.items() if key in CURATED_ARGUMENTS})
        applied: dict[str, Any] = {}
        if arguments.get("curated_selection_path"):
            found = self._apply_curated(arguments)
            if found.get("ok") is False:
                return found
            applied = found if self.curated_recorded else {}
        job = self._job_id("dl")
        workspace = self._workspace(arguments["repository"], arguments["accession"], arguments.get("workspace_unit_key") or unit)
        manifest_path = workspace / "provenance" / "run-manifest.json"
        metadata: dict[str, Any] = {}
        if applied:
            # Where 0.5.69 records the selection it applied: project.repository_metadata.curated_selection (WS0 decision 4).
            metadata["curated_selection"] = applied
        if arguments.get("workspace_unit_key"):
            metadata["workspace_unit_key"] = arguments["workspace_unit_key"]
        self.store.write(manifest_path, {
            "status": "downloading", "project": {"analysis_unit_id": unit, **({"repository_metadata": metadata} if metadata else {})},
            "workspace": str(workspace),
            "raw_directory": str(workspace / "raw"), "output_directory": str(workspace / "output"),
            "download_started_at": self._stamp(), "lease_owner": {"job_id": job},
            "raw_retention_policy": arguments["raw_retention_policy"],
            "campaign_authorizations": [{"boundary": 1, "job_id": job, "validated_at": self._stamp(),
                                         "entry_point": "msdial_download_repository_raw"}],
        })
        self.jobs[job] = {"id": job, "kind": "download", "status": "running", "done_at": self._due(script.ticks), "received": 0,
                          "outcome": outcome, "unit": unit, "manifest_path": str(manifest_path), "maximum_bytes": maximum,
                          "remote_bytes": script.remote_bytes, "repository": arguments["repository"]}
        self.download_starts.append(unit)
        for url in self.world.unit_objects.get(unit) or []:
            # The lease's own claim, as fetch_or_reuse makes it: a pre-claim is kept as it is.
            self._claim(url, unit, "lease")
        return {"ok": True, "job_id": job}

    def _apply_curated(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """What Interactive 0.5.69 records of a curated selection it applied (curated_selection.apply_curated_selection's
        provenance, in the keys the runner reads), or its refusal (ok false, reason_code, retryable false). The handoff
        is bound to the triaged one by sha256, the decision record is read where it is named (or beside the triage) and
        gives the selection its listing, and the selection_sha256 is msdial-selection-canonical.v1, as Interactive
        computes it; tests/test_campaign_interactive_integration.py runs the real code."""
        triage_path = Path(arguments["curated_selection_path"])
        data = triage_path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        triage = json.loads(data.decode("utf-8"))

        def refuse(code: str, message: str) -> dict[str, Any]:
            return {"ok": False, "reason": code, "reason_code": code, "codes": [code], "retryable": False,
                    "detail": f"curated_selection_refused [{code}]: {message}", "error_type": "CuratedSelectionError"}

        if str(arguments.get("original_handoff_sha256") or "") != str(triage.get("catalog_handoff_sha256") or ""):
            return refuse("curated_selection_handoff_mismatch", "the handoff is not the triaged one")
        record = str(arguments.get("decision_record_path") or "")
        if not record:
            beside = [triage_path.with_name(triage_path.stem + ".record.json"),
                      triage_path.with_name(f"{triage.get('unit_id')}.record.json")]
            record = next((str(item) for item in beside if item.is_file()), "")
        listing: dict[str, Any] = {}
        record_sha = ""
        if record:
            bound = curated_module.record_inputs(Path(record), sha)
            if bound["problem"]:
                return refuse("curated_selection_record_mismatch", bound["problem"])
            listing, record_sha = bound["listing"], bound["sha256"]
        child_key = str(arguments.get("curated_selection_child_key") or "")
        child = curated_module._child_of(triage, child_key) if child_key else None
        if child_key and child is None:
            return refuse("curated_selection_child_unknown", f"no child {child_key}")
        allowed = None if child is None else {str(path).casefold() for path in child.get("member_paths") or []}
        kept = [row for row in triage.get("rows") or [] if allowed is None or str(row.get("member_path")).casefold() in allowed]
        technical = dict(triage.get("unit_technical") or {})
        unit_id = str(triage.get("unit_id") or "")
        return {
            "schema": "msdial-curated-selection.v1", "path": str(triage_path),
            "sha256": self.curated_recorded_sha or sha, "triage_sha256": self.curated_recorded_sha or sha,
            "triage_record_sha256": record_sha, "catalog_handoff_sha256": triage.get("catalog_handoff_sha256"),
            "catalog_handoff_verification": "original_read_and_copy_compared" if arguments.get("original_handoff_path") else "handoff_file",
            "original_handoff_sha256": arguments.get("original_handoff_sha256"),
            "analysis_unit_key": f"{unit_id}-{child_key}" if child_key else unit_id, "catalog_analysis_unit_id": unit_id,
            "child_key": child_key or None, "standing": "accepted_decision",
            "unit_technical": technical,
            "applied_technical": {"ion_mode": str((child or {}).get("ion_mode") or technical.get("ion_mode") or ""),
                                  "acquisition_mode": str((child or {}).get("acquisition_mode") or technical.get("acquisition_mode") or "")},
            "validator": arguments.get("curated_selection_validator"),
            "selection_sha256": self.curated_recorded_selection or curated_module.selection_sha256(triage, listing, child),
            "selection_canonical_form": curated_module.SELECTION_CANONICAL_FORM, "selection_listing_entries": len(listing),
            "rows_kept": [{key: row.get(key) for key in ("row_index", "sample_id", "member_path", "ion_mode", "acquisition_mode", "basis", "role")}
                          for row in kept],
            "rows_dropped": [{"row_index": row.get("row_index"), "reason": row.get("reason")} for row in triage.get("excluded_rows") or []],
            "rows_kept_count": len(kept), "rows_dropped_count": len(triage.get("excluded_rows") or []),
        }

    def _due(self, ticks: int) -> Any:
        return self.world.clock.now() + timedelta(seconds=30 * ticks)

    def settle(self) -> None:
        """End every job whose time is up: the backend works whether or not the runner is watching."""
        for job in list(self.jobs.values()):
            if job["status"] in ("queued", "running") and job["outcome"] not in ("stall", "hold") and self.world.clock.now() >= job["done_at"]:
                self._finish(job, "cancelled" if job.get("cancel") else job["outcome"])
        for job_id, orphan in list(self.orphans.items()):
            if orphan["until"] is not None and self.world.clock.now() >= orphan["until"]:
                del self.orphans[job_id]

    def restart(self, *, orphan_consoles: bool = False) -> None:
        """The backend process stops and starts again: what was running is marked interrupted, as
        server.py does on load, and its Consoles died with it - unless orphan_consoles. On Windows a Console
        is not stopped with the backend that started it (no job object), so it runs on, known only from the
        run attempt in the unit manifest (live_run_attempt), until it ends by itself or is stopped."""
        for job in self.jobs.values():
            if job["status"] in ("queued", "running"):
                job["status"] = "interrupted"
                if orphan_consoles and job["kind"] != "download":
                    self.orphans[job["id"]] = {"unit": job["unit"],
                                               "until": None if job["outcome"] == "hold" else job["done_at"]}

    def forget(self) -> None:
        """The registry no longer holds any job (it keeps only its newest hundred)."""
        self.restart()
        self.jobs.clear()

    def job(self, job_id: str) -> dict[str, Any]:
        self.settle()
        job = self.jobs.get(job_id)
        if job is None:
            return {"ok": False, "reason": "job_not_found", "http_status": 404}
        if job["status"] in ("queued", "running"):
            self._advance(job)
        if job["outcome"] == "shared" and job["status"] in ("queued", "running"):
            return {"ok": True, **{key: value for key, value in job.items() if key not in ("done_at", "outcome")},
                    "status": "waiting_for_shared_download"}
        return {"ok": True, **{key: value for key, value in job.items() if key not in ("done_at", "outcome", "logs")}}

    def job_log(self, job_id: str) -> list[str]:
        """The job's kept log, as InteractivePort.job_log reads it; the poll carries none of it."""
        self.calls.append(("job_log", {"job_id": job_id}))
        return list((self.jobs.get(job_id) or {}).get("logs") or [])

    def _advance(self, job: dict[str, Any]) -> None:
        if job.get("cancel"):
            self._finish(job, "cancelled")
            return
        if job["outcome"] == "stall":
            return
        if job["kind"] == "download" and job["outcome"] != "shared":
            job["received"] += 1000
            if (self.store.read(job["manifest_path"]) or {}).get("status") == "downloading":
                self._update(job["manifest_path"], lambda manifest: manifest.update(download_progress_at=self._stamp()))
        if self.world.clock.now() >= job["done_at"] and job["outcome"] != "hold":
            self._finish(job, job["outcome"])

    def _finish(self, job: dict[str, Any], outcome: str) -> None:
        manifest_path = job["manifest_path"]
        outcome = "ok" if outcome == "shared" else outcome
        if job["kind"] == "download":
            if outcome == "ok" and (self.world.outage or job.get("repository") in self.world.outage_repositories):
                outcome = "fail"
            partial = Path(manifest_path).parent.parent / "raw" / "data" / "S1.mzML.part"
            if outcome not in ("ok", "interrupt"):
                # A lease that fails or is cancelled keeps what arrived for the resume.
                partial.parent.mkdir(parents=True, exist_ok=True)
                partial.write_bytes(b"p" * 100)
            else:
                partial.unlink(missing_ok=True)
            if outcome == "ok" and job.get("remote_bytes", 0) > job.get("maximum_bytes", 0) > 0:
                # The lease streams to maximum_gb and stops (repository_reanalysis: the safety limit).
                error = f"Download exceeded the {job['maximum_bytes']}-byte safety limit."
                self._update(manifest_path, lambda manifest: manifest.update(
                    status="download_failed", download_failure={"reason": error, "error_type": "ValueError"}))
                job.update(status="failed", error=error)
                return
            if outcome == "ok":
                workspace = Path(manifest_path).parent.parent
                (workspace / "raw" / "data").mkdir(parents=True, exist_ok=True)
                (workspace / "raw" / "data" / "S1.mzML").write_bytes(b"x" * 1000)
                cache = self._fetch_or_reuse(job["unit"])
                candidates: list[str] = []
                downloads: list[dict[str, Any]] = []
                unit_script = self.world.scripts.get(job["unit"]) or UnitScript()
                if unit_script.wiff2:
                    for stem in ("S1", "S2"):
                        for suffix in (".wiff2", ".wiff", ".wiff.scan"):
                            path = workspace / "raw" / "data" / f"{stem}{suffix}"
                            path.write_bytes(b"w" * 10)
                            if suffix != ".wiff" or unit_script.wiff_downloaded:
                                # The lease's download record of each object, the provenance a switch reads.
                                downloads.append({"path": str(path), "sha256": hashlib.sha256(b"w" * 10).hexdigest()})
                        candidates.append(str(workspace / "raw" / "data" / f"{stem}.wiff2"))
                self._update(manifest_path, lambda manifest: manifest.update(
                    status="raw_metadata_required", input_candidates=candidates,
                    **({"downloads": downloads} if downloads else {}),
                    **({"download_cache": cache} if cache else {})))
                job.update(status="completed", result={"manifest_path": manifest_path})
            elif outcome == "cancelled":
                self._update(manifest_path, lambda manifest: manifest.update(status="download_failed"))
                job.update(status="failed", stop_reason="cancelled", error="cancelled")
            elif outcome == "interrupt":
                job.update(status="interrupted")
            elif outcome == "corrupt":
                error = "Checksum mismatch for S1.mzML: the repository declares another md5."
                self._update(manifest_path, lambda manifest: manifest.update(
                    status="download_failed", download_failure={"reason": error, "error_type": "ValueError"}))
                job.update(status="failed", error=error)
            elif outcome == "coverage_refused":
                failure = {"reason": "attribution_coverage_below_minimum: 12 of 52 sample rows attributed (0.23)",
                           "error_type": "AttributionCoverageError", "stage": "attribute", "retryable": False,
                           "reason_code": "attribution_coverage_below_minimum",
                           "attribution_coverage": {"reason": "attribution_coverage_below_minimum", "coverage": 0.23}}
                self._update(manifest_path, lambda manifest: manifest.update(status="download_failed", download_failure=failure))
                job.update(status="failed", error=failure["reason"], download_failure=json.loads(json.dumps(failure)))
            elif outcome == "content_mismatch":
                for url in self.world.unit_objects.get(job["unit"]) or []:
                    if url not in self.objects:
                        self.fetches.append((job["unit"], url))
                        self.objects.add(url)
                failure = {"reason": "curated_selection_refused [curated_selection_content_mismatch]: 1 of 2 member(s) the "
                                     "curated selection keeps are not what was approved.",
                           "error_type": "CuratedSelectionError", "stage": "extract", "retryable": False,
                           "reason_code": "curated_selection_content_mismatch",
                           "refusal": {"member_count": 1, "members": [{
                               "member_path": "arm/S1.mzML", "archive": "arm_a.zip",
                               "approved": {"archive": "arm_a.zip", "size": 10, "crc32": "0000000A"},
                               "found": {"archive": "arm_a.zip", "size": 20, "crc32": "0000000B"}}]}}
                self._update(manifest_path, lambda manifest: manifest.update(
                    status="download_failed", download_failure=failure,
                    downloads=[{"path": str(partial), "archive": True, "size_bytes": 1000}]))
                job.update(status="failed", error=failure["reason"], download_failure=json.loads(json.dumps(failure)))
            elif outcome in ("unsupported_inputs", "unsupported_inputs_legacy"):
                failure = unsupported_inputs_failure(job["unit"], disposition=outcome == "unsupported_inputs")
                self._update(manifest_path, lambda manifest: manifest.update(status="download_failed", download_failure=failure))
                # server.py: the job's error is str(error). Interactive 0.5.40, the contract's, also gives the job the
                # lease's record verbatim as its download_failure (the disposition among it); an Interactive before
                # the contract (the legacy outcome) gives the job none.
                job.update(status="failed", error=failure["reason"])
                if outcome == "unsupported_inputs":
                    job["download_failure"] = json.loads(json.dumps(failure))
            else:
                failure = dict(self.world.network_error["failure"])
                self._update(manifest_path, lambda manifest: manifest.update(status="download_failed", download_failure=failure))
                job.update(status="failed", error=self.world.network_error["job"])
            return
        exit_code = {"ok": 0, "invalid": 0, "timeout": -3, "cancelled": -4, "rt_fail": -1}.get(outcome, 1)
        kind = "tuning" if job["kind"] == "diagnostic" else "run"

        def close(manifest: dict[str, Any]) -> None:
            for item in manifest.get("run_attempts") or []:
                if item.get("job_id") == job["id"]:
                    item.update(ended_at=self._stamp(), exit_code=exit_code)
            if kind == "run" and self.world.run_libraries is not None:
                # Interactive's finalisation of every production run records the libraries it loaded (0.5.37).
                manifest["console_run_finalisation"] = {
                    "schema": "msdial-console-run-finalisation.v1", "job_id": job["id"],
                    "libraries": json.loads(json.dumps(self.world.run_libraries))}
            if kind == "run" and outcome in ("ok", "late_fail"):
                output = Path(manifest["output_directory"])
                output.mkdir(parents=True, exist_ok=True)
                (output / "result.mztab").write_text("MTD\tmzTab-version\t2.0.0-M\n", encoding="utf-8")
                manifest.update(status="mztab_validated", cleanup_allowed=True,
                                finalized_run={"job_id": job["id"]},
                                mztab_validation={"files": [{"file": str(output / "result.mztab")}]})
            elif kind == "run" and outcome == "invalid":
                # The Console wrote its mzTab-M, and it did not validate.
                output = Path(manifest["output_directory"])
                output.mkdir(parents=True, exist_ok=True)
                (output / "result.mztab").write_text("MTD\tmzTab-version\t2.0.0-M\n", encoding="utf-8")
                manifest.update(status="validation_failed", cleanup_allowed=False)

        self._update(manifest_path, close)
        if outcome == "rt_fail":
            job["logs"] = (["Automatic alignment RT correction: selecting anchors after peak picking and annotation.",
                            "Automatic alignment RT correction failed: Fewer than 3 anchors were found in at least "
                            "50% of the non-blank samples."]
                           + [f"Moved intermediate {index}." for index in range(40)])
            job["error"] = "MS-DIAL Console exited with code -1."
        job.update(status="completed" if exit_code == 0 else "failed", exit_code=exit_code,
                   stop_reason="cancelled" if outcome == "cancelled" else None)

    def cancel(self, job_id: str, reason: str) -> dict[str, Any]:
        self.cancels.append((job_id, reason))
        if job_id in self.jobs:
            self.jobs[job_id]["cancel"] = True
        return {"ok": True, "cancel_requested": True}

    def preflight(self, *, manifest_path: str, extractor_path: str, authorization_path: str,
                  console_path: str = "") -> dict[str, Any]:
        self.calls.append(("preflight", {"manifest_path": manifest_path, "extractor_path": extractor_path,
                                         "authorization_path": authorization_path, "console_path": console_path}))
        if self.world.extractor_refused:
            return {"ok": False, "reason": "raw_metadata_extractor_refused", "codes": ["extractor_not_pinned"],
                    "detail": "raw_metadata_extractor_refused [extractor_not_pinned]: not a pinned build."}
        unit = self._unit_of_manifest(manifest_path)
        script = self.world.scripts.setdefault(unit, UnitScript())
        if script.held:
            # disposition_hold: nothing is read, and the unit keeps whatever disposition it carries.
            return {"completed": False, "extractor_found": True, "preflight_held": {"reason": script.held, "detail": "held"}}
        disposition = script.disposition
        multi = {}
        hold_reason = "aif_multi_ce_awaiting_console"
        warnings: list[str] = []
        if disposition in ("aif_multi_ce", "aif_multi_ce_differing"):
            # Interactive 0.5.34: decided for console_path, else the saved setting, and probed for #825.
            console = (console_path if self.world.preflight_takes_console else "") or self.world.saved_console
            ready = bool(console) and console in self.world.consoles_825
            probe = {"capability": "multi_energy_aif_representative_collision_energy", "available": ready,
                     "console_path": console, "console_source": "argument" if console_path else "setting",
                     "console_assembly": "MSDIALCUI.exe", "assembly_sha256": SHA["console"] if ready else "",
                     "probe": "multi_energy_aif_marker" if ready else ("marker_absent" if console else "no_console_configured")}
            multi = {"multi_energy_aif_console": probe}
            differing = disposition == "aif_multi_ce_differing"
            if ready and differing and not self.world.differing_sets_run:
                # Interactive 0.5.34-0.5.35: inputs whose energy sets differ are held with the #825 Console.
                ready, hold_reason = False, policy.HOLD_CE_DIFFERS
            if ready:
                multi["aif_multi_ce_run"] = {"collision_energies": [10.0, 20.0, 40.0] if differing else [10.0, 20.0],
                                             "rule": "multi_ce_aif_with_console_825"}
                if differing:
                    # Interactive 0.5.36 (user decision, 2026-10-08): run as is, on record.
                    multi["aif_multi_ce_run"].update(energy_sets_differ=True, collision_energy_sets=[
                        {"collision_energies": [10.0, 20.0], "file_count": 1},
                        {"collision_energies": [20.0, 40.0], "file_count": 1}])
                    multi["aif_collision_energies_by_input"] = {"A.mzML": [10.0, 20.0], "B.mzML": [20.0, 40.0]}
                    warnings.append(policy.AIF_CE_SETS_DIFFER_RECORDED)
            disposition = "run" if ready else "aif_hold"
        reconciliation: dict[str, Any] = {}
        current = self.store.read(manifest_path) or {}
        curated = ((current.get("project") or {}).get("repository_metadata") or {}).get("curated_selection")
        mode = script.reconciliation or ("agree" if curated else "")
        if mode in ("agree", "disagree"):
            block = self._reconcile(manifest_path, curated or {}, mode)
            reconciliation = {"curated_selection_reconciliation": block}
            if block.get("verdict") == "disagree":
                disposition, hold_reason = "aif_hold", "triage_header_disagreement"
        hold = disposition == "aif_hold"
        if hold:
            disposition = "skip"
        if disposition != "none":
            record = {
                "schema": policy.DISPOSITION_SCHEMA, "disposition": disposition,
                "reasons": [] if disposition in ("run", "split") else
                [hold_reason] if hold else [f"test_{disposition}"],
                "warnings": warnings, "excluded_inputs": [], "split_key": {"acquisition": True} if disposition == "split" else None,
                "decided_at": self._stamp(),
                "extractor": {"sha256": self.world.extractor_sha, "inventory_sha256": SHA["extractor"],
                              "provenance_status": "verified", "pinned": True},
                "applied": script.applied,
                **({"hold": True} if hold else {}),
                **multi,
                **reconciliation,
            }
            if disposition == "malformed":
                record = {"schema": "other", "disposition": "maybe"}
            self._update(manifest_path, lambda manifest: manifest.update(campaign_disposition=record, status="preflight_passed"))
        return {"completed": True, "extractor_found": True, "status": "preflight_passed"}

    def _reconcile(self, manifest_path: str, applied: dict[str, Any], mode: str) -> dict[str, Any]:
        """The unit's curated_selection_reconciliation (a subclass may compute it with Interactive's own code)."""
        return reconciliation_block(applied, mode)

    def cross_unit_check(self, *, manifest_paths: list[str]) -> dict[str, Any]:
        """msdial_repository_cross_unit_check (0.5.69), in its own result shape: units[i] for manifest_paths[i], each
        verdict "passed" or "refused" with reason and reasons; two or more manifests, else a validation error. Rule D is
        computed over the kept member paths of the triage each manifest's applied selection names."""
        self.calls.append(("cross_unit_check", {"manifest_paths": list(manifest_paths)}))
        if not self.cross_unit_supported:
            return {"ok": False, "reason": "unsupported", "detail": "Interactive has no tool msdial_repository_cross_unit_check."}
        if len(manifest_paths) < 2:
            return {"ok": False, "reason": "validation_error", "error_type": "ValueError",
                    "detail": "A cross-unit check compares two or more unit manifests."}
        self.cross_unit_calls.append(list(manifest_paths))
        computed: dict[str, tuple[str, str, list[str]]] = {}
        if not self.cross_unit_refusals:
            seen: dict[frozenset, str] = {}
            for path in manifest_paths:
                manifest = self.store.read(path) or {}
                applied = ((manifest.get("project") or {}).get("repository_metadata") or {}).get("curated_selection") or {}
                if not applied.get("path") or not Path(applied["path"]).is_file():
                    continue
                triage = json.loads(Path(applied["path"]).read_text(encoding="utf-8"))
                members = frozenset(str(row.get("member_path") or "").casefold() for row in triage.get("rows") or []
                                    if row.get("role") in (None, "sample") and row.get("member_path"))
                if members and members in seen:
                    computed[self._unit_of_manifest(path)] = ("cross_unit_duplicate_inputs", "D", [seen[members]])
                elif members:
                    seen[members] = self._unit_of_manifest(path)
        units = []
        ids = [self._unit_of_manifest(path) for path in manifest_paths]
        for index, path in enumerate(manifest_paths):
            unit = ids[index]
            scripted = self.cross_unit_refusals.get(unit)
            refused = (scripted[0], scripted[1], [other for other in ids if other != unit]) if scripted else computed.get(unit)
            units.append({"index": index, "manifest_path": str(Path(path).resolve()), "label": "", "analysis_unit_id": unit,
                          "verdict": "refused" if refused else "passed", "reason": refused[0] if refused else "",
                          "reasons": [refused[0]] if refused else [], "refused_against": list(refused[2]) if refused else [],
                          "warnings": [], "details": [], "retryable": False, "prior_refusal_stands": False})
        return {"ok": True, "recorded": True, "schema": "msdial-cross-unit-attribution.v1",
                "rule": "cross_unit_attribution_2026_11_16b", "containment_minimum": 0.5,
                "verdict": "refused" if any(item["verdict"] == "refused" for item in units) else "passed",
                "units": units, "overlaps": []}

    def classify(self, *, manifest_path: str, authorization_path: str, console_path: str = "") -> dict[str, Any]:
        """classify_preflight: the recorded preflight decided again under the approval, and applied."""
        self.calls.append(("classify", {"manifest_path": manifest_path, "authorization_path": authorization_path,
                                        "console_path": console_path}))
        unit = self._unit_of_manifest(manifest_path)
        script = self.world.scripts.setdefault(unit, UnitScript())
        if script.classify_applies:
            self._update(manifest_path, lambda manifest: manifest["campaign_disposition"].update(applied=True))
        return {"ok": True, "applied": script.classify_applies, "held": None, "disposition": script.disposition}

    def split_preview(self, *, manifest_path: str) -> dict[str, Any]:
        """plan_acquisition_split: the parts a split would make, each beside the unit's workspace under the unit's name."""
        parent = self.store.read(manifest_path) or {}
        unit = parent["project"]["analysis_unit_id"]
        self.calls.append(("split_preview", {"manifest_path": manifest_path}))
        return {"ok": True, "already_split": parent.get("status") == "split_by_acquisition", "blockers": [],
                "parts": [{"analysis_unit_id": f"{unit}-{mode}", "workspace": str(Path(parent["workspace"]).parent / f"{unit}-{mode}")}
                          for mode in self.world.scripts[unit].split_modes]}

    def split(self, *, manifest_path: str, authorization_path: str) -> dict[str, Any]:
        self.calls.append(("split", {"manifest_path": manifest_path}))
        parent = self.store.read(manifest_path) or {}
        unit = parent["project"]["analysis_unit_id"]
        script = self.world.scripts[unit]
        workspace = Path(parent["workspace"])
        parts = []
        already = parent.get("status") == "split_by_acquisition"
        candidates = list(parent.get("input_candidates") or [])
        for index, mode in enumerate(script.split_modes):
            part = f"{unit}-{mode}"
            part_workspace = workspace.parent / part
            part_manifest = part_workspace / "provenance" / "run-manifest.json"
            if not part_manifest.is_file():
                # Each part holds its share of the parent's inputs, each input in one part, and no downloads of its
                # own: its raw tree is the parent's (raw_owned_by), as Interactive's split writes it.
                self.store.write(part_manifest, {
                    "status": "split_from_parent", "project": {"analysis_unit_id": part}, "workspace": str(part_workspace),
                    "raw_directory": parent["raw_directory"], "output_directory": str(part_workspace / "output"),
                    "split_from": {"analysis_unit_id": unit, "manifest_path": manifest_path},
                    "raw_owned_by": manifest_path,
                    "input_candidates": candidates[index::len(script.split_modes)],
                })
            self.world.scripts.setdefault(part, UnitScript())
            # The shape msdial_split_repository_unit returns (Interactive 0.5.52): every part carries its polarity, ""
            # where the split did not divide by it, and its split key; a mode named dda-pos or dda-neg is such a part.
            polarity = {"pos": "Positive", "neg": "Negative"}.get(mode.rsplit("-", 1)[-1].casefold(), "")
            parts.append({"analysis_unit_id": part, "workspace": str(part_workspace), "manifest_path": str(part_manifest),
                          "acquisition_mode": mode, "polarity": polarity,
                          "split_key": {"acquisition": mode.split("-", 1)[0].upper(), "ion_mobility": False,
                                        "polarity": polarity}})
            self.split_parts.setdefault(manifest_path, [])
            if str(part_manifest) not in self.split_parts[manifest_path]:
                self.split_parts[manifest_path].append(str(part_manifest))
        self._update(manifest_path, lambda manifest: manifest.update(status="split_by_acquisition"))
        return {"written": not already, "already_split": already, "parts": parts}

    def prepare_metadata(self, *, manifest_path: str, authorization_path: str) -> dict[str, Any]:
        manifest = self.store.read(manifest_path) or {}
        self.calls.append(("prepare_metadata", {"manifest_path": manifest_path,
                                                "input_candidates": list(manifest.get("input_candidates") or [])}))
        output = Path(manifest["output_directory"])
        output.mkdir(parents=True, exist_ok=True)
        csv = output / "analysis_files.csv"
        csv.write_text("file_path,acquisition_type\nS1.mzML,DDA\n", encoding="ascii")
        seed = {"parameter_strategy": "auto_peak_range", "project_type": "lcms", "ion_mode": "Positive",
                "output_root": str(output), "workflow_overrides": {"repository_run_manifest": manifest_path}}
        script = self.world.scripts.get(self._unit_of_manifest(manifest_path)) or UnitScript()
        preview: dict[str, Any] = {"answer_seed": seed}
        if not script.no_order_record:
            header = script.order_source == "raw_header_acquisition_start_time"
            preview["analytical_order"] = {"derived_from": script.order_source if header else None,
                                           "order_source": script.order_source, "files_recorded": 1}
        return {"prepared": True, "input_path": str(csv), "preview": preview}

    def switch_to_wiff(self, *, manifest_path: str, failed_job_ids: list[str], authorization_path: str,
                       extractor_path: str = "", rule: str = "") -> dict[str, Any]:
        """Interactive 0.5.55's msdial_switch_repository_unit_to_wiff (2026-10-31), as far as the runner meets it: a DDA
        unit whose .wiff2 inputs each have a .wiff with its .wiff.scan is switched once, the record in the manifest;
        anything else is refused with its reason. wiff_fallback_supported false plays an Interactive without the tool.
        ``rule`` policy.WIFF_FIRST_RULE (0.5.58) switches with no failed job, and refuses failed jobs; the default rule
        refuses a call that names none."""
        rule = rule or policy.WIFF_FALLBACK_RULE
        self.calls.append(("switch_to_wiff", {"manifest_path": manifest_path, "failed_job_ids": list(failed_job_ids),
                                              "rule": rule}))
        if not self.wiff_fallback_supported:
            return {"ok": False, "reason": "unsupported", "detail": "Interactive has no tool msdial_switch_repository_unit_to_wiff."}
        if rule == policy.WIFF_FIRST_RULE and not self.wiff_first_supported:
            return {"ok": False, "reason": "unsupported", "detail": "msdial_switch_repository_unit_to_wiff takes no rule."}
        if (rule == policy.WIFF_FIRST_RULE) == bool(failed_job_ids):
            return {"ok": False, "switched": False, "reason": "rule_mismatch" if failed_job_ids else "no_console_failure",
                    "detail": "refused"}
        manifest = self.store.read(manifest_path) or {}
        script = self.world.scripts.setdefault(self._unit_of_manifest(manifest_path), UnitScript())

        def refused(reason: str, **extra: Any) -> dict[str, Any]:
            return {"ok": False, "switched": False, "reason": reason, "detail": f"refused: {reason}", **extra}

        if manifest.get(policy.WIFF_FALLBACK_FIELD):
            return refused("already_switched", encoding_fallback=manifest[policy.WIFF_FALLBACK_FIELD])
        wiff2 = [item for item in manifest.get("input_candidates") or [] if str(item).casefold().endswith(".wiff2")]
        if not wiff2:
            return refused("no_wiff2_input")
        if script.acquisition != "DDA":
            return refused("not_dda")
        if not script.wiff_scan:
            return refused("wiff_scan_missing")
        # The provenance check: each .wiff's own download record, a split part's from its raw owner's (a part's manifest
        # carries none, review of #88).
        owner = self.store.read((manifest.get("split_from") or {}).get("manifest_path") or "") or {}
        recorded = {ManifestStore.key(item.get("path") or "") for item in
                    [*(manifest.get("downloads") or []), *(owner.get("downloads") or [])]}
        if any(ManifestStore.key(item[: -len(".wiff2")] + ".wiff") not in recorded for item in wiff2):
            return refused("wiff_provenance_unrecorded")
        if script.wiff_header != "ok":
            return refused("wiff_header_refused")
        swaps = [{"from": item, "to": item[: -len(".wiff2")] + ".wiff", "companion": item[: -len(".wiff2")] + ".wiff.scan",
                  "from_relative": Path(item).name, "to_relative": Path(item).name[: -len(".wiff2")] + ".wiff",
                  "sample_id": Path(item).stem} for item in wiff2]
        attempts = {item.get("job_id"): item for item in manifest.get("run_attempts") or []}
        crossing = {"boundary": 4, "entry_point": "msdial_switch_repository_unit_to_wiff", "approval_id": "approval-1",
                    "validated_at": self._stamp()}
        self.switch_extractors.append(extractor_path)
        record = {
            "schema": "msdial-encoding-fallback.v1", "rule": rule, "switched_at": self._stamp(),
            "acquisition_mode": "DDA", "swaps": swaps, "input_candidates_before": list(manifest["input_candidates"]),
            "failed_jobs": [{"job_id": job, "kind": (attempts.get(job) or {}).get("kind"), "failure": "exit_code",
                             "reason": None, "exit_code": (attempts.get(job) or {}).get("exit_code")}
                            for job in failed_job_ids],
            # As Interactive 0.5.56 records them: each header read by the pinned extractor, of exactly one sample, standing
            # in for its own swap's .wiff2.
            "wiff_headers": [{"file": swap["to"], "file_relative": swap["to_relative"], "in_place_of": swap["from"],
                              "outcome": "ok", "polarity": "Positive", "header_console_acquisition_type": "DDA",
                              "sample_count": 1, "extractor_sha256": self.world.extractor_sha} for swap in swaps],
            "extractor": {"sha256": self.world.extractor_sha, "provenance_status": "verified", "pinned": True},
            "campaign_authorization": {key: crossing[key] for key in ("approval_id", "boundary", "entry_point")},
        }
        by_source = {swap["from"]: swap["to"] for swap in swaps}

        def switched(current: dict[str, Any]) -> None:
            current.update(input_candidates=[by_source.get(item, item) for item in current["input_candidates"]],
                           **{policy.WIFF_FALLBACK_FIELD: record})
            current.setdefault("campaign_authorizations", []).append(crossing)

        self._update(manifest_path, switched)
        if self.lose_switch_reply:
            return {"ok": False, "reason": "os_error", "error_type": "TimeoutError", "detail": "timed out"}
        return {"ok": True, "switched": True, policy.WIFF_FALLBACK_FIELD: record}

    def _console(self, kind: str, *, input_path: str, answers: dict[str, Any], authorization_path: str,
                 timeout_seconds: float, idle_timeout_seconds: float) -> dict[str, Any]:
        manifest_path = answers["workflow_overrides"]["repository_run_manifest"]
        unit = self._unit_of_manifest(manifest_path)
        self.calls.append((kind, {"answers": answers, "timeout_seconds": timeout_seconds,
                                  "idle_timeout_seconds": idle_timeout_seconds, "unit": unit}))
        self.settle()
        for job in self.jobs.values():
            if job.get("unit") == unit and job["kind"] != "download" and job["status"] in ("queued", "running"):
                return {"ok": False, "reason": "unit_busy", "live_job_id": job["id"]}
        for job_id, orphan in self.orphans.items():
            # Interactive's single-flight reads the manifest's run attempts too, and names the orphan's job.
            if orphan["unit"] == unit:
                return {"ok": False, "reason": "unit_busy", "live_job_id": job_id}
        running = [job["id"] for job in self.jobs.values() if job["kind"] != "download" and job["status"] in ("queued", "running")]
        if running or self.orphans:
            self.overlapping_starts.append((unit, running + list(self.orphans)))
        script = self.world.scripts.setdefault(unit, UnitScript())
        outcome = self._next(unit, kind, script.diagnostics if kind == "diagnostic" else script.runs)
        job_id = self._job_id("dg" if kind == "diagnostic" else "rn")
        entry = "peak_count_diagnostic" if kind == "diagnostic" else "agent_run"
        attempt_kind = "tuning" if kind == "diagnostic" else "run"

        def record(manifest: dict[str, Any]) -> None:
            manifest.setdefault("campaign_authorizations", []).append(
                {"boundary": 4, "entry_point": entry, "job_id": job_id, "validated_at": self._stamp()}
            )
            manifest.setdefault("run_attempts", []).append(
                {"kind": attempt_kind, "job_id": job_id, "started_at": self._stamp(), "ended_at": None,
                 "backend": {"pid": 1}}
            )

        self._update(manifest_path, record)
        final = {"lose_reply": "ok", "busy_reply": "ok"}.get(outcome, outcome)
        self.jobs[job_id] = {"id": job_id, "kind": kind, "status": "running", "done_at": self._due(self.world.scripts[unit].ticks),
                             "outcome": final, "unit": unit, "manifest_path": manifest_path}
        self.console_starts.append((unit, kind))
        if outcome == "lose_reply":
            return {"ok": False, "reason": "os_error", "detail": "timed out"}
        if outcome == "busy_reply":
            return {"ok": False, "reason": "unit_busy", "live_job_id": job_id}
        return {"started": True, "job_id": job_id}

    def start_diagnostic(self, **arguments: Any) -> dict[str, Any]:
        return self._console("diagnostic", **arguments)

    def start_run(self, **arguments: Any) -> dict[str, Any]:
        return self._console("run", **arguments)

    def estimate(self, *, job_id: str, manifest_path: str, minimum: int, maximum: int, step: int) -> dict[str, Any]:
        self.calls.append(("estimate", {"job_id": job_id, "step": step}))
        job = self.jobs.get(job_id)
        if job is None or job["status"] != "completed":
            return {"ready": False}
        family = self.world.instrument_family
        if self.legacy_estimate:
            chosen = step or 100
            estimate = {"minimum_peak_height": 12 * chosen, "diagnostic_peak_count": 8000, "threshold_step": chosen}
        else:
            named = family.casefold()
            chosen = 1000 if "fourier" in named or "ft-icr" in named or "fticr" in named else 100
            requested = step or None
            estimate = {
                "minimum_peak_height": 12 * chosen, "diagnostic_peak_count": 8000, "threshold_step": chosen,
                "coarse_threshold_step": chosen, "fine_threshold_step": chosen // 10, "step_fallback": False,
                "fallback_reason": None, "instrument_family": family, "requested_threshold_step": requested,
                "requested_step_disposition": (None if requested is None else "family_step" if requested == chosen
                                               else "recorded_only"),
            }
        if self.step_fallback:
            estimate.update(minimum_peak_height=12 * (chosen // 10), threshold_step=chosen // 10,
                            coarse_threshold_step=chosen, step_fallback=True, fallback_reason="no_coarse_step_in_range")
        estimate.update(self.estimate_patch)
        return {"ready": True, "representative": {"instrument_family": family,
                                                  "instrument_family_source": self.world.instrument_family_source,
                                                  "file_name": "QC_05.mzML", "selection_reason": "QC-nearest-run-midpoint"},
                "estimate": estimate}

    def prepare_guided(self, *, input_path: str, answers: dict[str, Any]) -> dict[str, Any]:
        self.calls.append(("prepare_guided", {"answers": answers}))
        manifest_path = (answers.get("workflow_overrides") or {}).get("repository_run_manifest") or ""
        if self.world.prepared_libraries is not None:
            # The run manifest Interactive writes as it prepares the run, with the libraries it will load.
            output = Path((self.store.read(manifest_path) or {})["output_directory"])
            _write(output / "run-manifest.json", {"libraries": json.loads(json.dumps(self.world.prepared_libraries))})
        script = self.world.scripts.get(self._unit_of_manifest(manifest_path)) or UnitScript()
        validation = [{"level": "warning", "message": message} for message in script.plan_warnings]
        return {"plan": {"validation": validation, "ready_to_prepare": True}, "preparation": {}, "messages": []}

    def qa(self, *, manifest_path: str) -> dict[str, Any]:
        return {"ok": True}

    def publication(self, *, manifest_path: str, run_qa: bool) -> dict[str, Any]:
        self.calls.append(("publication", {"run_qa": run_qa}))
        return {"ok": True}

    def data_handoff(self, *, job_id: str) -> dict[str, Any]:
        return {"ok": True}

    def cleanup(self, *, manifest_path: str, authorization_path: str) -> dict[str, Any]:
        self.calls.append(("cleanup", {"manifest_path": manifest_path}))
        unit = self._unit_of_manifest(manifest_path)
        if self.world.scripts.get(unit, UnitScript()).cleanup == "blocked":
            return {"ok": True, "deleted": False, "blockers": ["finalisation_held"]}
        if self.world.scripts.get(unit, UnitScript()).cleanup == "unsupported":
            return {"ok": False, "reason": "unsupported", "detail": "msdial_cleanup_repository_raw takes no campaign_authorization_path"}
        manifest = self.store.read(manifest_path) or {}
        shutil.rmtree(manifest["raw_directory"], ignore_errors=True)
        self._update(manifest_path, lambda current: current.update(status="raw_cleaned"))
        self._release_unit(unit, "raw_cleaned")
        return {"ok": True, "deleted": True}

    def discard_blockers(self, manifest: dict[str, Any]) -> list[str]:
        """What discard_download_lease refuses on, as InteractivePort.discard_blockers reads it."""
        codes = []
        status = manifest.get("status")
        if status in ("mztab_validated", "completed", "raw_cleaned"):
            codes.append("validated_status")
        if status == "downloading" and self.lease_state(manifest) != "gone":
            codes.append("lease_live")
        output = Path(str(manifest.get("output_directory") or ""))
        if str(manifest.get("output_directory") or "") and output.is_dir() and any(
            path.is_file() and path.suffix.casefold() == ".mztab" for path in output.rglob("*")
        ):
            codes.append("mztab_output_exists")
        if any("raw_deletion" in (hold.get("blocks") or []) for hold in manifest.get("finalisation_holds") or []):
            codes.append("finalisation_held")
        if any(self._console_alive(item) for item in manifest.get("run_attempts") or []):
            codes.append("console_live")
        return codes

    def _console_alive(self, attempt: dict[str, Any]) -> bool:
        job = self.jobs.get(attempt.get("job_id"))
        return attempt.get("job_id") in self.orphans or (
            not attempt.get("ended_at") and job is not None and job["status"] in ("queued", "running"))

    @staticmethod
    def held_by_disposition(manifest: dict[str, Any]) -> bool:
        """Interactive f225e9b's unreleased_disposition_hold: an applied skip with hold true, unless an operator's
        skip lifted it (disposition_hold_released_by operator_skip). A discard that did not record the release
        leaves it held, discarded or not (review r9-64)."""
        record = manifest.get("campaign_disposition") or {}
        return (manifest.get("disposition_hold_released_by") != "operator_skip" and record.get("applied") is True
                and record.get("disposition") == "skip" and record.get("hold") is True)

    def _held_parts(self, parent_path: str) -> list[str]:
        return [path for path in self.split_parts.get(parent_path, [])
                if self.held_by_disposition(self.store.read(path) or {})]

    def _unsupported_release(self, release: bool) -> dict[str, Any] | None:
        if release and not self.release_hold_supported:
            return {"ok": False, "reason": "unsupported", "detail": "takes no release_disposition_hold"}
        return None

    def discard(self, *, manifest_path: str, authorization_path: str, unit_id: str, parent_unit_id: str = "",
                release_disposition_hold: bool = False) -> dict[str, Any]:
        """As Interactive discards under the agreed contract of 2026-10-07: a unit or split part its campaign
        disposition holds is never discarded without release_disposition_hold, approval or not; with it the
        discard proceeds and records disposition_hold_released_by operator_skip. A split part's discard deletes
        nothing (its raw data are its parent's) and answers part_ended; a split parent's is its release."""
        self.calls.append(("discard", {"manifest_path": manifest_path, "unit_id": unit_id,
                                       "release_disposition_hold": release_disposition_hold}))
        unsupported = self._unsupported_release(release_disposition_hold)
        if unsupported:
            return unsupported
        manifest = self.store.read(manifest_path) or {}
        if manifest_path in self.split_parts:
            result = self._release_parent(manifest_path, release_disposition_hold)
            if result.get("deleted"):
                self._update(manifest_path, lambda current: current.update(status="discarded"))
            return result
        blockers = self.discard_blockers(manifest)
        if manifest.get("split_from"):
            # A part's discard deletes nothing and keeps its output, an mzTab-M among its failure artifacts
            # (_discard_split_part): only a validated part and a live Console refuse it.
            blockers = [code for code in blockers if code in ("validated_status", "console_live")]
        held = self.held_by_disposition(manifest)
        if held and not release_disposition_hold:
            blockers.append("disposition_held")
        if blockers:
            return {"ok": True, "deleted": False, "blockers": blockers, "detail": "Interactive would refuse: " + ", ".join(blockers)}

        def ended(current: dict[str, Any]) -> None:
            current["status"] = "discarded"
            if held:
                current["disposition_hold_released_by"] = "operator_skip"

        if manifest.get("split_from"):
            self._update(manifest_path, ended)
            return {"ok": True, "deleted": False, "part_ended": True, "raw_release_deferred_to": manifest["split_from"]["manifest_path"]}
        shutil.rmtree(manifest["raw_directory"], ignore_errors=True)
        self._update(manifest_path, ended)
        self._release_unit(self._unit_of_manifest(manifest_path), "discarded")
        return {"ok": True, "deleted": True}

    def release_split_parent(self, *, manifest_path: str, authorization_path: str,
                             release_disposition_hold: bool = False) -> dict[str, Any]:
        self.calls.append(("release_split_parent", {"manifest_path": manifest_path,
                                                    "release_disposition_hold": release_disposition_hold}))
        if not self.split_release_supported:
            return {"ok": False, "reason": "unsupported", "detail": "no split-parent release"}
        unsupported = self._unsupported_release(release_disposition_hold)
        if unsupported:
            return unsupported
        return self._release_parent(manifest_path, release_disposition_hold)

    def _release_parent(self, manifest_path: str, release: bool) -> dict[str, Any]:
        """A held split part keeps its parent's raw data until it is released or run. As Interactive f225e9b's
        cleanup_split_parent and _part_end do, a release with release_disposition_hold lifts the hold of EVERY
        part still held (hold_released), recording disposition_hold_released_by operator_skip on each, whether
        or not an operator skipped that part; without it, any part still held refuses the release.

        Any other part refuses it until its own record says it has ended (plan_split_parent_cleanup): validated,
        skipped or excluded at its preflight, or discarded. A part whose diagnostic failed is still
        preflight_passed there (V4, MPST000063, 2026-10-29)."""
        held = self._held_parts(manifest_path)
        if held and not release:
            return {"ok": True, "deleted": False, "blockers": ["disposition_held"],
                    "detail": f"{len(held)} part(s): its campaign disposition holds it"}
        pending = [path for path in self.split_parts.get(manifest_path, [])
                   if path not in held and not self._part_ended(self.store.read(path) or {})]
        if pending:
            return {"ok": True, "deleted": False, "blockers": ["part_not_ended"],
                    "detail": f"{len(pending)} part(s): it is not recorded as ended, and has not ended"}
        # plan_split_parent_cleanup's condition 4: the parts' inputs are the parent's, each once; a part switched from its
        # .wiff2 to its .wiff counts each .wiff as the .wiff2 it stands in for (review of #88).
        claimed: list[str] = []
        for path in self.split_parts.get(manifest_path, []):
            part = self.store.read(path) or {}
            stands_in = {ManifestStore.key(swap["to"]): swap["from"]
                         for swap in (part.get(policy.WIFF_FALLBACK_FIELD) or {}).get("swaps") or []}
            claimed += [ManifestStore.key(stands_in.get(ManifestStore.key(item), item)) for item in part.get("input_candidates") or []]
        parent_inputs = sorted(ManifestStore.key(item) for item in (self.store.read(manifest_path) or {}).get("input_candidates") or [])
        if sorted(claimed) != parent_inputs:
            return {"ok": True, "deleted": False, "blockers": ["parts_not_the_parents_inputs"],
                    "detail": "they are not the parent's inputs, each once"}
        for path in held:
            self._update(path, lambda current: current.update(status="discarded", disposition_hold_released_by="operator_skip"))
        manifest = self.store.read(manifest_path) or {}
        shutil.rmtree(manifest["raw_directory"], ignore_errors=True)
        self._release_unit(self._unit_of_manifest(manifest_path), "raw_cleaned")
        return {"ok": True, "deleted": True}

    @staticmethod
    def _part_ended(manifest: dict[str, Any]) -> bool:
        if manifest.get("status") in ("mztab_validated", "completed", "raw_cleaned", "discarded"):
            return True
        record = manifest.get("campaign_disposition") or {}
        return record.get("applied") is True and record.get("disposition") in ("skip", "exclude")

    def live_attempt(self, manifest_path: str) -> dict[str, Any] | None:
        self.settle()
        for item in reversed((self.store.read(manifest_path) or {}).get("run_attempts") or []):
            if self._console_alive(item):
                return item
        return None

    def lease_state(self, manifest: dict[str, Any]) -> str:
        job = self.jobs.get((manifest.get("lease_owner") or {}).get("job_id"))
        return "alive" if job is not None and job["status"] in ("queued", "running") else "gone"

    def backend_alive(self, attempt: dict[str, Any]) -> bool:
        """An orphan's backend is the one that restarted, unless the test says it still runs."""
        return self.orphan_backend_alive if attempt.get("job_id") in self.orphans else True

    def kill_orphan(self, attempt: dict[str, Any]) -> bool:
        self.calls.append(("kill_orphan", {"job_id": attempt.get("job_id")}))
        if attempt.get("job_id") in self.orphans and not self.orphan_unkillable:
            del self.orphans[attempt["job_id"]]
            self.kills.append(attempt["job_id"])
            return True
        return False


class FakeCatalog:
    def __init__(self, world: "World") -> None:
        self.world = world
        self.saved: list[dict[str, Any]] = []
        self.runs: dict[str, dict[str, Any]] = {}
        self.drift: set[str] = set()
        # The units whose download URLs the runner asked for (download_objects), call by call.
        self.object_requests: list[list[str]] = []
        # The ratification record save_class stored per unit (catalog_shaped).
        self.ratifications: dict[str, dict[str, Any]] = {}
        # Catalog-shaped handoffs only, by unit id: what the Catalog holds of the Class at the handoff in place of what
        # save_class stored ("proposal_id", "status", "ratification" - None for none), and the technical fields still
        # Unknown (required_review) and the analysis-input issues the builder turns into blocking_reasons.
        self.class_state: dict[str, dict[str, Any]] = {}
        self.required_review: dict[str, list[str]] = {}
        self.input_issues: dict[str, list[dict[str, Any]]] = {}
        # Units whose handoff is written with no class_proposal key at all (not the Catalog's shape, which always
        # writes the key): the shape of a copy edited to drop the Class.
        self.class_key_dropped: set[str] = set()

    def class_decision(self, unit_id: str, purpose: str) -> dict[str, Any]:
        digest = self.world.class_digest(unit_id) + ("-drifted" if unit_id in self.drift else "")
        return {"kind": "abstention", "proposal_id": digest, "selected_fields": [], "assignment_count": 3}

    def save_class(self, *, unit_id: str, purpose: str, kind: str, ratification: dict[str, Any]) -> dict[str, Any]:
        self.saved.append({"unit_id": unit_id, "kind": kind, "ratification": ratification})
        self.ratifications[unit_id] = catalog_ratification(ratification, kind == "abstention",
                                                           self.world.clock.now().isoformat())
        return {"ok": True, "proposal_id": ratification["proposal_id"]}

    # Catalog-shaped handoffs (WS0 decisions A and F): while set, handoff() writes what msdial_catalog_reanalysis_handoff
    # writes - sidecars at absolute paths beside the handoff, and the Class proposal with the ratification save_class
    # recorded (ratified_by and the ratification record) - so the handoff changes with every re-ratification.
    catalog_shaped = False

    def handoff(self, *, unit_id: str, class_proposal_id: str) -> dict[str, Any]:
        path = self.world.root / "catalog-data" / "handoffs" / f"{unit_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        if self.catalog_shaped:
            state = self.class_state.get(unit_id) or {}
            value = catalog_shaped_handoff(path.parent, unit_id, state.get("proposal_id", class_proposal_id),
                                           self.world.handoff_rows.get(unit_id) or [],
                                           state.get("ratification", self.ratifications.get(unit_id)),
                                           self.world.handoff_extra.get(unit_id), status=state.get("status", "accepted"),
                                           required_review=self.required_review.get(unit_id) or (),
                                           input_issues=self.input_issues.get(unit_id) or ())
            if unit_id in self.class_key_dropped:
                value.pop("class_proposal", None)
            path.write_bytes(handoff_bytes(value))
            return {"ok": True, "handoff_path": str(path), "blocking_reasons": []}
        # The plain handoff carries the Class as the Catalog does once the runner's boundary-3 save ratified it, so it
        # differs from the triaged one (class_proposal null) only in what the Class decides.
        proposal = fake_class_proposal(unit_id, class_proposal_id, self.ratifications.get(unit_id))
        value = fake_handoff(unit_id, class_proposal_id, self.world.handoff_rows.get(unit_id),
                             self.world.handoff_extra.get(unit_id), proposal)
        if unit_id in self.class_key_dropped:
            value.pop("class_proposal", None)
        path.write_bytes(handoff_bytes(value))
        return {"ok": True, "handoff_path": str(path), "blocking_reasons": []}

    def copy_handoff(self, response: dict[str, Any], destination: Path,
                     class_proposal: dict[str, Any] | None = None) -> dict[str, Any]:
        return ports.copy_handoff(response, destination, class_proposal)

    def download_objects(self, unit_ids: list[str]) -> dict[str, Any]:
        self.object_requests.append(list(unit_ids))
        return {"ok": True, "units": {unit: list(self.world.unit_objects.get(unit) or []) for unit in unit_ids}}

    def record_run(self, **values: Any) -> dict[str, Any]:
        self.runs[values["run_id"]] = values
        return {"ok": True, "recorded": True}


class FakeGate:
    """The gate, as GatePort reads its --json report. `fails` names the checks a point FAILs, by point or by
    (unit, point) (by default
    SUM-1 at an exit 2 of pre_cleanup and final, and none before production); `unevaluated` names, the same
    way, the checks it leaves not evaluable where they are required; `run_policy` is each check's run_policy
    when the gate states one, and while it is empty the report states none. `no_report`, by point or by
    (unit, point), ends a run as GatePort reads a gate that gave no usable report: "timeout", "error" (a
    crash, an exit code the gate does not define), "exit_3", "unparsable", or "raise" (the port raises)."""

    def __init__(self) -> None:
        self.exits = {"before_production": 0, "pre_cleanup": 4, "final": 4}
        self.fails: dict[Any, list[str]] = {}
        self.unevaluated: dict[Any, list[str]] = {}
        self.run_policy: dict[str, str] = {}
        self.no_report: dict[Any, str] = {}
        self.runs: list[tuple[str, str]] = []
        self.detail = ""

    def run(self, workspace: str, point: str, report_path: Path) -> dict[str, Any]:
        unit = Path(workspace).name
        self.runs.append((unit, point))
        verdict = {"stage": ports.GATE_STAGES[point], "strict": True, "gate_commit": "fake", "report_parsed": False}
        ending = self.no_report.get((unit, point), self.no_report.get(point, ""))
        if ending == "raise":
            raise OSError("the gate's interpreter could not be started")
        if ending == "timeout":
            return {**verdict, "outcome": "timeout", "detail": "The gate did not finish within 1200 s."}
        if ending in ("error", "exit_3", "unparsable"):
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_bytes(b"" if ending == "exit_3" else b"Traceback (most recent call last):\n")
            exit_code = {"error": None, "exit_3": 3, "unparsable": 2}[ending]
            return {**verdict, "outcome": "error" if exit_code is None else "ran", "exit_code": exit_code,
                    "report_path": str(report_path), "detail": f"fake gate: {ending}"}
        exit_code = self.exits[point]
        default = ["SUM-1"] if exit_code == 2 and point != "before_production" else []
        fails = self.fails.get((unit, point), self.fails.get(point, default))
        unevaluated = self.unevaluated.get((unit, point), self.unevaluated.get(point, []))

        def stated(check: str) -> dict[str, str]:
            return {"run_policy": self.run_policy[check]} if check in self.run_policy else {}

        report = {"checks": [{"check_id": check, "status": "fail", **stated(check)} for check in fails]
                  + [{"check_id": check, "status": "not_evaluable", "required": True, **stated(check)} for check in unevaluated]}
        if self.run_policy:
            report["checks"] += [{"check_id": check, "status": "pass", "run_policy": rule}
                                 for check, rule in self.run_policy.items() if check not in fails and check not in unevaluated]
        report["strict_failures"] = list(unevaluated) + (["READ-1"] if exit_code == 4 else [])
        report_path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps({"point": point, "exit": exit_code, **report}).encode()
        report_path.write_bytes(data)
        blocking, source = policy.run_blocking_failures(report)
        return {**verdict, "outcome": "ran", "report_parsed": True,
                "exit_code": exit_code, "fail_ids": sorted(fails), "blocking_fail_ids": blocking, "run_policy_source": source,
                "blocking_unevaluated_ids": policy.run_blocking_unevaluated(report),
                "run_policy_mismatches": policy.run_policy_mismatches(report),
                "strict_hold_ids": report["strict_failures"], "stage_reached": "B10",
                "report_path": str(report_path), "report_sha256": hashlib.sha256(data).hexdigest(),
                **({"detail": self.detail} if self.detail else {})}


class FakePins:
    def __init__(self, recorded: dict[str, Any]) -> None:
        self.values = json.loads(json.dumps(recorded))

    def current(self) -> dict[str, Any]:
        return json.loads(json.dumps(self.values))


class World:
    """One campaign on a temporary directory, with its fakes and its ledger."""

    def __init__(self, root: Path, unit_ids: list[str], *, policy_values: dict[str, Any] | None = None,
                 retention: str = "delete_after_validated_output", covers: tuple[str, ...] = ("1", "3", "4", "5", "split"),
                 known_bytes: int = 10 * 1000**3, size_known: bool = True, legacy_policy: bool = False,
                 library_modes: bool = False, console_version: str | None = None,
                 download_groups: dict[str, list[str]] | None = None, template_pin: bool = False,
                 console_record_matches: bool = True, manifest: dict[str, Any] | None = None,
                 catalog_units: dict[str, str] | None = None, handoff_rows: dict[str, list[dict[str, Any]]] | None = None,
                 handoff_extra: dict[str, dict[str, Any]] | None = None) -> None:
        self.root = root
        self.workspace_root = root / "analysis"
        self.directory = self.workspace_root / "_campaigns" / "test-campaign"
        self.directory.mkdir(parents=True)
        self.clock = FakeClock()
        self.disk = FakeDisk()
        self.scripts: dict[str, UnitScript] = {}
        # While set, every download that would have finished fails with HTTP 503: the repository is down. The
        # repositories named in outage_repositories are down while the others are up.
        self.outage = False
        self.outage_repositories: set[str] = set()
        # How a download that fails on the network ends: the job's error (server.py: str(error)) and the
        # download_failure the lease writes into the unit manifest, the only place its type is kept.
        self.network_error: dict[str, Any] = {
            "job": "HTTP 503", "failure": {"reason": "HTTP Error 503: Service Unavailable", "error_type": "HTTPError"},
        }
        # While set, Interactive refuses every campaign preflight: the extractor is not a verified, pinned build.
        self.extractor_refused = False
        # The Consoles with MsdialWorkbench #825 (Interactive 0.5.34's probe finds its markers), and the Console
        # Interactive's saved setting names, which a preflight given no console_path decides for.
        self.consoles_825: set[str] = set()
        self.saved_console = ""
        # While false, a preflight decides for the saved Console whatever console_path it is sent, as Interactive
        # did for a runner that sent none.
        self.preflight_takes_console = True
        # Interactive 0.5.36 runs a multi-energy AIF unit whose inputs' energy sets differ (disposition
        # "aif_multi_ce_differing"), on record; while false it holds it as 0.5.34-0.5.35 did.
        self.differing_sets_run = True
        self.extractor_sha = SHA["extractor"]
        self.instrument_family = "QTOF"
        self.instrument_family_source = "mzml_instrument_configuration"
        self.private_directory = root / "private libraries" / "vault"
        self.private_directory.mkdir(parents=True)
        self.libraries = {}
        for name in (POSITIVE_MSP, NEGATIVE_MSP, LBM):
            path = self.private_directory / name
            path.write_text("NAME: synthetic\n", encoding="utf-8")
            self.libraries[name] = str(path)
        manifest_path = self.directory / "campaign-manifest.json"
        # The approved manifest's bytes: {} unless the test plans its units (a curated selection is read from it).
        manifest_bytes = policy.canonical_json(manifest) if manifest is not None else b"{}"
        manifest_path.write_bytes(manifest_bytes)
        self.digest = "sha256:" + hashlib.sha256(manifest_bytes).hexdigest()
        authorization = self.directory / "campaign-authorization.json"
        authorization.write_text(json.dumps({"schema": "msdial-campaign-authorization.v1", "approval_id": "approval-1"}), encoding="utf-8")
        values = {"poll_seconds": 30.0, **(policy_values or {})}
        self.pins = {
            "console": {"path": "C:/fake/MSDIALCUI.exe", "exists": True, "binary_sha256": SHA["console"],
                        "assembly_sha256": SHA["console"], "inventory_sha256": SHA["console"]},
            "extractor": {"path": "C:/fake/RawMetadataConsoleApp.exe", "exists": True, "binary_sha256": SHA["extractor"],
                          "inventory_sha256": SHA["extractor"]},
            "libraries": [{"name": POSITIVE_MSP, "sha256": SHA["positive"], "bytes": 16},
                          {"name": NEGATIVE_MSP, "sha256": SHA["negative"], "bytes": 16},
                          {"name": LBM, "sha256": SHA["lbm"], "bytes": 16}],
            "interactive": {"version": "0.5.16", "commit": "a" * 40, "dirty": False},
            "catalog": {"version": "0.6.1", "commit": "b" * 40, "dirty": False},
            "gate": {"commit": "c" * 40, "dirty": False},
        }
        if library_modes:
            # As the plan pins them since 2026-10-24 (plan.library_pins): each with its role and the ion modes it serves.
            modes = {POSITIVE_MSP: ["Positive"], NEGATIVE_MSP: ["Negative"], LBM: ["Positive", "Negative"]}
            for item in self.pins["libraries"]:
                item.update(role="lbm" if item["name"] == LBM else "msp", ion_modes=modes[item["name"]])
        if console_version is not None:
            # The version a build record gives, and whether that record is of the pinned bytes (console_record_matches;
            # since review 2 ports.PinReader.console records no version from one that is not).
            self.pins["console"].update(version=console_version, provenance_matches=console_record_matches)
        if template_pin:
            # As the plan pins it since review 2 (ports.PinReader.template): the parameter template, by its sha256.
            self.pins["template"] = {"name": "synthetic-template.txt", "exists": True,
                                     "sha256": hashlib.sha256(b"template").hexdigest(), "bytes": 8, "named_by": "settings"}
        # What Interactive's finalisation of a production run records it loaded (console_run_finalisation.libraries),
        # by default a Positive unit's approved libraries; None records none. And the libraries the run manifest names
        # as the run is prepared (output/run-manifest.json); None writes no run manifest, as before.
        self.run_libraries: list[dict[str, Any]] | None = [
            {"name": POSITIVE_MSP, "filename": POSITIVE_MSP, "role": "msp", "sha256": SHA["positive"], "private": True},
            {"name": LBM, "filename": LBM, "role": "lbm", "sha256": SHA["lbm"], "private": True},
        ]
        self.prepared_libraries: list[dict[str, Any]] | None = None
        self.campaign = {
            "campaign_id": "test-campaign", "pool": "declared", "manifest_path": str(manifest_path),
            "manifest_digest": self.digest, "analysis_purpose": "annotation of every experimental spectrum",
            "workspace_root": str(self.workspace_root), "raw_retention_policy": retention,
            "catalog_database": str(root / "catalog.sqlite"), "authorization_path": str(authorization),
            "authorization_sha256": SHA["auth"], "policy": {
                key: value for key, value in policy.CampaignPolicy.from_dict(values).as_dict().items()
                # legacy_policy: a policy recorded before the automatic RT correction fields (2026-10-07).
                if not (legacy_policy and key.startswith("automatic_rt_correction"))
            },
            "profile": {
                "schema": "msdial-campaign-profile.v1",
                "answers": {"library_strategy": "existing", "use_retention_time_for_annotation": False},
                "by_ion_mode": {
                    "Positive": {"libraries": {"msp_paths": [f"library:{POSITIVE_MSP}"], "lbm_path": f"library:{LBM}"}},
                    "Negative": {"libraries": {"msp_paths": [f"library:{NEGATIVE_MSP}"], "lbm_path": f"library:{LBM}"}},
                },
            },
            "pins": self.pins,
        }
        self.approval = {"approval_id": "approval-1", "manifest_digest": self.digest, "approved_by": "Test Person",
                         "approved_at": "2026-10-01T00:00:00+00:00", "statement": "Approved for the test.", "covers": list(covers)}
        # download_groups: the units that share download objects, by group id, as the Catalog's download_plan groups
        # them; each such group's units share one accession and fetch one object (unit_objects, by URL). Every other
        # unit is a group of its own and fetches nothing through the fake store.
        grouped = {unit: group for group, members in (download_groups or {}).items() for unit in members}
        first = {group: unit_ids.index(members[0]) for group, members in (download_groups or {}).items()}
        self.unit_objects: dict[str, list[str]] = {
            unit: [f"https://repository.example/download/{group}.tar"] for unit, group in grouped.items()}
        planned = {str(item.get("unit_key")): item["approved_class_digest"] for item in (manifest or {}).get("units") or []
                   if item.get("class_from_selection")}
        self.units = [
            {"unit_key": unit, "catalog_unit_id": (catalog_units or {}).get(unit, unit), "repository": "metabolights",
             "accession": f"MTBLS{first.get(grouped.get(unit, ''), index) + 9000}",
             "order_index": index, "download_group_id": grouped.get(unit, f"group-{index}"),
             # The manifest's own digest where the campaign derives the Class, else the fake Catalog's.
             "approved_class_digest": planned.get(unit) or self.class_digest((catalog_units or {}).get(unit, unit)),
             "class_kind": "abstention", "known_bytes": known_bytes, "size_known": int(size_known), "has_archive": 0,
             "instrument": "Agilent 6545 Q-TOF", "ion_mode": "Positive"}
            for index, unit in enumerate(unit_ids)
        ]
        self.groups = [{"group_id": group, "unit_count": len(members), "known_bytes": known_bytes, "size_known": size_known}
                       for group, members in (download_groups or {}).items()]
        self.groups += [{"group_id": f"group-{index}", "unit_count": 1, "known_bytes": known_bytes, "size_known": size_known}
                        for index, unit in enumerate(unit_ids) if unit not in grouped]
        # The sample rows the fake Catalog's handoff of each unit lists (sample_metadata), where a test gives them.
        self.handoff_rows: dict[str, list[dict[str, Any]]] = dict(handoff_rows or {})
        # Further fields of a unit's handoff (accession, repository, technical settings), where a test gives them.
        self.handoff_extra: dict[str, dict[str, Any]] = dict(handoff_extra or {})
        self.ledger_path = self.directory / "ledger.sqlite"
        with ledger_module.Ledger(self.ledger_path, durable=False) as book:
            # A manifest that plans its units records, as approve does, the decision events of its curated selections
            # (plan.decision_events) in the approval's own transaction.
            book.create(self.campaign, self.approval, self.units, self.groups, "2026-10-01T00:00:00+00:00",
                        events=plan.decision_events(manifest, self.digest, self.approval) if manifest is not None else ())
        self.interactive = FakeInteractive(self)
        self.catalog = FakeCatalog(self)
        self.gate = FakeGate()
        self.pin_source = FakePins(self.pins)

    @staticmethod
    def class_digest(unit_id: str) -> str:
        return hashlib.sha256(("class:" + unit_id).encode()).hexdigest()[:20]

    def ports(self) -> machine.Ports:
        return machine.Ports(interactive=self.interactive, catalog=self.catalog, gate=self.gate, disk=self.disk,
                             clock=self.clock, pins=self.pin_source, available_commit=lambda:1024**4)

    def open(self, commit_hook=None) -> ledger_module.Ledger:
        return ledger_module.Ledger(self.ledger_path, commit_hook=commit_hook, durable=False)

    def runner(self, book: ledger_module.Ledger) -> machine.Runner:
        return machine.Runner(book, self.ports(), resources={"libraries": self.libraries})

    def run(self, *, max_iterations: int = 2000, commit_hook=None) -> dict[str, Any]:
        with self.open(commit_hook) as book:
            return self.runner(book).run(until_idle=True, max_iterations=max_iterations)
