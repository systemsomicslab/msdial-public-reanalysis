"""Repair alignment cells that MS-DIAL 5 left at 0 although the file has signal (docs/repair-gap-filled-zeros.md).

From October 2025 on (MsdialWorkbench PR #657) the LC-MS gap filler took a flat stretch of zeros for a peak. This script
finds those cells in finished units and writes corrected copies of the tables, without the raw data and without a run of
MS-DIAL: the chromatogram of every cell is stored in the unit. It never changes a file of the unit. Without --confirmed
it writes nothing and prints what it would do.

    python -I -X utf8 scripts/repair-gap-filled-zeros.py <output folder of a unit> --interactive <checkout> [--confirmed]
    python -I -X utf8 scripts/repair-gap-filled-zeros.py --campaigns <folder of the ledgers> --interactive <checkout>
        [--exclude FILE]... [--only UNIT]... [--place FOLDER] [--record FILE] [--confirmed]

--campaigns reads every <folder>/*/ledger.sqlite (read only) and takes each unit that has output, also one held at its
end; a unit still running, one with invalid output and one named in --exclude is listed and left alone.

What it writes, by default into the new folder "corrected" beside the tables of the unit:

- *_Height.txt, *.mdalign, *.qa.tsv, *.mzTab  the four tables; only cells that were a wrong 0 differ (in the mzTab also
  the class means and variations of their rows, and the lines that name this tool)
- gap_filled_zeros_corrected.tsv   every changed cell: row, file, height and time before and after, whether the new
  top is already the detected peak of another row, and how far it lies from the row's own detected peaks
- gap_filled_zeros_undecided.tsv   cells that keep their value because the stored data do not decide them, with the reason
- gap_filled_zeros_summary.json    counts by size, check sums of inputs and outputs, version and commit of this tool;
  by them the next run tells whether the folder is the finished repair of this unit
- the QA figures and the publication report, made again from the corrected QA table with the functions of MS-DIAL
  Interactive (--interactive, a checkout or an unpacked release). --no-reports leaves them out.

The folder is written under the name corrected.partial and renamed when it is complete. A run that was interrupted is
repeated by the same command. A unit is passed over as done before only when its folder "corrected" fits: made by this
version from the files the unit has now, complete, and with the reports when they are asked for. A folder that does not
fit is named with the reason and stays; --replace makes it again. A unit that fails leaves no folder "corrected" and does
not stop the others.

Exit codes: 0 every finished unit that is not excluded is repaired (or a preview), 1 at least one is not, 2 the command
was refused.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import datetime
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from campaign.ports import git_state  # noqa: E402
from gap_repair import TOOL, VERSION, engine, reports, units  # noqa: E402

FOLDER = "corrected"
SUMMARY = "gap_filled_zeros_summary.json"
LISTS = ("gap_filled_zeros_corrected.tsv", "gap_filled_zeros_undecided.tsv")
SCHEMA = "msdial-gap-filled-zeros-repair.v1"
PROCESSES = 4  # programs at a time, whatever the options say
# A unit of which the program cannot decide more than this part of the gap-filled cells does not fit its settings or its
# files. The largest part in 485 units of the campaigns was 4.7 %. The number keeps a very small unit from being judged by a few cells.
UNDECIDED_PART, UNDECIDED_CELLS = 0.10, 50
PATH_LIMIT = 259  # characters, as long as long paths are not switched on in Windows
GB = 1000**3
# Seconds a unit takes, and seconds per GB of its files, with two threads on a busy computer: see the document.
SECONDS = {"start": 4.0, "chromatograms": 9.0, "tables": 27.0, "qa_table": 190.0}
LISTS_PER_TABLE_BYTE = 0.05


def target_of(unit: units.Unit, place: Path | None) -> Path:
    if place is None:
        return unit.output / FOLDER
    # The last folders of the workspace are repository, accession and unit. The unit key would not do: a unit that ran
    # again has the same key in another workspace.
    home = unit.workspace if unit.output.name == "output" else unit.output
    return place.joinpath(*home.parts[1:][-3:], FOLDER)


def summary_of(target: Path) -> dict[str, Any] | None:
    """The summary in a folder this tool finished; None for any other folder."""
    try:
        record = json.loads((target / SUMMARY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) and record.get("schema") == SCHEMA else None


def does_not_fit(record: dict[str, Any], unit: units.Unit, target: Path, with_reports: bool) -> str:
    """Why a finished folder is not the repair of this unit that is asked for; "" when it is.

    Sizes and times are compared, and a check sum only where nothing but the time of a file differs.
    """
    if (record.get("version"), record.get("program_sources_sha256")) != (VERSION, engine.source_sha256()):
        return f"it was made by {'another state of ' if record.get('version') == VERSION else ''}version {record.get('version')} of this tool"
    then, now = record["input_stamps"], unit.stamps()
    other = sorted(name for name in {*then, *now} if name not in then or name not in now or then[name][0] != now[name][0]
                   or (then[name][1] != now[name][1] and sha256(unit.output / name) != record["sha256_inputs"][name]))
    if other:
        return "it was made from other files than the unit has now: " + ", ".join(other[:3]) + (" and others" if len(other) > 3 else "")
    lost = [name for name, size in record["output_sizes"].items() if not (target / name).is_file() or (target / name).stat().st_size != size]
    if lost:
        return "it is not complete: " + ", ".join(lost[:3]) + (" and others" if len(lost) > 3 else "")
    if with_reports and record["report"]["status"] == "not_asked":
        return "it was made without QA and publication report"
    return ""


def replaceable(record: dict[str, Any], target: Path) -> str:
    """Why the folder may not be removed for a new one; "" when everything in it is of this tool."""
    known = {*record.get("sha256_outputs", {}), SUMMARY}
    foreign = [name for name in (path.relative_to(target).as_posix() for path in target.rglob("*") if path.is_file()) if name not in known]
    return f"it holds files this tool did not write, for example {foreign[0]}" if foreign else ""


def longest_path(unit: units.Unit, target: Path, with_reports: bool) -> int:
    """The length of the longest path the repair will use."""
    tables = [unit.files[kind].name for kind in units.TABLES]
    used = [*tables, *LISTS, SUMMARY, *(reports.paths_used(unit.names, tables) if with_reports else [])]
    return len(str(_partial(target))) + 1 + max(map(len, used))


def needed_bytes(unit: units.Unit, with_reports: bool) -> int:
    return int(unit.table_bytes() * (1 + LISTS_PER_TABLE_BYTE)) + (unit.sizes.get("reports", 0) if with_reports else 0)


def expected_seconds(unit: units.Unit, with_reports: bool) -> float:
    size = {kind: unit.sizes.get(kind, 0) / GB for kind in ("chromatograms", "properties", *units.TABLES)}
    seconds = SECONDS["start"] + SECONDS["chromatograms"] * (size["chromatograms"] + size["properties"])
    seconds += SECONDS["tables"] * sum(size[kind] for kind in units.TABLES)
    return seconds + (SECONDS["qa_table"] * size["qa"] if with_reports else 0)


def existing_parent(path: Path) -> Path:
    while not path.exists():
        path = path.parent
    return path


def free_bytes(path: Path) -> int:
    return shutil.disk_usage(existing_parent(path)).free


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(8 << 20):
            digest.update(block)
    return digest.hexdigest()


def _partial(target: Path) -> Path:
    return target.with_name(target.name + ".partial")


def _remove(folder: Path) -> None:
    """Remove a folder of this tool. A read-only file in it is no obstacle, but one that is a link into the unit stays."""
    def again(function: Callable[..., Any], path: str, error: BaseException) -> None:
        if not isinstance(error, PermissionError) or os.stat(path).st_nlink > 1:
            raise error
        os.chmod(path, stat.S_IWRITE)
        function(path)

    shutil.rmtree(folder, onexc=again)


class Lock:
    """A file held open beside the target: the operating system lets go of it when its process ends, however that happens."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.handle: Any = None

    def __enter__(self) -> "Lock":
        self.handle = self.path.open("a+b")
        try:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            raise engine.EngineError("another run of this tool works on the unit") from None
        return self

    def __exit__(self, *_: Any) -> None:
        self.handle.close()
        try:
            self.path.unlink()
        except OSError:
            pass  # another run has opened it meanwhile


