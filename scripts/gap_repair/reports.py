"""Makes QA and publication report of one unit again, from its corrected tables, without the server of MS-DIAL Interactive.

msdial_generate_lcms_qa and msdial_generate_publication_report only post to a server; the work is done by plain
functions, and those are called here: quality_assurance.build_lcms_qa_report_from_file,
qa_figure_outputs.current_run_figures, materials_methods.generate_publication_report and
mztab_validation.validate_mztab_file. The server's last step, refresh_retained_artifacts, is left out: it writes into
the unit's own manifest.

These functions read and write in one run folder. So a mirror of the run is made inside the temporary folder of the
repair: copies of the small files with their times, the corrected tables, and links to the peak tables where the QA table is of a Console
that did not write the column "In-silico matched". Every path of the unit in the settings points into the mirror. The
step runs in a process of its own in which Python refuses to write anywhere else, to start a program or to use the network.

    python -I -X utf8 -B scripts/gap_repair/reports.py     (one job as JSON on the standard input)
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from pathlib import Path
from typing import Any

FIGURES = "qa_figures"
WRITTEN = ("MS_DIAL_Materials_and_Methods.txt", "MS_DIAL_QA_Results.txt", "MS_DIAL_publication_report.json",
           "MS_DIAL_publication_reporting_bundle.zip", "Supplementary_Table_MS_DIAL.tsv", "Supplementary_Table_MS_DIAL.xlsx")
AUDIT, BUNDLE = WRITTEN[2], WRITTEN[3]
SMALL_FILES = ("workflow-settings.json", "run-manifest.json", "method.txt", "method.keys.json", "analysis_files.csv",
               "msp_annotator_settings.tsv", "text_annotator_settings.tsv", "automatic_alignment_rt_correction_summary.tsv",
               "automatic_alignment_rt_correction_anchors.tsv")
SMALL_ENDINGS = ("_lipidrt_review.tsv", ".mdpeakid.tsv")
# The longest name among the QA figures, and the name MS-DIAL Interactive writes a figure under before it gets its own.
LONGEST_FIGURE = "." + "01_detected_features_by_injection.svg" + "." + "0" * 32 + ".writing"
IN_SILICO_COLUMN = "In-silico matched"


def run(job: dict[str, Any]) -> dict[str, Any]:
    """Start the step in a process of its own and return what it says; {"status": "failed", ...} when it gives no answer."""
    process = subprocess.Popen([sys.executable, "-I", "-X", "utf8", "-B", str(Path(__file__).resolve())],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    errors: list[bytes] = []
    reader = threading.Thread(target=lambda: errors.append(process.stderr.read()), daemon=True)
    reader.start()
    try:
        # The pipe stays open: its end tells the step that this process is gone.
        try:
            process.stdin.write(json.dumps(job).encode("utf-8") + b"\n")
            process.stdin.flush()
        except OSError:
            pass  # it ended before it read the job; its error stream says why
        answer = process.stdout.read()
        code = process.wait()
        reader.join()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            try:
                stream.close()
            except OSError:
                pass
    try:
        return json.loads(answer.decode("utf-8").splitlines()[-1])
    except (ValueError, IndexError):
        detail = b"".join(errors).decode("utf-8", "replace").strip()[-1500:]
        return {"status": "failed", "reason": f"the report step ended with code {code}: {detail}"}


def paths_used(names: list[str], tables: list[str]) -> list[str]:
    """The long ones among the paths below the temporary folder that the step uses, for a unit with these files.

    Every file is taken as one of the folder "original": the names are the same in "output", which is shorter.
    """
    copied = [name for name in names if name in SMALL_FILES or name.endswith((*SMALL_ENDINGS, ".mdpeak"))]
    return [os.path.join("run", "output", FIGURES, LONGEST_FIGURE), *(os.path.join("run", "original", name) for name in [*copied, *tables, *WRITTEN])]


# ---- inside the process of the step -----------------------------------------------------------------

def give_way() -> None:
    """The lowest priority for processor and disk, for this process."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    me, very_low = kernel32.GetCurrentProcess(), ctypes.c_int(0)
    kernel32.SetPriorityClass(me, 0x40)  # idle; the disk priority as csharp/Program.cs sets it
    ctypes.WinDLL("ntdll").NtSetInformationProcess(wintypes.HANDLE(me), 33, ctypes.byref(very_low), 4)


