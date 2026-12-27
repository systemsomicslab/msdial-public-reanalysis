"""Finished units and their files. Only reads: the ledgers are opened with sqlite's mode=ro, the folders are listed."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign import ledger as campaign_ledger  # noqa: E402

TABLES = {"height": "_Height.txt", "alignment": ".mdalign", "qa": ".qa.tsv", "mztab": ".mzTab"}
OTHER_INPUTS = ("method.txt", "automatic_alignment_rt_correction_summary.tsv", "automatic_alignment_rt_correction_anchors.tsv")
PEAK_IDS = ".mdpeakid.tsv"
PATH_LIMIT = 259  # characters, as long as long paths are not switched on in Windows
CHROMATOGRAMS, PROPERTIES = ".EIC.aef", "_PeakProperties.arf"
# Why a unit is not repaired. Only the last one is a fault: the unit is finished and wanted, and still nothing is done.
EXCLUDED, NOT_FINISHED, INVALID, LEFT_ALONE = "excluded", "not_finished", "invalid", "left_alone"
# What the report step writes, to say how much room it needs.
REPORT_FILES = ("MS_DIAL_Materials_and_Methods.txt", "MS_DIAL_QA_Results.txt", "MS_DIAL_publication_report.json",
                "MS_DIAL_publication_reporting_bundle.zip", "Supplementary_Table_MS_DIAL.tsv", "Supplementary_Table_MS_DIAL.xlsx")


@dataclass
class Unit:
    """One output folder. problem says why it is not repaired and status of which kind that is, note what a person may want to know of it."""

    output: Path
    name: str
    unit_key: str = ""
    repository: str = ""
    accession: str = ""
    campaign: str = ""
    problem: str = ""
    status: str = ""
    note: str = ""
    names: list[str] = field(default_factory=list)
    files: dict[str, Path] = field(default_factory=dict)
    sizes: dict[str, int] = field(default_factory=dict)

    @property
    def workspace(self) -> Path:
        return self.output.parent

    def table_bytes(self) -> int:
        return sum(self.sizes.get(kind, 0) for kind in TABLES)

    def leave(self, problem: str, status: str = LEFT_ALONE) -> None:
        """The first reason counts."""
        if not self.problem:
            self.problem, self.status = problem, status

    def look(self) -> "Unit":
        """Find the files of the unit; a missing or doubled one is its problem."""
        if self.problem:
            return self
        try:
            names = os.listdir(self.output)
        except OSError as error:
            self.leave(f"the output folder cannot be read ({type(error).__name__})")
            return self
        self.names = names
        for kind, ending in {**TABLES, "peak_ids": PEAK_IDS}.items():
            self._one(kind, [self.output / name for name in names if name.endswith(ending)], "*" + ending)
        # MS-DIAL can write its files into folders so deep that Windows takes their path only with this prefix.
        root = _reach(self.output, always=True)
        deep = [self.output / os.path.relpath(os.path.join(folder, name), root) for folder, _, inside in os.walk(root) for name in inside
                if name.endswith((CHROMATOGRAMS, PROPERTIES))]
        for kind, ending in {"chromatograms": CHROMATOGRAMS, "properties": PROPERTIES}.items():
            self._one(kind, [path for path in deep if path.name.endswith(ending)], "*" + ending)
        for name in OTHER_INPUTS:
            if name in names:
                self.files[name] = self.output / name
        if "method.txt" not in self.files:
            self.leave("no method.txt")
        for kind, path in self.files.items():
            self.sizes[kind] = os.stat(_reach(path)).st_size
        reports = [self.output / name for name in REPORT_FILES if name in names]
        if "qa_figures" in names:
            reports += [path for path in (self.output / "qa_figures").iterdir() if path.is_file()]
        self.sizes["reports"] = sum(path.stat().st_size for path in reports)
        return self

    def _one(self, kind: str, found: list[Path], pattern: str) -> None:
        if len(found) == 1:
            self.files[kind] = found[0]
        else:
            self.leave(f"{len(found)} files {pattern} instead of one")

    def below(self, kind: str) -> str:
        return self.files[kind].relative_to(self.output).as_posix()

    def stamps(self) -> dict[str, list[int]]:
        """Size and time of every input, to notice a unit that changes while it is read or after it was repaired."""
        found = {self.below(kind): os.stat(_reach(path)) for kind, path in self.files.items()}
        return {name: [entry.st_size, entry.st_mtime_ns] for name, entry in found.items()}

    def folder_to_read(self) -> Path:
        """The output folder as the program has to be given it, so that it reaches every file of the unit."""
        return Path(_reach(self.output, always=any(len(str(path)) > PATH_LIMIT for path in self.files.values())))

    def recorded_sha256(self) -> dict[str, str]:
        """The check sums the run recorded of its kept files, for the inputs it names; empty for a unit without such a record."""
        try:
            manifest = json.loads((self.workspace / "provenance" / "run-manifest.json").read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return {}
        # The record names the folder as it was on the day of the run; the unit may have been moved or copied since.
        folder = _token(str(manifest.get("output_directory") or self.output)) + os.sep
        kept = {_token(str(item["path"])): str(item["sha256"]).lower() for item in manifest.get("retained_artifact_inventory") or [] if item.get("sha256")}
        found = {kind: kept.get(folder + os.path.normcase(path.relative_to(self.output))) for kind, path in self.files.items()}
        return {kind: digest for kind, digest in found.items() if digest}


def one(output: Path) -> Unit:
    output = output.resolve()
    return Unit(output=output, name=output.parent.name if output.name == "output" else output.name).look()


def _rows(ledger: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    connection = campaign_ledger._connect_existing(ledger)
    try:
        connection.row_factory = sqlite3.Row
        campaign = connection.execute("SELECT campaign_id, created_at, workspace_root FROM campaign").fetchone()
        if campaign is None:
            return {}, []
        rows = connection.execute(
            "SELECT unit_key, catalog_unit_id, repository, accession, state, terminal_reason, outputs_produced, workspace"
            " FROM unit WHERE workspace IS NOT NULL AND workspace <> ''").fetchall()
        return dict(campaign), [dict(row) for row in rows]
    finally:
        connection.close()


def from_campaigns(campaigns: Path, exclude: Iterable[str] = (), only: Iterable[str] = ()) -> tuple[list[Unit], list[str]]:
    """Every unit that produced output, from all <campaigns>/*/ledger.sqlite, and the ledgers that could not be read.

    A workspace can stand in several ledgers (held in one campaign, run in the next): the campaign created last
    decides. A unit held at the end with its output kept is in state done, reason outputs_produced, and is included.
    A name in exclude or only that does not stand for exactly one unit raises ValueError.
    """
    latest: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = {}
    ran: dict[str, list[tuple[str, str, str]]] = {}
    unreadable: list[str] = []
    for ledger in sorted(campaigns.glob("*/ledger.sqlite")):
        try:
            campaign, rows = _rows(ledger)
        except sqlite3.Error as error:
            unreadable.append(f"{ledger.parent.name}: {type(error).__name__}: {error}")
            continue
        for row in rows:
            key = os.path.normcase(os.path.normpath(row["workspace"]))
            created = str(campaign["created_at"])
            if key not in latest or latest[key][0] <= created:
                latest[key] = (created, campaign, row)
            if row["state"] == "done" and row["outputs_produced"]:
                ran.setdefault(row["catalog_unit_id"], []).append((created, campaign["campaign_id"], key))
    with_output = {key: entry for key, entry in latest.items() if entry[2]["outputs_produced"]}
    dropped, chosen = {_token(item) for item in exclude}, {_token(item) for item in only}
    keys = [row["unit_key"] for _, _, row in with_output.values()]
    for name in sorted(dropped | chosen):
        if name not in with_output and keys.count(name) != 1:
            raise ValueError(f"{name} names {keys.count(name)} units with output" + ("; name the workspace" if name in keys else ""))
    units = []
    for key, (created, campaign, row) in with_output.items():
        names = {_token(row["unit_key"]), _token(row["workspace"])}
        if chosen and not names & chosen:
            continue
        # The folder and not the unit key names it: a unit that ran again has the same key in another workspace.
        unit = Unit(output=Path(row["workspace"]) / "output", name=f"{row['accession']}/{Path(row['workspace']).name}", unit_key=row["unit_key"],
                    repository=row["repository"], accession=row["accession"], campaign=campaign["campaign_id"])
        later = sorted(item for item in ran.get(row["catalog_unit_id"], []) if item[0] > created and item[2] != key)
        if later:
            unit.note = f"its catalog unit ran again in {later[-1][1]}"
        if names & dropped:
            unit.leave("excluded by --exclude", EXCLUDED)
        elif row["state"] == campaign_ledger.INVALIDATED_AFTER_DONE:
            unit.leave("its output is invalid (invalidated_after_done)", INVALID)
        elif row["state"] not in campaign_ledger.TERMINAL_STATES:
            unit.leave(f"not finished ({row['state']})", NOT_FINISHED)
        elif not _inside(row["workspace"], campaign["workspace_root"]):
            unit.leave("its workspace is outside the workspace root of its campaign")
        units.append(unit.look())
    return sorted(units, key=lambda unit: (unit.repository, unit.accession, unit.unit_key)), unreadable


