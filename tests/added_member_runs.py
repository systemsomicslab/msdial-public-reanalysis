"""Runs of kept rows and added members, made by Interactive's own functions of small made-up files and read by the gate.

usage: added_member_runs.py <Interactive 0.5.90 or later> <a short, empty folder>  ->  <folder>/verdicts.json

Each run: a Catalog handoff and a triage -> the project -> a real lease of a made-up archive -> the raw-header preflight
with the stand-in extractor of Interactive's tests -> msdial_prepare_repository_reanalysis -> the gate's
before-production stage. Nothing is hand-written but the handoff, the triage and the headers. Run as a process of its own
(test_verify_added_members.py), because Interactive's tests, whose fixtures it uses, share module names with this
repository's. No download, no Console and no backend.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

INTERACTIVE, OUT = Path(sys.argv[1]), Path(sys.argv[2])
SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.dont_write_bytecode = True
sys.path.remove(str(Path(__file__).resolve().parent))
os.environ["LOCALAPPDATA"] = os.environ["APPDATA"] = str(OUT / "config")     # no settings of the machine's own
(OUT / "config").mkdir(parents=True, exist_ok=True)
sys.path[:0] = [str(SCRIPTS), str(INTERACTIVE), str(INTERACTIVE / "tests")]

import test_added_members_beside_rows as beside  # noqa: E402  (Interactive's)
import test_curated_added_only_and_polarity_split as made  # noqa: E402  (Interactive's)
import test_mzxml_conversion as mzxml  # noqa: E402  (Interactive's)
from msdial_app import mcp_server, repository_reanalysis as reanalysis  # noqa: E402
from msdial_app.archives import ExtractionLimits  # noqa: E402
from test_raw_metadata_preflight import _APPROVAL, _Extractor, _PinnedExtractor  # noqa: E402  (Interactive's)

from campaign import curated  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("gate", SCRIPTS / "verify-run-invariants.py")
gate = importlib.util.module_from_spec(_SPEC)
sys.modules["gate"] = gate
_SPEC.loader.exec_module(gate)

VERDICTS: dict[str, dict] = {}
AB = ["A", "A", "B", "B"]


def read(workspace: Path, name: str) -> None:
    VERDICTS[name] = {check.check_id: {"status": check.status, "detail": check.detail, "evidence": check.evidence}
                      for check in gate.verify(workspace, "before-production").checks}


class Run(beside._Beside):
    def runTest(self) -> None:
        """Not a test: a run."""

    def make(self, name: str, *, labels=None, ids=None, modes=None, nothing_declared_kept=None, **options) -> Path:
        self.name, self.modes = name, modes or {}
        self.root = OUT / f"r{len(VERDICTS)}"
        self.root.mkdir(parents=True)
        rows = options.get("rows", beside.ROWS)
        stems = [Path(row).stem for row in rows]
        if labels:
            options["proposal"] = made._abstention(beside.UNIT, stems)
            options["proposal"]["contrast_definition"] = {"kind": "two_group", "groups": sorted(set(labels))}
            for item, label, sample in zip(options["proposal"]["assignments"], labels, ids or stems):
                item.update(class_label=label, sample_id=sample)
        if nothing_declared_kept:
            options["proposal"] = self.campaign_abstention(rows, stems, nothing_declared_kept, options)
        handoff_of, triage_of = made._handoff, made._triage

        def handoff(unit_id, ion, names, data, **rest):
            document = handoff_of(unit_id, ion, names, data, **rest)
            document["files"][0]["checksum"] = hashlib.md5(data).hexdigest()
            for row, sample in zip(document["sample_metadata"], ids or []):
                row.update(sample_id=sample, raw_file=sample.removeprefix("X").replace(".mzXML", ".raw"))
            return document

        def triage(*arguments, **rest):
            document = triage_of(*arguments, **rest)
            for row in [*document["rows"], *document["excluded_rows"]] if ids else []:
                sample = ids[row["row_index"]]
                row.update(sample_id=sample, raw_file=sample.removeprefix("X").replace(".mzXML", ".raw"))
            return document

        def archive(members):
            return made._zip({m: mzxml.dda_32() if m.endswith(".mzXML") else made.MZML for m in members})

        with patch.object(reanalysis, "LEASE_EXTRACTION_LIMITS", ExtractionLimits(reserve_bytes=0)), \
                patch.object(beside, "_zip", archive), patch.object(made, "_handoff", handoff), \
                patch.object(beside, "_triage", triage):
            project = self.unit(modes=modes, **options)
            typed = reanalysis.project_from_dict(project)
            typed.eligible, typed.selection_status, typed.blocking_reasons = True, "eligible", []
            lease = reanalysis.create_download_lease(
                typed, self.root / "a" / "w", 10**9, client=made._Client({made.URL: self.archive}),
                campaign_authorization={**_APPROVAL, "unit_id": project["analysis_unit_id"]})
        return self.prepare(Path(lease["manifest_path"]), name)

    def campaign_abstention(self, rows, stems, labels, options) -> dict:
        """The Class the campaign writes into its own handoff copy where no declared sample is kept."""
        keep, added = list(options["keep"]), options["added"]
        items = [made._item(member, "positive", role) for member, role in added.items()]
        kept = [labels[index] for index in keep]
        block = curated.class_from_selection(
            unit_id=beside.UNIT, purpose="annotation", decision={"proposal_id": "class-1", "selected_fields": ["Group"]},
            on_rows={"counts_before": {label: labels.count(label) for label in labels},
                     "counts_after": {label: kept.count(label) for label in kept}},
            selection={"selection_sha256": curated.selection_sha256(made._triage("", beside.UNIT, list(rows), keep, added=items))},
            files={"rows_by_role": {"qc": len(keep)}, "members_by_role": {role: list(added.values()).count(role) for role in added.values()},
                   "rows_unknown_to_the_class": 0, "members_of_declared_samples": 0})
        return curated.selection_class_proposal(
            block, unit_id=beside.UNIT, purpose="annotation", sample_ids=stems,
            ratification={"approval_id": "a", "manifest_digest": "sha256:" + "0" * 64, "campaign_id": "made-up"},
            at="2026-12-29T00:00:00Z")

    def prepare(self, path: Path, name: str) -> Path:
        """Header preflight, a split into its parts where the headers ask for one, the analysis CSV, the gate."""
        headers = {}
        for item in reanalysis.read_manifest(path)["input_candidates"]:
            mode = next((mode for member, mode in self.modes.items() if Path(member).stem == Path(item).stem), "DDA")
            headers[Path(item).name] = {"method": "FullScan", "polarity": "Positive", "levels": [1], "targets": []} \
                if mode == "MS1" else {"method": mode, "polarity": "Positive"}
        build = self.root / "b"
        extractor = next(build.rglob("RawMetadataConsoleApp.exe")) if build.exists() else _PinnedExtractor.make(build)
        with patch("msdial_app.repository_reanalysis.subprocess.run", side_effect=_Extractor(headers)):
            manifest = reanalysis.run_raw_metadata_preflight(path, extractor)
        disposition = manifest["campaign_disposition"]["disposition"]
        if disposition == "split":
            for part in reanalysis.split_unit_by_acquisition(path, confirmed=True)["parts"]:
                self.prepare(Path(part["manifest_path"]), f"{name}/{part['acquisition_mode']}")
            return path
        assert disposition == "run", manifest["campaign_disposition"]
        with patch.object(mcp_server, "_request_json", side_effect=AssertionError("no backend")):
            assert mcp_server.msdial_prepare_repository_reanalysis(
                hierarchy=None, confirmed=True, manifest_path=str(path))["prepared"]
        workspace = Path(reanalysis.read_manifest(path)["workspace"])
        read(workspace, name)
        return workspace


def edited(workspace: Path, name: str, edit) -> None:
    """The gate over the same run with its analysis CSV edited, and the CSV put back."""
    path = next(workspace.rglob("analysis_files.csv"))
    before = path.read_bytes()
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    columns = list(rows[0])
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(edit(rows))
    read(workspace, name)
    path.write_bytes(before)


def main() -> None:
    pool, blank = beside.POOL, beside.BLANK
    two = {pool: "qc", blank: "blank"}
    # Rows without MS/MS beside added members of every role, one of them MS1 too.
    mixed = {**dict.fromkeys(beside.ROWS, "MS1"), **dict.fromkeys(beside.ROLES, "DDA"), blank: "MS1"}
    parts = {**dict.fromkeys([*beside.ROWS, blank], "DDA"), beside.ROWS[2]: "DIA", beside.ROWS[3]: "DIA", pool: "DIA"}
    runs = {
        "contrast_mixed": dict(labels=AB, modes=mixed, acquisition="mixed", catalog="AIF"),
        "no_declared_sample": dict(keep=(3,), added=two, nothing_declared_kept=["A", "A", "B", "QC"]),
        "made_names": dict(labels=AB, rows=["data/7-std.mzXML", "data/12-std.mzXML", "data/S3.mzXML", "data/S4.mzXML"],
                           ids=["X7.std.mzXML", "X12.std.mzXML", "S3.mzXML", "S4.mzXML"], added={"ms2/Pool_1.mzXML": "qc"}),
        "declared_order": dict(labels=AB, added=two, attributes={"Injection order": ["5", "8", "6", "7"]}),
        "split": dict(labels=AB, added=two, modes=parts, acquisition="mixed"),
    }
    for name, options in runs.items():
        case = Run()
        case.setUp()
        try:
            workspace = case.make(name, **options)
            if name == "contrast_mixed":
                member = Path(pool).stem
                edited(workspace, "row_dropped", lambda rows: [row for row in rows if row["file_name"] != member])
                edited(workspace, "class_changed", lambda rows: [
                    {**row, "class_id": "A"} if row["file_name"] == member else row for row in rows])
        finally:
            case.doCleanups()
    (OUT / "verdicts.json").write_text(json.dumps(VERDICTS, ensure_ascii=False, default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