def _only_write_in(folder: Path) -> None:
    """From here on Python refuses to change anything outside folder, and the content of the links to the unit's own files inside it."""
    allowed = os.path.normcase(str(folder.resolve())) + os.sep
    writing = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
    # Of a link only the new name is a change; the file it leads to is named by the first argument.
    changing = {"os.remove": (0,), "os.rename": (0, 1), "os.rmdir": (0,), "os.mkdir": (0,), "os.link": (1,), "os.symlink": (1,),
                "os.truncate": (0,), "os.chmod": (0,), "os.utime": (0,), "shutil.rmtree": (0,), "shutil.move": (0, 1)}
    refused = ("subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.startfile", "socket.", "winreg.Set", "winreg.Create", "winreg.Delete")

    def check(path: Any, event: str) -> None:
        if isinstance(path, int):
            return
        text = os.path.normcase(os.path.abspath(os.fsdecode(path)))
        if text in ("\\\\.\\nul", os.path.normcase(os.devnull)):
            return
        linked = event == "open" and (text.endswith(".mdpeak") or text.startswith(allowed + os.path.join("run", "original") + os.sep))
        if linked or not (text + os.sep).startswith(allowed):
            raise PermissionError(f"the report step may not write there ({event}): {os.path.basename(text)}")

    def hook(event: str, args: tuple[Any, ...]) -> None:
        if event == "open":
            path, mode, flags = args
            if (isinstance(mode, str) and set(mode) & set("wax+")) or (isinstance(flags, int) and flags & writing):
                check(path, event)
        elif event in changing:
            for position in changing[event]:
                check(args[position], event)
        elif event.startswith(refused):
            raise PermissionError(f"the report step may not do this: {event}")

    sys.addaudithook(hook)


def _moved(value: Any, places: list[tuple[str, str]]) -> Any:
    """The settings with every path below one of the places led to its copy."""
    if isinstance(value, dict):
        return {key: _moved(item, places) for key, item in value.items()}
    if isinstance(value, list):
        return [_moved(item, places) for item in value]
    if isinstance(value, str):
        for old, new in places:
            plain = value.replace("/", "\\") if "\\" in old else value
            if os.path.normcase(plain) == os.path.normcase(old) or os.path.normcase(plain).startswith(os.path.normcase(old) + os.sep):
                return new + plain[len(old):]
    return value


def _copy(source: Path, target: Path) -> None:
    """The content under its old time, but never read-only: such a copy could not be written nor removed again."""
    shutil.copy2(source, target)
    os.chmod(target, stat.S_IREAD | stat.S_IWRITE)


def _link(source: Path, target: Path) -> None:
    """A link, or a copy on another volume. A read-only file is copied too: its links are read-only as well."""
    if os.access(source, os.W_OK):
        try:
            os.link(source, target)
            return
        except OSError:
            pass
    _copy(source, target)


def _rewrite(path: Path, record: dict[str, Any]) -> None:
    """New content under the old time: by the times MS-DIAL Interactive tells which files are of the run."""
    times = path.stat()
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))


