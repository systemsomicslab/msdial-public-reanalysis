"""Repair alignment cells that MS-DIAL 5 left at 0 although the file has signal (docs/repair-gap-filled-zeros.md).

From October 2025 on (MsdialWorkbench PR #657) the LC-MS gap filler took a flat stretch of zeros for a peak. This script
finds those cells in finished units and writes corrected copies of the tables, without the raw data and without a run of
MS-DIAL: the chromatogram of every cell is stored in the unit. It never changes a file of the unit. Without --confirmed
it writes nothing and prints what it would do.

    python -I -X utf8 scripts/repair-gap-filled-zeros.py <output folder of a unit> --interactive <checkout> [--confirmed]
    python -I -X utf8 scripts/repair-gap-filled-zeros.py --campaigns <folder of the ledgers> --interactive <checkout>
        [--exclude FILE] [--only UNIT]... [--record FILE] [--confirmed]

--campaigns reads every <folder>/*/ledger.sqlite (read only) and takes each unit that has output, also one held at its
end; a unit still running, one with invalid output and one named in --exclude is listed and left alone.

What it writes, by default into the new folder "corrected" beside the tables of the unit:

- *_Height.txt, *.mdalign, *.qa.tsv, *.mzTab  the four tables; only cells that were a wrong 0 differ (in the mzTab also
  the class means and variations of their rows, and the lines that name this tool)
- gap_filled_zeros_corrected.tsv   every changed cell: row, file, height and time before and after, whether the new
  top is already the detected peak of another row, and how far it lies from the row's own detected peaks
- gap_filled_zeros_undecided.tsv   cells that keep their value because the stored data do not decide them, with the reason
- gap_filled_zeros_summary.json    counts by size, check sums of inputs and outputs, version and commit of this tool
- the QA figures and the publication report, made again from the corrected QA table with the functions of MS-DIAL
  Interactive (--interactive, a checkout or an unpacked release). --no-reports leaves them out.

The folder is written under the name corrected.partial and renamed when it is complete. A run that was interrupted is
repeated by the same command; a unit that is already done is passed over. A unit that fails leaves no folder "corrected"
and does not stop the others.

Exit codes: 0 all done (or a preview), 1 at least one unit was not repaired, 2 the command was refused.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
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
GB = 1000**3
# Seconds a unit takes, and seconds per GB of its files, with two threads on a busy computer: see the document.
SECONDS = {"start": 4.0, "chromatograms": 9.0, "tables": 27.0, "qa_table": 190.0}
LISTS_PER_TABLE_BYTE = 0.05


def target_of(unit: units.Unit, place: Path | None) -> Path:
    if place is None:
        return unit.output / FOLDER
    if unit.unit_key:
        return place / unit.repository / unit.accession / unit.unit_key / FOLDER
    return place / FOLDER


def finished(target: Path) -> dict[str, Any] | None:
    """The summary of a repair that is complete; None for a folder this tool did not finish."""
    try:
        record = json.loads((target / SUMMARY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) and record.get("schema") == SCHEMA else None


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
    partial = target.with_name(target.name + ".partial")
    with Lock(target.with_name(target.name + ".lock")):
        if target.exists():
            raise engine.EngineError(f"{target} exists")
        if partial.exists():
            say("an interrupted repair is removed and made again")
            shutil.rmtree(partial)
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
            shutil.rmtree(partial, ignore_errors=True)
            raise
    return summary


def _rename(partial: Path, target: Path) -> None:
    for attempt in range(5):
        if target.exists():
            raise engine.EngineError(f"{target} exists")
        try:
            partial.rename(target)
            return
        except PermissionError:  # a virus scanner or an indexer still reads a new file
            if attempt == 4:
                raise
            time.sleep(1 + attempt)


def _repair_into(unit: units.Unit, partial: Path, options: dict[str, Any]) -> dict[str, Any]:
    before = unit.fingerprint()
    code = options["code"]
    version = f"{VERSION}+{code['commit'][:12] or 'unknown'}{'.dirty' if code['dirty'] else ''}"
    found = engine.run(options["executable"], unit.output, partial, options["threads"], f"{TOOL} {version}")
    tables = {kind: partial / unit.files[kind].name for kind in units.TABLES}
    missing = [path.name for path in [*tables.values(), *(partial / name for name in LISTS)] if not path.is_file()]
    if missing:
        raise engine.EngineError("the program wrote no " + ", ".join(missing))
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
    hashed = found.pop("sha256")
    inputs = {path.relative_to(unit.output).as_posix(): hashed.get(path.name) or sha256(path) for path in unit.files.values()}
    outputs = {path.relative_to(partial).as_posix(): sha256(path) for path in sorted(partial.rglob("*")) if path.is_file()}
    if unit.fingerprint() != before:
        raise engine.EngineError("a file of the unit changed while it was read")
    return {
        "schema": SCHEMA, "tool": TOOL, "version": VERSION, "commit": code["commit"], "uncommitted_changes": code["dirty"],
        "program_sources_sha256": engine.source_sha256(), "made_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "unit": {"unit_key": unit.unit_key, "accession": unit.accession, "repository": unit.repository, "campaign": unit.campaign},
        "note": "A restored value is what the former gap filler of MS-DIAL gives. It can be the peak of a neighbouring compound.",
        **found, "report": report, "sha256_inputs": inputs, "sha256_outputs": outputs,
    }


# ---- the command --------------------------------------------------------------------------------------

def _size(count: float) -> str:
    return f"{count / GB:.2f} GB" if count >= 0.1 * GB else f"{count / 1e6:.1f} MB"


def _time(seconds: float) -> str:
    return f"{seconds / 3600:.1f} h" if seconds >= 5400 else f"{seconds / 60:.0f} min" if seconds >= 90 else f"{seconds:.0f} s"


def plan(found: list[units.Unit], place: Path | None, with_reports: bool, jobs: int, reserve: int) -> tuple[list[tuple[units.Unit, Path]], bool]:
    """Print what would be done; the units to repair, and whether every volume has room for them."""
    todo: list[tuple[units.Unit, Path]] = []
    already = 0
    for unit in found:
        target = target_of(unit, place)
        if unit.problem:
            line = f"left alone: {unit.problem}"
        elif finished(target):
            already += 1
            continue
        elif target.exists():
            unit.problem = f"a folder {target.name} exists that this tool did not finish"
            line = f"left alone: {unit.problem}"
        else:
            todo.append((unit, target))
            line = (f"repair, chromatograms {_size(unit.sizes['chromatograms'])}, tables {_size(unit.table_bytes())}, "
                    f"about {_time(expected_seconds(unit, with_reports))}")
        print(f"{unit.name}: {line}" + (f" ({unit.note})" if unit.note else ""))
    seconds = [expected_seconds(unit, with_reports) for unit, _ in todo]
    expected = max(sum(seconds) / jobs, max(seconds, default=0))
    print(f"\n{len(todo)} to repair, {already} done before, {len(found) - len(todo) - already} left alone; {jobs} at a time, about {_time(expected)}")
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
    return todo, room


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
    parser.add_argument("--jobs", type=int, default=2, choices=range(1, PROCESSES + 1), help=f"units at a time; they share {PROCESSES} threads (default 2)")
    parser.add_argument("--reserve-gb", type=float, default=500, help="space that has to stay free on the volume (default 500, as the campaigns)")
    parser.add_argument("--record", type=Path, metavar="FILE", help="with --confirmed: append one line of JSON for every unit")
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
    todo, room = plan(found, place, interactive is not None, options.jobs, int(options.reserve_gb * GB))
    if not options.confirmed:
        print("preview: nothing was written. Add --confirmed to write.")
        return 0
    if unreadable:
        return _refused("a ledger could not be read, so the list of units is not complete")
    if not room:
        return _refused("not enough free space")
    if not todo:
        return 0 if all(not unit.problem for unit in found) or options.campaigns else 1
    code = git_state(Path(__file__).resolve().parents[1])
    if options.campaigns is not None and (not code["commit"] or code["dirty"] is not False):
        return _refused("the code of this tool is not a clean commit, so its results could not be told apart later")
    try:
        executable = engine.build(options.engine_folder.resolve())
    except engine.EngineError as error:
        return _refused(str(error))
    shared = {"code": code, "executable": executable, "threads": max(1, PROCESSES // options.jobs), "interactive": interactive,
              "interactive_commit": git_state(interactive)["commit"] if interactive and (interactive / ".git").exists() else ""}
    return _work(todo, shared, options)


def _work(todo: list[tuple[units.Unit, Path]], shared: dict[str, Any], options: argparse.Namespace) -> int:
    talk = threading.Lock()
    failed = done = 0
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
            line: dict[str, Any] = {"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "unit_key": unit.unit_key, "accession": unit.accession, "folder": str(target)}
            try:
                summary = future.result()
            except Exception as error:  # noqa: BLE001 - one unit never stops another
                failed += 1
                refused = isinstance(error, engine.EngineError) and error.refused
                line.update(status="refused" if refused else "failed", reason=str(error) if isinstance(error, engine.EngineError) else f"{type(error).__name__}: {error}")
                text = f"NOT REPAIRED: {line['reason']}"
            else:
                changed = (summary["report"].get("qa") or {}).get("verdicts_changed_by_the_correction") or []
                line.update(status="done", corrected=summary["corrected"]["cells"]["cells"], undecided=summary["undecided_zeros"]["cells"],
                            gap_filled=summary["gap_filled_cells"], report=summary["report"]["status"], qa_verdicts_changed=changed, seconds=summary["seconds"]["total"])
                text = (f"{line['corrected']} cells corrected, {line['undecided']} zeros undecided, of {line['gap_filled']} gap-filled; report {line['report'].replace('_', ' ')}"
                        + (f"; QA verdicts changed: {', '.join(changed)}" if changed else "") + f"; {_time(line['seconds'])}")
            done += 1
            past += expected_seconds(unit, not options.no_reports)
            left = (time.monotonic() - began) * (total - past) / past if past else 0
            with talk:
                print(f"[{done}/{len(todo)}] {unit.name}: {text}" + (f" (about {_time(left)} left)" if done < len(todo) else ""), flush=True)
                if options.record:
                    options.record.parent.mkdir(parents=True, exist_ok=True)
                    with options.record.open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(line, ensure_ascii=False) + "\n")
    except KeyboardInterrupt:
        for future in waiting:
            future.cancel()
        print("interrupted: the finished units stay, the same command makes the others", file=sys.stderr, flush=True)
        os._exit(1)  # the programs that still run see their input end and stop
    pool.shutdown()
    print(f"\n{done - failed} repaired, {failed} not repaired, {_time(time.monotonic() - began)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