def repair(unit: units.Unit, target: Path, options: dict[str, Any], say: Callable[[str], None] = lambda _: None) -> dict[str, Any]:
    """Repair one unit into target. Raises engine.EngineError; target exists only when everything is in it."""
    started = time.monotonic()
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = _partial(target)
    with Lock(target.with_name(target.name + ".lock")):
        if partial.exists():
            say("an interrupted repair is removed and made again")
            _remove(partial)
        if target.exists():
            record = summary_of(target) if options.get("replace") else None
            if record is None or replaceable(record, target):
                raise engine.EngineError(f"{target} exists")
            say("the repair that does not fit is removed and made again")
            _rename(target, partial)  # so that a stop in between leaves nothing that looks finished
            _remove(partial)
        partial.mkdir()
        try:
            summary = _repair_into(unit, partial, options)
            summary["seconds"]["total"] = round(time.monotonic() - started, 1)
            with (partial / SUMMARY).open("x", encoding="utf-8", newline="\n") as handle:
                json.dump(summary, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            _rename(partial, target)
        except Exception:
            with contextlib.suppress(OSError):  # the next run removes what is left
                _remove(partial)
            raise
    return summary


def _rename(source: Path, target: Path) -> None:
    for attempt in range(5):
        if target.exists():
            raise engine.EngineError(f"{target} exists")
        try:
            source.rename(target)
            return
        except PermissionError:  # a virus scanner or an indexer still reads a new file
            if attempt == 4:
                raise
            time.sleep(1 + attempt)


def _repair_into(unit: units.Unit, partial: Path, options: dict[str, Any]) -> dict[str, Any]:
    before, recorded = unit.stamps(), unit.recorded_sha256()
    code = options["code"]
    version = f"{VERSION}+{code['commit'][:12] or 'unknown'}{'.dirty' if code['dirty'] else ''}"
    found = engine.run(options["executable"], unit.output, partial, options["threads"], f"{TOOL} {version}")
    tables = {kind: partial / unit.files[kind].name for kind in units.TABLES}
    missing = [path.name for path in [*tables.values(), *(partial / name for name in LISTS)] if not path.is_file()]
    if missing:
        raise engine.EngineError("the program wrote no " + ", ".join(missing))
    hashed = found.pop("sha256")
    digests = {kind: hashed.get(path.name) or sha256(path) for kind, path in unit.files.items()}
    changed = [unit.files[kind].name for kind, digest in recorded.items() if digests[kind] != digest]
    if changed:
        raise engine.EngineError("refused: not the file the run recorded in its manifest (check sum): " + ", ".join(changed), refused=True)
    undecided = found["undecided_zeros"]["cells"] + found["undecided_cells_with_a_value"]
    if undecided > UNDECIDED_CELLS and undecided > UNDECIDED_PART * found["gap_filled_cells"]:
        raise engine.EngineError(f"refused: {undecided} of {found['gap_filled_cells']} gap-filled cells cannot be decided, so the rule or the settings do not fit the unit", refused=True)
    correction = {"tool": f"{TOOL} {version}", "commit": code["commit"], "corrected": found["corrected"]["cells"]["cells"],
                  "undecided": found["undecided_zeros"]["cells"]}
    if options["interactive"] is None:
        report: dict[str, Any] = {"status": "not_asked", "reason": "--no-reports: the mzTab was not validated again and QA and publication report were not made again"}
    else:
        report = reports.run({
            "interactive": str(options["interactive"]), "output": str(unit.output), "partial": str(partial),
            "tables": [str(path) for path in tables.values()], "mztab": str(tables["mztab"]), "qa_table": str(tables["qa"]),
            "original_qa_table": str(unit.files["qa"]), "correction": correction})
        report["interactive_commit"] = options["interactive_commit"]
        if report["status"] == "failed":
            raise engine.EngineError("the report could not be made again: " + str(report.get("reason")))
        if (report.get("mztab_validation") or {}).get("status") == "failed":
            raise engine.EngineError("the corrected mzTab is not valid: " + "; ".join(report["mztab_validation"]["errors"][:3]))
    outputs = {path.relative_to(partial).as_posix(): path for path in sorted(partial.rglob("*")) if path.is_file()}
    if unit.stamps() != before:
        raise engine.EngineError("a file of the unit changed while it was read")
    return {
        "schema": SCHEMA, "tool": TOOL, "version": VERSION, "commit": code["commit"], "uncommitted_changes": code["dirty"],
        "program_sources_sha256": engine.source_sha256(), "made_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "unit": {"unit_key": unit.unit_key, "accession": unit.accession, "repository": unit.repository, "campaign": unit.campaign},
        "note": "A restored value is what the former gap filler of MS-DIAL gives. It can be the peak of a neighbouring compound.",
        **found, "report": report,
        "inputs_with_the_check_sum_of_the_run": sorted(unit.below(kind) for kind in recorded),
        "sha256_inputs": {unit.below(kind): digest for kind, digest in digests.items()}, "input_stamps": before,
        "sha256_outputs": {name: sha256(path) for name, path in outputs.items()}, "output_sizes": {name: path.stat().st_size for name, path in outputs.items()},
    }


# ---- the command --------------------------------------------------------------------------------------

def _size(count: float) -> str:
    return f"{count / GB:.2f} GB" if count >= 0.1 * GB else f"{count / 1e6:.1f} MB"


def _time(seconds: float) -> str:
    return f"{seconds / 3600:.1f} h" if seconds >= 5400 else f"{seconds / 60:.0f} min" if seconds >= 90 else f"{seconds:.0f} s"


def _already_there(unit: units.Unit, target: Path, with_reports: bool, replace: bool) -> dict[str, Any] | None:
    """The summary when the unit is done before. A folder that does not fit is the unit's problem, or its note with replace."""
    if not target.exists():
        return None
    record = summary_of(target)
    if record is None:
        unit.leave(f"a folder {target.name} exists that this tool did not finish")
        return None
    reason = does_not_fit(record, unit, target, with_reports)
    if not reason:
        return record
    obstacle = replaceable(record, target) if replace else "--replace makes it again"
    if obstacle:
        unit.leave(f"its folder {target.name} does not fit: {reason}; {obstacle}")
    else:
        unit.note = "; ".join(filter(None, [unit.note, f"again: {reason}"]))
    return None


def plan(found: list[units.Unit], place: Path | None, with_reports: bool, jobs: int, reserve: int, replace: bool = False) -> tuple[list[tuple[units.Unit, Path]], dict[int, dict[str, Any]], bool]:
    """Print what would be done. Returns the units to repair, the summaries of those done before by their place in found, and
    whether every volume has room."""
    todo: list[tuple[units.Unit, Path]] = []
    before: dict[int, dict[str, Any]] = {}
    taken: dict[str, str] = {}
    for index, unit in enumerate(found):
        target = target_of(unit, place)
        if not unit.problem:
            key = os.path.normcase(target)
            if key in taken:
                unit.leave(f"its folder would be that of {taken[key]}")
            elif record := _already_there(unit, target, with_reports, replace):
                before[index] = record
                continue
            elif not unit.problem and (length := longest_path(unit, target, with_reports)) > PATH_LIMIT:
                unit.leave(f"a path of {length} characters would be needed and Windows takes {PATH_LIMIT}; --place with a short folder helps")
            taken.setdefault(key, unit.name)
        if unit.problem:
            line = f"left alone: {unit.problem}"
        else:
            todo.append((unit, target))
            line = (f"repair, chromatograms {_size(unit.sizes['chromatograms'])}, tables {_size(unit.table_bytes())}, "
                    f"about {_time(expected_seconds(unit, with_reports))}")
        print(f"{unit.name}: {line}" + (f" ({unit.note})" if unit.note else ""))
    seconds = [expected_seconds(unit, with_reports) for unit, _ in todo]
    expected = max(sum(seconds) / jobs, max(seconds, default=0))
    kinds = {units.EXCLUDED: "excluded", units.NOT_FINISHED: "not finished", units.INVALID: "with invalid output", units.LEFT_ALONE: "finished but left alone"}
    counts = [(sum(unit.status == status for unit in found), text) for status, text in kinds.items()]
    print("\n" + ", ".join([f"{len(todo)} to repair", f"{len(before)} done before", *(f"{count} {text}" for count, text in counts if count)])
          + f"; {jobs} at a time, about {_time(expected)}")
    _list("finished but left alone", [f"{unit.name}: {unit.problem}" for unit in found if unit.status == units.LEFT_ALONE])
    room = True
    volumes: dict[int, list[Any]] = {}
    for unit, target in todo:
        parent = existing_parent(target)
        volumes.setdefault(parent.stat().st_dev, [parent, 0])[1] += needed_bytes(unit, with_reports)
    for parent, needed in volumes.values():
        free = free_bytes(parent)
        enough = free - needed >= reserve
        room = room and enough
        print(f"{parent.anchor or parent}: needs {_size(needed)}, free {_size(free)}, to stay free {_size(reserve)}{'' if enough else ' - NOT ENOUGH'}")
    return todo, before, room


def _list(title: str, lines: list[str]) -> None:
    if lines:
        print(f"{title} ({len(lines)}):\n" + "\n".join("  " + line for line in lines), flush=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="repair-gap-filled-zeros.py", description=(__doc__ or "").splitlines()[0])
    parser.add_argument("output", nargs="?", type=Path, help="output folder of one finished unit")
    parser.add_argument("--campaigns", type=Path, help="folder that holds <campaign>/ledger.sqlite, instead of one output folder")
    parser.add_argument("--only", action="append", default=[], metavar="UNIT", help="with --campaigns: only this unit key or workspace; may be repeated")
    parser.add_argument("--exclude", action="append", default=[], type=Path, metavar="FILE",
                        help="with --campaigns: units to leave alone, a workspace or unit key on every line, or a table with a column of workspaces")
    parser.add_argument("--place", type=Path, metavar="FOLDER", help="write below this folder instead of beside the tables of the unit")
    parser.add_argument("--interactive", type=Path, metavar="FOLDER", help="MS-DIAL Interactive, for the mzTab validation, QA and publication report")
    parser.add_argument("--no-reports", action="store_true", help="correct the tables only")
    parser.add_argument("--replace", action="store_true", help="make a folder of this tool again that does not fit: other version, other inputs, not complete, or without the reports asked for")
    parser.add_argument("--jobs", type=int, default=2, choices=range(1, PROCESSES + 1), help=f"units at a time; they share {PROCESSES} threads (default 2)")
    parser.add_argument("--reserve-gb", type=float, default=500, help="space that has to stay free on the volume (default 500, as the campaigns)")
    parser.add_argument("--record", type=Path, metavar="FILE", help="with --confirmed: append one line of JSON for every unit of the plan, also for those left alone")
    parser.add_argument("--engine-folder", type=Path, default=Path(tempfile.gettempdir()) / "msdial-gap-repair", help="where the built program is kept")
    parser.add_argument("--confirmed", action="store_true", help="write; without it nothing is written")
    return parser


def _refused(message: str) -> int:
    print(f"refused: {message}", file=sys.stderr)
    return 2


def main(arguments: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)  # so that a log can be followed
    options = _parser().parse_args(arguments)
    if (options.output is None) == (options.campaigns is None):
        return _refused("name one output folder, or the folder of the ledgers with --campaigns")
    if options.campaigns is None and (options.only or options.exclude):
        return _refused("--only and --exclude belong to --campaigns")
    if (options.interactive is None) != options.no_reports:
        return _refused("name MS-DIAL Interactive with --interactive, or leave the reports out with --no-reports; one of the two")
    interactive = options.interactive.resolve() if options.interactive else None
    if interactive and not (interactive / "msdial_app" / "materials_methods.py").is_file():
        return _refused(f"{interactive} is not MS-DIAL Interactive")
    place = options.place.resolve() if options.place else None

    unreadable: list[str] = []
    if options.campaigns is not None:
        if not any(options.campaigns.glob("*/ledger.sqlite")):
            return _refused(f"no ledger below {options.campaigns}")
        exclude: list[str] = []
        for path in options.exclude:
            try:
                exclude += units.read_list(path)
            except (OSError, ValueError) as error:
                return _refused(f"{path.name}: {error}")
        try:
            found, unreadable = units.from_campaigns(options.campaigns, exclude, options.only)
        except ValueError as error:
            return _refused(str(error))
        if not found:
            return _refused("no unit with output")
    else:
        if not options.output.is_dir():
            return _refused(f"{options.output} is not a folder")
        found = [units.one(options.output)]
        if found[0].problem:
            return _refused(found[0].problem)
    for line in unreadable:
        print(f"LEDGER NOT READ: {line}")
    reports_wanted = interactive is not None
    todo, before, room = plan(found, place, reports_wanted, options.jobs, int(options.reserve_gb * GB), options.replace)
    if not options.confirmed:
        print("preview: nothing was written. Add --confirmed to write.")
        return 0
    if unreadable:
        return _refused("a ledger could not be read, so the list of units is not complete")
    if not room:
        return _refused("not enough free space")
    shared: dict[str, Any] = {}
    if todo:
        code = git_state(Path(__file__).resolve().parents[1])
        if options.campaigns is not None and (not code["commit"] or code["dirty"] is not False):
            return _refused("the code of this tool is not a clean commit, so its results could not be told apart later")
        try:
            executable = engine.build(options.engine_folder.resolve())
        except engine.EngineError as error:
            return _refused(str(error))
        shared = {"code": code, "executable": executable, "threads": max(1, PROCESSES // options.jobs), "interactive": interactive, "replace": options.replace,
                  "interactive_commit": git_state(interactive)["commit"] if interactive and (interactive / ".git").exists() else ""}
    lines = [_line(unit, target_of(unit, place), "done_before" if index in before else unit.status, before.get(index), unit.problem)
             for index, unit in enumerate(found) if index in before or unit.problem]
    for line in lines:
        _record(options.record, line)
    began = time.monotonic()
    lines += _work(todo, shared, options) if todo else []
    return _finish(lines, time.monotonic() - began)


def _line(unit: units.Unit, target: Path, status: str, summary: dict[str, Any] | None = None, reason: str = "") -> dict[str, Any]:
    """What the record says of one unit."""
    line: dict[str, Any] = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "unit_key": unit.unit_key, "accession": unit.accession,
                            "name": unit.name, "workspace": str(unit.workspace), "folder": str(target), "status": status}
    if reason:
        line["reason"] = reason
    if summary:
        report = summary["report"]
        line.update(corrected=summary["corrected"]["cells"]["cells"], undecided=summary["undecided_zeros"]["cells"],
                    undecided_with_a_value=summary["undecided_cells_with_a_value"], gap_filled=summary["gap_filled_cells"],
                    old_values_not_reproduced={name: count for name, count in summary["old_values_not_reproduced"].items() if count},
                    inputs_not_in_the_record_of_the_run=sorted(set(summary["sha256_inputs"]) - set(summary["inputs_with_the_check_sum_of_the_run"])),
                    report=report["status"], qa_verdicts_changed=(report.get("qa") or {}).get("verdicts_changed_by_the_correction") or [], seconds=summary["seconds"]["total"])
        if report["status"] == "not_made":
            line["no_report_because"] = report.get("reason")
    return line


def _record(path: Path | None, line: dict[str, Any]) -> None:
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")


def _finish(lines: list[dict[str, Any]], seconds: float) -> int:
    """The end of the output: what a person has to look at, also of the units done before. The exit code."""
    count = {status: sum(line["status"] == status for line in lines) for status in ("done", "done_before")}
    missed = [line for line in lines if line["status"] in ("refused", "failed", units.LEFT_ALONE)]
    print(f"\n{count['done']} repaired, {count['done_before']} done before, {len(missed)} not repaired, {_time(seconds)}")
    _list("QA verdicts changed by the correction", [f"{line['name']}: {', '.join(line['qa_verdicts_changed'])}" for line in lines if line.get("qa_verdicts_changed")])
    _list("old values that the formulas for the new ones do not give",
          [f"{line['name']}: {', '.join(f'{name} {number}' for name, number in line['old_values_not_reproduced'].items())}" for line in lines if line.get("old_values_not_reproduced")])
    _list("inputs without a check sum in the manifest of the run", [f"{line['name']}: {', '.join(line['inputs_not_in_the_record_of_the_run'])}" for line in lines if line.get("inputs_not_in_the_record_of_the_run")])
    _list("tables corrected, but no QA and publication report", [f"{line['name']}: {line['no_report_because']}" for line in lines if line.get("no_report_because")])
    _list("NOT REPAIRED", [f"{line['name']}: {line['reason']}" for line in missed])
    return 1 if missed else 0


def _work(todo: list[tuple[units.Unit, Path]], shared: dict[str, Any], options: argparse.Namespace) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    began = time.monotonic()
    total = sum(expected_seconds(unit, not options.no_reports) for unit, _ in todo)
    past = 0.0

    def one(unit: units.Unit, target: Path) -> dict[str, Any]:
        if free_bytes(target) - needed_bytes(unit, not options.no_reports) < options.reserve_gb * GB:
            raise engine.EngineError("not enough free space")  # it was enough at the start; others write there too
        return repair(unit, target, shared, lambda text: print(f"{unit.name}: {text}", flush=True))

    pool = concurrent.futures.ThreadPoolExecutor(options.jobs)
    waiting = {pool.submit(one, unit, target): (unit, target) for unit, target in todo}
    try:
        for future in concurrent.futures.as_completed(waiting):
            unit, target = waiting[future]
            try:
                line = _line(unit, target, "done", future.result())
            except Exception as error:  # noqa: BLE001 - one unit never stops another
                refused = isinstance(error, engine.EngineError) and error.refused
                line = _line(unit, target, "refused" if refused else "failed", None, str(error) if isinstance(error, engine.EngineError) else f"{type(error).__name__}: {error}")
                text = f"NOT REPAIRED: {line['reason']}"
            else:
                text = (f"{line['corrected']} cells corrected, {line['undecided']} zeros and {line['undecided_with_a_value']} other cells undecided, of {line['gap_filled']} gap-filled; "
                        f"report {line['report'].replace('_', ' ')}; {_time(line['seconds'])}")
            lines.append(line)
            past += expected_seconds(unit, not options.no_reports)
            left = (time.monotonic() - began) * (total - past) / past if past else 0
            print(f"[{len(lines)}/{len(todo)}] {unit.name}: {text}" + (f" (about {_time(left)} left)" if len(lines) < len(todo) else ""), flush=True)
            _record(options.record, line)
    except KeyboardInterrupt:
        for future in waiting:
            future.cancel()
        print("interrupted: the finished units stay, the same command makes the others", file=sys.stderr, flush=True)
        os._exit(1)  # the programs that still run see their input end and stop
    pool.shutdown()
    return lines


if __name__ == "__main__":
    reports.give_way()  # it takes the check sums of all inputs and outputs
    sys.exit(main(sys.argv[1:]))