def _reach(path: Path, always: bool = False) -> str:
    """The path in the form that Windows also takes when it is longer than PATH_LIMIT."""
    text = str(path)
    if os.name != "nt" or not (always or len(text) > PATH_LIMIT) or text.startswith("\\\\"):
        return text
    return "\\\\?\\" + os.path.abspath(text)


def _is_workspace(text: str) -> bool:
    return os.path.isabs(text) and ("\\" in text or "/" in text)


def _token(text: str) -> str:
    text = text.strip()
    return os.path.normcase(os.path.normpath(text)) if _is_workspace(text) else text


def _inside(path: str, root: str) -> bool:
    path, root = (os.path.normcase(os.path.normpath(item)) for item in (path, root))
    return path.startswith(root.rstrip(os.sep) + os.sep)


def read_list(path: Path) -> list[str]:
    """The units a file names: a workspace or a unit key on every line, or a table (tab separated) with a column of workspaces.

    Of a line with a workspace only the workspace counts. A unit that ran again has the same key in another workspace,
    and a list of the outputs that are not valid must not take the valid ones of the later run with it.
    """
    named = []
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        cells = [cell.strip() for cell in line.split("\t") if cell.strip()]
        if not cells or line.startswith("#"):
            continue
        places = [cell for cell in cells if _is_workspace(cell)]
        if not places and len(cells) > 1:
            if number == 1:
                continue  # the names of the columns
            raise ValueError(f"line {number} names no workspace")
        named += places or cells
    return named