def _mirror(job: dict[str, Any], state: dict[str, Any], mirror: Path) -> Path:
    """The run folder of the mirror, with the corrected tables in it."""
    output, tables = Path(job["output"]), [Path(path) for path in job["tables"]]
    folder = mirror / "output"
    folder.mkdir(parents=True)
    for path in output.iterdir():
        if path.is_file() and (path.name in SMALL_FILES or path.name.endswith(SMALL_ENDINGS)):
            _copy(path, folder / path.name)
    for path in tables:
        os.link(path, folder / path.name)
    manifest = output.parent / "provenance" / "run-manifest.json"
    if manifest.is_file():
        (mirror / "provenance").mkdir()
        _copy(manifest, mirror / "provenance" / manifest.name)
    with open(job["qa_table"], encoding="utf-8-sig", errors="replace") as handle:
        columns = handle.readline().rstrip("\r\n").split("\t")
    if IN_SILICO_COLUMN not in columns and state.get("msp_annotators"):
        # The QA then reads the peak table of every injection.
        for path in output.glob("*.mdpeak"):
            _link(path, folder / path.name)
    return folder


def _verdicts(assessment: Any) -> dict[str, dict[str, Any]]:
    checks = assessment.get("checks") if isinstance(assessment, dict) else None
    return {str(item.get("metric")): {"value": item.get("value"), "status": item.get("status")} for item in checks or [] if isinstance(item, dict)}


def _correction_sentences(job: dict[str, Any]) -> str:
    done = job["correction"]
    return (
        f"The alignment tables were corrected after the run ({done['tool']}). The gap filler of the MS-DIAL Console that made them took a flat "
        f"stretch of zeros for a peak, so that some gap-filled cells held 0 although the file has signal in the window. {done['corrected']} cells were "
        "filled again from the chromatograms stored with the alignment, with the former peak rule of the program; "
        f"{done['undecided']} cells that hold 0 could not be decided and were kept. Detected peaks and annotations were not changed. A restored value is what "
        "the former gap filler gives; it can belong to a neighbouring compound's peak."
    )


def work(job: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    output, partial = Path(job["output"]), Path(job["partial"])
    sys.path.insert(0, job["interactive"])
    from msdial_app import __version__ as version
    from msdial_app.mztab_validation import validate_mztab_file

    result: dict[str, Any] = {"status": "made", "interactive_version": version}
    checked = validate_mztab_file(Path(job["mztab"]))
    result["mztab_validation"] = {key: checked.get(key) for key in ("status", "errors", "warnings")}

    settings = output / "workflow-settings.json"
    if not settings.is_file():
        return {**result, "status": "not_made", "reason": "the run has no workflow-settings.json, so QA and publication report cannot be made again"}
    state = json.loads(settings.read_text(encoding="utf-8-sig"))
    from msdial_app import materials_methods, qa_figure_outputs, quality_assurance, run_finalisation

    manifest_path = output.parent / "provenance" / "run-manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        holds = run_finalisation.standing_holds(manifest)
        if holds:
            # The report would try to do what the hold waits for, in the unit's own folder.
            return {**result, "status": "not_made", "reason": "the unit has a standing hold of its finalisation",
                    "holds": [str(item.get("step")) for item in holds]}

    mirror = partial / "run"
    folder = _mirror(job, state, mirror)
    places = [(str(output.parent), str(mirror))]
    for recorded in (state.get("output_root"), state.get("export_folder_path")):
        # The settings name the folder as it was on the day of the run; the unit may have been moved or copied since.
        if recorded and Path(str(recorded)).name.lower() == "output":
            places.append((str(Path(str(recorded)).parent), str(mirror)))
    state = _moved(state, places)
    state["export_folder_path"] = str(folder)
    if manifest_path.is_file():
        state["repository_run_manifest"] = str(mirror / "provenance" / manifest_path.name)
        copied = _moved(json.loads(manifest_path.read_text(encoding="utf-8-sig")), places)
        copied.pop("split_into", None)  # the parts are units of their own
        _rewrite(Path(state["repository_run_manifest"]), copied)
    _rewrite(folder / settings.name, state)

    table = folder / Path(job["qa_table"]).name
    reader = qa_figure_outputs.QaMatrixReader()
    report = quality_assurance.build_lcms_qa_report_from_file(str(table), [], spot_observer=reader.add_qa_spot)
    _, figures = qa_figure_outputs.current_run_figures(str(table), str(folder), reader=reader)
    made = materials_methods.generate_publication_report(
        state, report, str(folder), app_version=str(state.get("msdial_interactive_version") or "not recorded"),
        console_version=str(state.get("msdial_console_version") or "not recorded"),
        supplementary_files=[(path, f"{FIGURES}/{path.name}") for path in figures])
    result["warnings"] = made.get("warnings") or []

    said = _correction_sentences(job)
    for name in WRITTEN[:2]:
        with open(folder / name, "a", encoding="utf-8") as handle:
            handle.write("\n" + said + "\n")
    audit = json.loads((folder / AUDIT).read_text(encoding="utf-8"))
    audit["correction_after_the_run"] = {**job["correction"], "statement": said, "report_made_with_msdial_interactive": version}
    (folder / AUDIT).write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    changed = {name: (folder / name).read_bytes() for name in WRITTEN[:3]}
    with zipfile.ZipFile(folder / BUNDLE) as old, zipfile.ZipFile(folder / (BUNDLE + ".new"), "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.infolist():
            new.writestr(item.filename, changed.get(item.filename) or old.read(item))
    os.replace(folder / (BUNDLE + ".new"), folder / BUNDLE)

    before, after = {}, _verdicts(audit.get("qa_assessment"))
    recorded = output / AUDIT
    if recorded.is_file():
        old_audit = json.loads(recorded.read_text(encoding="utf-8"))
        before = _verdicts(old_audit.get("qa_assessment"))
    other = sorted(key for key in after if key in before and before[key]["status"] != after[key]["status"])
    if other:
        # The run's report may be of another version of MS-DIAL Interactive: the same version decides what the correction did.
        old_report = quality_assurance.build_lcms_qa_report_from_file(str(_original_table(job, folder)), [])
        again = _verdicts(materials_methods.assess_qa(materials_methods.qa_report_for_run(old_report, folder)))
        result["qa_verdicts_of_the_original_table_with_this_version"] = {key: again.get(key) for key in other}
        other = [key for key in other if (again.get(key) or {}).get("status") != after[key]["status"]]
    result["qa"] = {"before": before, "after": after, "verdicts_changed_by_the_correction": other}

    for name in WRITTEN:
        os.replace(folder / name, partial / name)
    if (folder / FIGURES).is_dir():
        os.replace(folder / FIGURES, partial / FIGURES)
    shutil.rmtree(mirror)
    result["seconds"] = round(time.monotonic() - started, 1)
    return result


def _original_table(job: dict[str, Any], folder: Path) -> Path:
    """The QA table of the run in a mirror folder of its own, so that the peak tables beside it are found."""
    beside = folder.parent / "original"
    beside.mkdir()
    for path in folder.iterdir():
        if path.is_file() and (path.suffix == ".mdpeak" or path.name in SMALL_FILES or path.name.endswith(SMALL_ENDINGS)):
            os.link(path, beside / path.name)
    target = beside / Path(job["original_qa_table"]).name
    _link(Path(job["original_qa_table"]), target)
    return target


def _main() -> int:
    job = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
    # The next read ends only when the script that started this is gone.
    threading.Thread(target=lambda: (sys.stdin.buffer.read(), os._exit(4)), daemon=True).start()
    give_way()
    partial = Path(job["partial"])
    _only_write_in(partial)
    try:
        answer = work(job)
    except Exception as error:  # noqa: BLE001 - every failure is the answer, and the corrected tables stay
        traceback.print_exc()
        answer = {"status": "failed", "reason": f"{type(error).__name__}: {error}"}
        for path in (partial / "run", partial / FIGURES):
            shutil.rmtree(path, ignore_errors=True)
        for name in WRITTEN:
            (partial / name).unlink(missing_ok=True)
    sys.stdout.write(json.dumps(answer, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    _main()
