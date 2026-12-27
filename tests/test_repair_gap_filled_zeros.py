"""scripts/repair-gap-filled-zeros.py: what it corrects, what it leaves, and that it changes nothing of a unit.

The units are invented (tests/gap_fill_fixture.py). The tests of the rule build and run the program of
scripts/gap_repair/csharp, which needs Windows and the .NET SDK; elsewhere they are skipped and the rest still runs.
"""

from __future__ import annotations

import contextlib
import csv
import importlib.util
import io
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
SCRIPT = ROOT / "scripts" / "repair-gap-filled-zeros.py"
sys.path.insert(0, str(TESTS))
import gap_fill_fixture as fixture  # noqa: E402
from gap_fill_fixture import Row, detected, gap, peak  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("repair_gap_filled_zeros_under_test", SCRIPT)
assert _SPEC and _SPEC.loader
rgf = importlib.util.module_from_spec(_SPEC)
sys.modules["repair_gap_filled_zeros_under_test"] = rgf
_SPEC.loader.exec_module(rgf)

BUILDS = os.name == "nt" and shutil.which("dotnet") is not None
ENGINE_FOLDER = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
# The height of the invented peak after smoothing.
TOP = 569


def tearDownModule() -> None:
    ENGINE_FOLDER.cleanup()


def example(others: list[Row] | None = None) -> list[Row]:
    """Row 0: file 3 has a peak beside the centre and a wrong 0, file 4 has no signal and a true 0."""
    return [Row([detected(), detected(), gap(peak(1.07)), gap()]), *(others or [])]


def snapshot(folder: Path) -> dict[str, tuple[bytes, int]]:
    return {path.relative_to(folder).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns) for path in sorted(folder.rglob("*")) if path.is_file()}


class _Case(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.output = self.root / "unit" / "output"
        self.corrected = self.output / "corrected"

    def script(self, *arguments: object, reports: bool = False) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        extra = [] if reports else ["--no-reports"]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rgf.main([*map(str, arguments), *extra, "--reserve-gb", "0", "--engine-folder", ENGINE_FOLDER.name])
        return code, out.getvalue(), err.getvalue()

    def table(self, name: str, folder: Path | None = None) -> list[dict[str, str]]:
        with ((folder or self.corrected) / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle, delimiter="\t"))

    def summary(self) -> dict:
        return json.loads((self.corrected / rgf.SUMMARY).read_text(encoding="utf-8"))


@unittest.skipUnless(BUILDS, "needs Windows and the .NET SDK")
class RuleTests(_Case):
    def repair(self, rows: list[Row], shifts: list[float] | None = None) -> fixture.Made:
        made = fixture.write_unit(self.output, rows, shifts)
        before = snapshot(self.output)
        code, out, err = self.script(self.output, "--confirmed")
        self.assertEqual(code, 0, out + err)
        after = {name: value for name, value in snapshot(self.output).items() if not name.startswith("corrected/")}
        self.assertEqual(before, after, "a file of the unit changed")
        return made

    def test_a_wrong_zero_is_repaired_and_a_true_zero_is_kept(self) -> None:
        made = self.repair(example())
        self.assertEqual(made.heights(self.corrected), [["5000", "5000", str(TOP), "0"]])
        self.assertEqual((self.corrected / "AlignResult-1.mdalign").read_bytes(), (self.corrected / "AlignResult-1_Height.txt").read_bytes())
        changed = self.table(rgf.LISTS[0])
        self.assertEqual([(line["Alignment ID"], line["File"], line["Height before"], line["Height after"], line["RT after (min)"]) for line in changed],
                         [("0", made.names[2], "0", str(TOP), "1.07")])
        self.assertEqual(changed[0]["Distance to the RT range of the row's detected peaks (min)"], "0.07")
        self.assertEqual(changed[0]["Top is already a detected peak of row"], "")
        self.assertEqual(self.table(rgf.LISTS[1]), [])

    def test_only_the_corrected_lines_of_the_qa_table_differ(self) -> None:
        self.repair(example([Row([detected(), detected(), detected(), gap()])]))
        old, new = (self.table("AlignResult-1.qa.tsv", folder) for folder in (self.output, self.corrected))
        self.assertEqual([index for index, (a, b) in enumerate(zip(old, new, strict=True)) if a != b], [2])
        self.assertEqual((new[2]["Height"], new[2]["RT"]), (str(TOP), "1.07"))
        self.assertAlmostEqual(float(new[2]["SN"]), TOP / fixture.NOISE, delta=0.1)

    def test_the_mztab_follows_with_class_values_and_names_the_tool(self) -> None:
        self.repair(example())
        lines = [line.split("\t") for line in (self.corrected / "AlignResult-1.mzTab").read_text(encoding="utf-8").splitlines()]
        rows = {line[0]: line for line in lines if line[0] in ("SML", "SMF")}
        self.assertEqual(rows["SML"][2:6], ["5000", "5000", str(TOP), "0"])
        self.assertEqual(rows["SMF"][2:6], ["5000", "5000", str(TOP), "0"])
        exact = fixture.smooth(peak(1.07), 107, 1, 399)
        self.assertEqual(rows["SML"][6], "5000")
        self.assertAlmostEqual(float(rows["SML"][7]), statistics.fmean([exact, 0]), delta=0.1)
        self.assertAlmostEqual(float(rows["SML"][9]), statistics.stdev([exact, 0]), delta=0.1)
        software = {line[1]: line[2] for line in lines if line[1].startswith("software[2]")}
        self.assertIn(rgf.TOOL, software["software[2]"])
        self.assertIn(rgf.VERSION, software["software[2]"])
        self.assertIn("1 gap-filled cells", software["software[2]-setting[1]"])
        added = [line for line in lines if line[1].startswith("software[2]")]
        self.assertEqual(len(lines) - len(added), len((self.output / "AlignResult-1.mzTab").read_text(encoding="utf-8").splitlines()))

    def test_files_below_a_very_long_path_are_read(self) -> None:
        made = fixture.write_unit(self.output, example())
        self.assertEqual(self.script(self.output, "--confirmed")[0], 0)
        expected = {name: value for name, (value, _) in snapshot(self.corrected).items() if name != rgf.SUMMARY}
        shutil.rmtree(self.corrected)
        long = "\\\\?\\" + str(self.output / "msdial-intermediates")
        deep = os.path.join(long, *["a folder of the archive with a long name"] * 5)
        os.makedirs(deep)
        self.addCleanup(shutil.rmtree, long, ignore_errors=True)
        for name in os.listdir(os.path.join(long, "data")):
            os.replace(os.path.join(long, "data", name), os.path.join(deep, name))
            self.assertGreater(len(os.path.join(deep, name)) - 4, rgf.PATH_LIMIT)
        code, out, err = self.script(self.output, "--confirmed")
        self.assertEqual(code, 0, out + err)
        self.assertEqual({name: value for name, (value, _) in snapshot(self.corrected).items() if name != rgf.SUMMARY}, expected)
        self.assertTrue(all("?" not in name for name in self.summary()["sha256_inputs"]))
        self.assertIn("1 done before", self.script(self.output, "--confirmed")[1])
        self.assertEqual(len(made.names), 4)

    def test_a_detected_cell_is_never_touched(self) -> None:
        # A detected cell of height 0 with the same chromatogram that makes a gap-filled cell a wrong 0.
        odd = gap(peak(1.07))
        odd.detected, odd.time = True, 1.0
        made = self.repair([Row([detected(), detected(), odd, gap(peak(1.07))])])
        self.assertEqual(made.heights(self.corrected), [["5000", "5000", "0", str(TOP)]])

    def test_an_undecided_cell_keeps_its_value_and_is_listed(self) -> None:
        # Row 1: the signal lies at the centre, so the faulty rule would have found it: the stored 0 has another cause.
        # Row 2: a narrow row beside row 0, whose stored range ends within the peak.
        narrow = Row([detected(), detected(), gap(peak(1.09)), gap()], width=0.06)
        made = self.repair(example([Row([detected(), detected(), gap(peak(1.0, 3)), gap()]), narrow]))
        self.assertEqual([row[2] for row in made.heights(self.corrected)], [str(TOP), "0", "0"])
        listed = self.table(rgf.LISTS[1])
        self.assertEqual([(line["Alignment ID"], line["Height (kept)"], line["Reason"]) for line in listed],
                         [("1", "0", "the stored height is not reproduced"), ("2", "0", "a part of the window is not stored")])
        self.assertGreater(int(listed[0]["Estimated height"]), int(listed[1]["Estimated height"]), "the largest first")
        self.assertEqual(self.summary()["undecided_zeros"]["cells"], 2)
        self.assertIn("keep the stored value: 2 stored as 0, 0 with a value", (self.corrected / "AlignResult-1.mzTab").read_text(encoding="utf-8"))

    def test_the_correction_of_retention_times_is_undone_and_done_again(self) -> None:
        shifts = [0.0, 0.0, 0.2, 0.0]
        rows = [Row([detected(), detected(), gap(peak(1.27)), gap(peak(1.05))])]
        made = self.repair(rows, shifts)
        self.assertEqual(made.heights(self.corrected), [["5000", "5000", str(TOP), str(TOP)]])
        self.assertEqual([line["RT after (min)"] for line in self.table(rgf.LISTS[0])], ["1.07", "1.05"])

    def test_a_correction_without_its_record_is_refused(self) -> None:
        fixture.write_unit(self.output, example(), [0.0, 0.0, 0.2, 0.0])
        (self.output / "automatic_alignment_rt_correction_summary.tsv").unlink()
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual(code, 1)
        self.assertIn("corrected retention times", out)
        self.assertFalse(self.corrected.exists())

    def test_a_top_that_is_the_detected_peak_of_another_row_is_named(self) -> None:
        other = Row([detected(1.3), detected(1.3), detected(1.07, 569), gap(time=1.29)], mass=200.004)
        far = Row([detected(1.3), detected(1.3), detected(1.07, 569), gap(time=1.29)], mass=200.4)
        self.repair(example([far, other]))
        self.assertEqual([line["Top is already a detected peak of row"] for line in self.table(rgf.LISTS[0])], ["2"])
        self.assertEqual(self.summary()["corrected"]["cells"]["top_is_a_detected_peak_of_another_row"], 1)

    def test_a_table_that_does_not_agree_with_the_binary_is_refused(self) -> None:
        for ending in ("_Height.txt", ".mdalign", ".qa.tsv", ".mzTab"):
            with self.subTest(ending):
                shutil.rmtree(self.output, ignore_errors=True)
                made = fixture.write_unit(self.output, example())
                path = made.table(ending)
                path.write_text(path.read_text(encoding="utf-8").replace("5000", "5001", 1), encoding="utf-8", newline="")
                code, out, _ = self.script(self.output, "--confirmed")
                self.assertEqual(code, 1)
                self.assertIn("NOT REPAIRED: refused:", out)
                self.assertEqual([path.name for path in self.output.iterdir() if path.name.startswith("corrected")], [])

    def test_a_binary_that_is_cut_off_is_refused(self) -> None:
        fixture.write_unit(self.output, example())
        path = next(self.output.rglob("*.EIC.aef"))
        path.write_bytes(path.read_bytes()[:-8])
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual(code, 1)
        self.assertIn("cut off", out)

    def test_a_file_that_is_not_the_one_the_run_recorded_is_refused(self) -> None:
        # A setting changed after the run, an mzTab without its evidence, a class mean changed by hand: the tables still agree in every height.
        fixture.write_unit(self.output, example())
        kept = [path for path in self.output.rglob("*") if path.is_file()]
        manifest = self.output.parent / "provenance" / "run-manifest.json"
        manifest.parent.mkdir()
        # The manifest names the folder of the day of the run, not where this copy lies.
        manifest.write_text(json.dumps({"output_directory": "X:\\Analysis\\unit\\output", "retained_artifact_inventory": [
            {"path": "X:\\Analysis\\unit\\output\\" + str(path.relative_to(self.output)), "size_bytes": path.stat().st_size, "sha256": rgf.sha256(path)}
            for path in kept]}), encoding="utf-8")
        for name, old, new in (("method.txt", "Smoothing level: 3", "Smoothing level: 5"), ("AlignResult-1.mzTab", "[MS, MS:1003082, MS-DIAL, 5.0]", "[, , other, ]"), ("", "", "")):
            with self.subTest(name):
                content = (self.output / name).read_bytes() if name else b""
                if name:
                    self.assertIn(old.encode(), content)
                    (self.output / name).write_bytes(content.replace(old.encode(), new.encode()))
                code, out, _ = self.script(self.output, "--confirmed")
                self.assertEqual(code, 1 if name else 0, out)
                self.assertEqual(self.corrected.exists(), not name)
                if name:
                    self.assertIn(f"not the file the run recorded in its manifest (check sum): {name}", out)
                    (self.output / name).write_bytes(content)
        self.assertEqual(len(self.summary()["inputs_with_the_check_sum_of_the_run"]), 8)

    def test_a_unit_whose_cells_cannot_be_decided_is_refused(self) -> None:
        # The signal lies at the centre, so the faulty rule would have found it: the stored 0 has another cause.
        odd = Row([detected(), detected(), gap(peak(1.0, 3)), gap(peak(1.0, 3))])
        few = rgf.UNDECIDED_CELLS // 2
        fixture.write_unit(self.output, [odd] * few)
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual(code, 0, out)
        self.assertIn(f"{few * 2} zeros and 0 other cells undecided", out)
        shutil.rmtree(self.output)
        fixture.write_unit(self.output, [odd] * (few + 1))
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual(code, 1)
        self.assertIn(f"{few * 2 + 2} of {few * 2 + 2} gap-filled cells cannot be decided", out)
        self.assertFalse(self.corrected.exists())

    def test_other_settings_are_refused(self) -> None:
        for old, new in (("Machine category: LCMS", "Machine category: GCMS"), ("in gap filling: True", "in gap filling: False")):
            with self.subTest(new):
                shutil.rmtree(self.output, ignore_errors=True)
                fixture.write_unit(self.output, example())
                method = self.output / "method.txt"
                method.write_text(method.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
                code, out, _ = self.script(self.output, "--confirmed")
                self.assertEqual(code, 1)
                self.assertIn("is not supported", out)

    def test_the_summary_counts_and_carries_the_check_sums(self) -> None:
        self.repair(example())
        record = self.summary()
        self.assertEqual((record["rows"], record["files"], record["gap_filled_cells"], record["gap_filled_cells_stored_as_0"]), (1, 4, 2, 2))
        self.assertEqual(record["corrected"]["cells"]["cells"], 1)
        self.assertEqual(record["corrected"]["at_or_above_minimum_peak_height"]["cells"], 1)
        self.assertEqual(record["old_values_not_reproduced"], {"qa_rt": 0, "qa_sn": 0, "mztab_class_values": 0})
        self.assertEqual((record["tool"], record["version"]), (rgf.TOOL, rgf.VERSION))
        self.assertIn("commit", record)
        for base, listed in ((self.output, record["sha256_inputs"]), (self.corrected, record["sha256_outputs"])):
            for name, expected in listed.items():
                self.assertEqual(rgf.sha256(base / name), expected, name)
        self.assertEqual(len(record["sha256_inputs"]), 8)
        self.assertNotIn(str(self.root), json.dumps(record))

    def test_a_program_whose_script_is_gone_ends(self) -> None:
        fixture.write_unit(self.output, example())
        executable = rgf.engine.build(Path(ENGINE_FOLDER.name))
        place = self.root / "place"
        place.mkdir()
        # Its input is at its end from the start, as when the script was stopped at once.
        ended = subprocess.run([executable, self.output, place, "1", "tool 1", "end-with-input"], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertIn(ended.returncode, (0, 4))


class _StandInCase(_Case):
    """With a stand-in for the program, for what does not depend on the rule."""

    def setUp(self) -> None:
        super().setUp()
        self.runs: list[Path] = []
        for name, value in (("build", lambda cache: Path("engine")), ("run", self.stand_in)):
            patch = mock.patch.object(rgf.engine, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(rgf, "git_state", lambda root: {"commit": "c" * 40, "dirty": False})
        patch.start()
        self.addCleanup(patch.stop)

    def stand_in(self, executable: Path, output: Path, destination: Path, threads: int, tool: str) -> dict:
        self.runs.append(output)
        for ending in rgf.units.TABLES.values():
            source = next(output.glob("*" + ending))
            shutil.copyfile(source, destination / source.name)
        for name in rgf.LISTS:
            (destination / name).write_text("header\n", encoding="utf-8")
        return {"corrected": {"cells": {"cells": 1}}, "undecided_zeros": {"cells": 0}, "undecided_cells_with_a_value": 0, "gap_filled_cells": 2,
                "old_values_not_reproduced": {"qa_rt": 0, "qa_sn": 0, "mztab_class_values": 0}, "sha256": {}, "seconds": {}}


class CommandTests(_StandInCase):
    def test_a_preview_writes_nothing(self) -> None:
        fixture.write_unit(self.output, example())
        before = snapshot(self.root)
        code, out, _ = self.script(self.output)
        self.assertEqual(code, 0)
        self.assertIn("1 to repair", out)
        self.assertIn("preview: nothing was written", out)
        self.assertEqual((snapshot(self.root), self.runs), (before, []))
        self.assertEqual(sorted(path.name for path in self.root.rglob("corrected*")), [])

    def test_an_interrupted_repair_is_made_again(self) -> None:
        fixture.write_unit(self.output, example())
        unit = rgf.units.one(self.output)
        options = {"code": rgf.git_state(ROOT), "executable": Path("engine"), "threads": 1, "interactive": None}

        def stopped(executable: Path, output: Path, destination: Path, threads: int, tool: str) -> dict:
            (destination / "AlignResult-1.mzTab").write_text("half", encoding="utf-8")
            raise KeyboardInterrupt

        with mock.patch.object(rgf.engine, "run", stopped), self.assertRaises(KeyboardInterrupt):
            rgf.repair(unit, self.corrected, options)
        self.assertFalse(self.corrected.exists())
        self.assertTrue((self.output / "corrected.partial" / "AlignResult-1.mzTab").is_file(), "an interruption leaves the temporary folder")
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual(code, 0, out)
        self.assertIn("an interrupted repair is removed", out)
        self.assertEqual((self.corrected / "AlignResult-1.mzTab").read_bytes(), (self.output / "AlignResult-1.mzTab").read_bytes())
        self.assertEqual([path.name for path in self.output.glob("corrected*")], ["corrected"])

    def test_a_repaired_unit_is_passed_over_and_never_written_again(self) -> None:
        fixture.write_unit(self.output, example())
        self.assertEqual(self.script(self.output, "--confirmed")[0], 0)
        before = snapshot(self.output)
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual((code, len(self.runs)), (0, 1))
        self.assertIn("1 done before", out)
        self.assertEqual(snapshot(self.output), before)

    def test_one_place_for_two_single_units_keeps_them_apart(self) -> None:
        other = self.root / "other" / "output"
        for output in (self.output, other):
            fixture.write_unit(output, example())
            code, out, _ = self.script(output, "--place", self.root / "place", "--confirmed")
            self.assertEqual(code, 0, out)
            self.assertIn("1 repaired, 0 done before", out)
        self.assertEqual(self.runs, [self.output, other])
        self.assertEqual(len(list((self.root / "place").rglob(rgf.SUMMARY))), 2)

    def test_a_folder_that_does_not_fit_is_not_called_done(self) -> None:
        made = fixture.write_unit(self.output, example())
        table = made.table("_Height.txt")
        stamp = table.stat().st_mtime_ns

        def changed_unit() -> None:
            table.write_bytes(table.read_bytes().replace(b"5000", b"5001", 1))
            os.utime(table, ns=(stamp + 10**9, stamp + 10**9))

        def summary(**changes: object) -> None:
            path = self.corrected / rgf.SUMMARY
            path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **changes}), encoding="utf-8")

        cases = {
            "it was made by version 0.9.0 of this tool": lambda: summary(version="0.9.0"),
            "it was made by another state of version": lambda: summary(program_sources_sha256="0" * 64),
            "it is not complete: AlignResult-1.mzTab": lambda: (self.corrected / "AlignResult-1.mzTab").unlink(),
            "it is not complete: AlignResult-1.qa.tsv": lambda: (self.corrected / "AlignResult-1.qa.tsv").write_text("half", encoding="utf-8"),
            "it was made from other files than the unit has now: AlignResult-1_Height.txt": changed_unit,
        }
        self.assertEqual(self.script(self.output, "--confirmed")[0], 0)
        for reason, damage in cases.items():
            with self.subTest(reason):
                damage()
                before = snapshot(self.output)
                code, out, _ = self.script(self.output, "--confirmed")
                self.assertEqual(code, 1, out)
                self.assertIn("0 to repair, 0 done before, 1 finished but left alone", out)
                self.assertIn(reason, out)
                self.assertEqual(snapshot(self.output), before, "without --replace it stays")
                self.runs.clear()
                code, out, _ = self.script(self.output, "--confirmed", "--replace")
                self.assertEqual((code, len(self.runs)), (0, 1), out)
                self.assertIn("(again: " + reason, out)
                self.assertIn("1 done before", self.script(self.output)[1])
        self.assertEqual([path.name for path in self.output.glob("corrected*")], ["corrected"])

    def test_a_unit_that_only_got_new_times_is_still_done(self) -> None:
        made = fixture.write_unit(self.output, example())
        self.assertEqual(self.script(self.output, "--confirmed")[0], 0)
        os.utime(made.table(".mzTab"), ns=(1, 1))
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual((code, len(self.runs)), (0, 1), out)

    def test_nothing_that_a_person_put_into_the_folder_is_removed(self) -> None:
        fixture.write_unit(self.output, example())
        self.assertEqual(self.script(self.output, "--confirmed")[0], 0)
        (self.corrected / "AlignResult-1.mzTab").unlink()
        (self.corrected / "mine.txt").write_text("mine", encoding="utf-8")
        code, out, _ = self.script(self.output, "--confirmed", "--replace")
        self.assertEqual((code, len(self.runs)), (1, 1))
        self.assertIn("it holds files this tool did not write, for example mine.txt", out)
        self.assertTrue((self.corrected / "mine.txt").is_file())

    def test_a_half_made_folder_with_read_only_files_is_removed(self) -> None:
        fixture.write_unit(self.output, example())
        left = self.output / "corrected.partial" / "run" / "provenance" / "run-manifest.json"
        left.parent.mkdir(parents=True)
        left.write_text("{}", encoding="utf-8")
        left.chmod(0o444)
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual(code, 0, out)
        self.assertEqual([path.name for path in self.output.glob("corrected*")], ["corrected"])

    def test_what_a_person_has_to_look_at_stands_at_the_end(self) -> None:
        fixture.write_unit(self.output, example())

        def odd(*arguments: object) -> dict:
            return {**self.stand_in(*arguments), "undecided_cells_with_a_value": 1, "old_values_not_reproduced": {"qa_rt": 0, "qa_sn": 2, "mztab_class_values": 0}}

        record = self.root / "record.jsonl"
        with mock.patch.object(rgf.engine, "run", odd):
            code, out, _ = self.script(self.output, "--confirmed", "--record", record)
        self.assertEqual(code, 0)
        self.assertIn("0 zeros and 1 other cells undecided", out)
        self.assertIn("do not give (1):\n  unit: qa_sn 2", out)
        self.assertIn("inputs without a check sum in the manifest of the run (1):", out)
        line = json.loads(record.read_text(encoding="utf-8"))
        self.assertEqual((line["undecided_with_a_value"], line["old_values_not_reproduced"]), (1, {"qa_sn": 2}))

    def test_a_folder_of_that_name_that_is_not_ours_stays_as_it_is(self) -> None:
        fixture.write_unit(self.output, example())
        self.corrected.mkdir()
        (self.corrected / "mine.txt").write_text("mine", encoding="utf-8")
        code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual((code, self.runs), (1, []))
        self.assertIn("did not finish", out)
        self.assertEqual([path.name for path in self.corrected.iterdir()], ["mine.txt"])

    def test_two_runs_do_not_work_on_one_unit(self) -> None:
        fixture.write_unit(self.output, example())
        with rgf.Lock(self.output / "corrected.lock"):
            code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual((code, self.runs), (1, []))
        self.assertIn("another run of this tool", out)

    def test_a_unit_that_changes_meanwhile_is_not_repaired(self) -> None:
        made = fixture.write_unit(self.output, example())

        def changing(*arguments: object) -> dict:
            made.table("_Height.txt").write_text("new", encoding="utf-8")
            return self.stand_in(*arguments)

        with mock.patch.object(rgf.engine, "run", changing):
            code, out, _ = self.script(self.output, "--confirmed")
        self.assertEqual(code, 1)
        self.assertIn("changed while it was read", out)
        self.assertFalse(self.corrected.exists())

    def test_too_little_space_is_refused(self) -> None:
        fixture.write_unit(self.output, example())
        with mock.patch.object(rgf, "free_bytes", lambda path: 10):
            code, out, err = self.script(self.output, "--confirmed")
        self.assertEqual((code, self.runs), (2, []))
        self.assertIn("NOT ENOUGH", out)
        self.assertIn("not enough free space", err)

    def test_the_reports_are_chosen_or_left_out_in_words(self) -> None:
        fixture.write_unit(self.output, example())
        code, _, err = self.script(self.output, reports=True)
        self.assertEqual(code, 2)
        self.assertIn("--no-reports", err)


class CampaignTests(_StandInCase):
    def setUp(self) -> None:
        super().setUp()
        self.campaigns = self.root / "_campaigns"
        self.work = self.root / "analysis"

    def unit(self, folder: str) -> Path:
        fixture.write_unit(self.work / folder / "output", example())
        return self.work / folder

    def placed(self, key: str) -> Path:
        """With --place the last three folders of the workspace are kept."""
        return self.root / "place" / self.root.name / "analysis" / key / "corrected" / rgf.SUMMARY

    def ledger(self, name: str, created: str, *units: dict) -> Path:
        return fixture.write_ledger(self.campaigns, name, created, self.work, list(units))

    def test_the_units_come_from_the_ledgers(self) -> None:
        ledger = self.ledger(
            "one", "2026-01-01",
            {"key": "done", "workspace": self.unit("done")},
            {"key": "held", "workspace": self.unit("held"), "reason": "outputs_produced"},
            {"key": "running", "workspace": self.unit("running"), "state": "published"},
            {"key": "invalid", "workspace": self.unit("invalid"), "state": "invalidated_after_done"},
            {"key": "failed", "workspace": self.work / "failed", "state": "failed", "outputs": 0},
            {"key": "pending", "workspace": None, "state": "pending", "outputs": 0})
        content = ledger.read_bytes()
        code, out, err = self.script("--campaigns", self.campaigns, "--confirmed", "--record", self.root / "record.jsonl")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(sorted(path.parent.name for path in self.runs), ["done", "held"])
        self.assertIn("EX000001/running: left alone: not finished (published)", out)
        self.assertIn("EX000001/invalid: left alone: its output is invalid", out)
        self.assertEqual(ledger.read_bytes(), content)
        record = [json.loads(line) for line in (self.root / "record.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sorted((line["unit_key"], line["status"]) for line in record),
                         [("done", "done"), ("held", "done"), ("invalid", "invalid"), ("running", "not_finished")])

    def test_the_last_campaign_decides_about_a_workspace(self) -> None:
        workspace = self.unit("twice")
        self.ledger("b-first", "2026-01-01", {"key": "u", "workspace": workspace, "state": "failed", "outputs": 0})
        self.ledger("a-second", "2026-02-01", {"key": "u", "workspace": workspace})
        found, _ = rgf.units.from_campaigns(self.campaigns)
        self.assertEqual([(unit.campaign, unit.problem) for unit in found], [("a-second", "")])

    def test_an_exclusion_by_workspace_spares_the_later_run_of_the_same_unit(self) -> None:
        self.ledger("one", "2026-01-01", {"key": "u", "workspace": self.unit("u")})
        self.ledger("two", "2026-02-01", {"key": "u", "workspace": self.unit("u@two")})
        listed = self.root / "invalid.tsv"
        listed.write_text(f"accession\tunit_key\tworkspace\nEX000001\tu\t{self.work / 'u'}\n", encoding="utf-8")
        found, _ = rgf.units.from_campaigns(self.campaigns, rgf.units.read_list(listed))
        self.assertEqual([unit.name for unit in found], ["EX000001/u", "EX000001/u@two"])
        self.assertEqual([(unit.workspace.name, unit.problem, unit.note) for unit in found],
                         [("u", "excluded by --exclude", "its catalog unit ran again in two"), ("u@two", "", "")])
        listed.write_text("u\n", encoding="utf-8")
        code, _, err = self.script("--campaigns", self.campaigns, "--exclude", listed)
        self.assertEqual(code, 2)
        self.assertIn("names 2 units", err)

    def test_a_name_that_stands_for_no_unit_is_refused(self) -> None:
        self.ledger("one", "2026-01-01", {"key": "u", "workspace": self.unit("u")})
        listed = self.root / "invalid.txt"
        listed.write_text("v\n", encoding="utf-8")
        code, _, err = self.script("--campaigns", self.campaigns, "--exclude", listed, "--confirmed")
        self.assertEqual((code, self.runs), (2, []))
        self.assertIn("v names 0 units", err)

    def test_one_unit_that_fails_does_not_stop_the_others(self) -> None:
        self.ledger("one", "2026-01-01", *({"key": key, "workspace": self.unit(key)} for key in ("a", "b", "c")))

        def sometimes(executable: Path, output: Path, *rest: object) -> dict:
            if output.parent.name == "b":
                raise rgf.engine.EngineError("refused: made up", refused=True)
            return self.stand_in(executable, output, *rest)

        with mock.patch.object(rgf.engine, "run", sometimes):
            code, out, _ = self.script("--campaigns", self.campaigns, "--confirmed", "--jobs", "1")
        self.assertEqual(code, 1)
        self.assertIn("EX000001/b: NOT REPAIRED: refused: made up", out)
        self.assertIn("2 repaired, 0 done before, 1 not repaired", out)
        self.assertTrue(out.rstrip().endswith("NOT REPAIRED (1):\n  EX000001/b: refused: made up"), "again at the end, where it is seen")
        self.assertEqual([(self.work / key / "output" / "corrected").is_dir() for key in "abc"], [True, False, True])

    def test_another_place_keeps_the_units_apart(self) -> None:
        self.ledger("one", "2026-01-01", *({"key": key, "workspace": self.unit(key)} for key in ("a", "b")))
        before = snapshot(self.work)
        code, out, _ = self.script("--campaigns", self.campaigns, "--place", self.root / "place", "--confirmed")
        self.assertEqual(code, 0, out)
        self.assertEqual(snapshot(self.work), before)
        for key in "ab":
            self.assertTrue(self.placed(key).is_file())

    def test_two_runs_of_one_unit_get_folders_of_their_own_elsewhere_too(self) -> None:
        self.ledger("one", "2026-01-01", {"key": "u", "workspace": self.unit("u")})
        self.ledger("two", "2026-02-01", {"key": "u", "workspace": self.unit("u@two")})
        for expected in ("2 repaired, 0 done before", "0 repaired, 2 done before"):
            code, out, _ = self.script("--campaigns", self.campaigns, "--place", self.root / "place", "--confirmed")
            self.assertEqual(code, 0, out)
            self.assertIn(expected, out)
        self.assertTrue(self.placed("u").is_file() and self.placed("u@two").is_file())

    def test_a_finished_unit_that_is_left_alone_counts_as_not_repaired(self) -> None:
        for key, ending in (("no-table", ".qa.tsv"), ("two-tables", ".mzTab")):
            table = next((self.unit(key) / "output").glob("*" + ending))
            table.unlink() if key == "no-table" else shutil.copyfile(table, table.with_name("AlignResult-2.mzTab"))
        (self.unit("foreign") / "output" / "corrected").mkdir()
        self.ledger("one", "2026-01-01", *({"key": key, "workspace": self.work / key} for key in ("no-table", "two-tables", "foreign")),
                    {"key": "excluded", "workspace": self.unit("excluded")}, {"key": "good", "workspace": self.unit("good")})
        listed, record = self.root / "list.txt", self.root / "record.jsonl"
        listed.write_text("excluded\n", encoding="utf-8")
        arguments = ("--campaigns", self.campaigns, "--exclude", listed, "--record", record)
        code, out, _ = self.script(*arguments)
        self.assertEqual(code, 0, "a preview")
        self.assertIn("1 to repair, 0 done before, 1 excluded, 3 finished but left alone", out)
        self.assertFalse(record.exists())
        for good in ("done", "done_before"):  # the second time nothing is left to repair, and still not all is well
            code, out, _ = self.script(*arguments, "--confirmed")
            self.assertEqual(code, 1, out)
            self.assertIn("NOT REPAIRED (3):", out)
            lines = {line["unit_key"]: line for line in map(json.loads, record.read_text(encoding="utf-8").splitlines())}
            self.assertEqual({key: line["status"] for key, line in lines.items()},
                             {"no-table": "left_alone", "two-tables": "left_alone", "foreign": "left_alone", "excluded": "excluded", "good": good})
            self.assertEqual(lines["no-table"]["reason"], "0 files *.qa.tsv instead of one")
        self.assertEqual(len(self.runs), 1)

    def test_a_path_that_would_be_too_long_is_named_in_the_plan(self) -> None:
        self.ledger("one", "2026-01-01", {"key": "u", "workspace": self.unit("u")})
        unit = rgf.units.one(self.work / "u" / "output")
        needed = rgf.longest_path(unit, rgf.target_of(unit, None), True)
        figure = unit.output / "corrected.partial" / "run" / "output" / "qa_figures" / rgf.reports.LONGEST_FIGURE
        self.assertEqual(needed, len(str(figure)))
        self.assertLess(rgf.longest_path(unit, rgf.target_of(unit, None), False), needed)
        for limit, code in ((needed, 0), (needed - 1, 1)):
            with mock.patch.object(rgf, "PATH_LIMIT", limit), mock.patch.object(rgf.reports, "run", lambda job: {"status": "made"}):
                interactive = self.root / "interactive"
                (interactive / "msdial_app").mkdir(parents=True, exist_ok=True)
                (interactive / "msdial_app" / "materials_methods.py").touch()
                shutil.rmtree(unit.output / "corrected", ignore_errors=True)
                got, out, err = self.script("--campaigns", self.campaigns, "--interactive", interactive, "--confirmed", reports=True)
            self.assertEqual(got, code, out + err)
        self.assertIn(f"a path of {needed} characters", out)
        self.assertIn("--place", out)

    def test_a_ledger_that_cannot_be_read_stops_a_confirmed_run(self) -> None:
        self.ledger("one", "2026-01-01", {"key": "u", "workspace": self.unit("u")})
        (self.campaigns / "two").mkdir()
        (self.campaigns / "two" / "ledger.sqlite").write_text("this is no database", encoding="utf-8")
        code, out, _ = self.script("--campaigns", self.campaigns)
        self.assertEqual(code, 0)
        self.assertIn("LEDGER NOT READ: two", out)
        code, _, err = self.script("--campaigns", self.campaigns, "--confirmed")
        self.assertEqual((code, self.runs), (2, []))
        self.assertIn("not complete", err)

    def test_code_that_is_not_a_clean_commit_is_refused_for_campaigns(self) -> None:
        self.ledger("one", "2026-01-01", {"key": "u", "workspace": self.unit("u")})
        for state in ({"commit": "c" * 40, "dirty": True}, {"commit": "", "dirty": None}):
            with mock.patch.object(rgf, "git_state", lambda root, state=state: state):
                code, _, err = self.script("--campaigns", self.campaigns, "--confirmed")
            self.assertEqual((code, self.runs), (2, []))
            self.assertIn("not a clean commit", err)


INTERACTIVE = {
    "__init__.py": '__version__ = "0.0.1"\n',
    "mztab_validation.py": 'def validate_mztab_file(path):\n    return {"status": "passed", "errors": [], "warnings": [], "file": str(path)}\n',
    "run_finalisation.py": 'def standing_holds(manifest):\n    return manifest.get("finalisation_holds") or []\n',
    "quality_assurance.py": (
        "def build_lcms_qa_report_from_file(path, standards, spot_observer=None):\n"
        "    lines = open(path, encoding='utf-8').read().splitlines()[1:]\n"
        "    return {'zeros': sum(line.split('\\t')[5] == '0' for line in lines)}\n"),
    "qa_figure_outputs.py": (
        "from pathlib import Path\n"
        "class QaMatrixReader:\n    def add_qa_spot(self, rows):\n        pass\n"
        "def current_run_figures(table, folder, reader=None):\n"
        "    made = Path(folder) / 'qa_figures' / 'one.svg'\n    made.parent.mkdir()\n    made.write_text('<svg/>')\n    return {}, [made]\n"),
    "materials_methods.py": (
        "import json, zipfile\nfrom pathlib import Path\n"
        "def assess_qa(report):\n    return {'checks': [{'metric': 'zeros', 'value': report['zeros'], 'status': 'pass' if report['zeros'] < 2 else 'fail'}]}\n"
        "def qa_report_for_run(report, folder):\n    return report\n"
        "def generate_publication_report(state, qa, folder, app_version, console_version, supplementary_files):\n"
        "    folder = Path(folder)\n"
        "    if state.get('write_to'):\n        Path(state['write_to']).write_text('changed')\n"
        "    names = ['MS_DIAL_Materials_and_Methods.txt', 'MS_DIAL_QA_Results.txt', 'Supplementary_Table_MS_DIAL.tsv', 'Supplementary_Table_MS_DIAL.xlsx']\n"
        "    for name in names:\n        (folder / name).write_text(app_version + ' ' + state['output_root'])\n"
        "    (folder / 'MS_DIAL_publication_report.json').write_text(json.dumps({'qa_assessment': assess_qa(qa)}))\n"
        "    with zipfile.ZipFile(folder / 'MS_DIAL_publication_reporting_bundle.zip', 'w') as bundle:\n"
        "        for name in [*names, 'MS_DIAL_publication_report.json']:\n            bundle.write(folder / name, name)\n"
        "        for path, name in supplementary_files:\n            bundle.write(path, name)\n"
        "    return {'warnings': []}\n"),
}


@unittest.skipUnless(BUILDS, "needs Windows and the .NET SDK")
class ReportTests(_Case):
    """The report step, with a stand-in for MS-DIAL Interactive that has the functions it calls."""

    def setUp(self) -> None:
        super().setUp()
        self.interactive = self.root / "interactive"
        (self.interactive / "msdial_app").mkdir(parents=True)
        for name, text in INTERACTIVE.items():
            (self.interactive / "msdial_app" / name).write_text(text, encoding="utf-8")
        fixture.write_unit(self.output, example())
        self.settings = {"output_root": str(self.output), "export_folder_path": str(self.output), "msdial_interactive_version": "0.0.0"}
        (self.output / "MS_DIAL_publication_report.json").write_text(
            json.dumps({"qa_assessment": {"checks": [{"metric": "zeros", "value": 2, "status": "fail"}]}}), encoding="utf-8")

    def unit_files(self) -> dict[str, tuple[bytes, int]]:
        return {name: value for name, value in snapshot(self.output.parent).items() if "/corrected/" not in name}

    def run_script(self, **settings: str) -> tuple[int, str]:
        (self.output / "workflow-settings.json").write_text(json.dumps({**self.settings, **settings}), encoding="utf-8")
        before = self.unit_files()
        code, out, err = self.script(self.output, "--interactive", self.interactive, "--confirmed", reports=True)
        self.assertEqual(self.unit_files(), before)
        return code, out + err

    def test_the_report_is_made_from_the_corrected_tables_and_says_so(self) -> None:
        code, out = self.run_script()
        self.assertEqual(code, 0, out)
        report = self.summary()["report"]
        self.assertEqual((report["status"], report["mztab_validation"]["status"], report["interactive_version"]), ("made", "passed", "0.0.1"))
        self.assertEqual((report["qa"]["before"]["zeros"]["value"], report["qa"]["after"]["zeros"]["value"]), (2, 1))
        self.assertEqual(report["qa"]["verdicts_changed_by_the_correction"], ["zeros"])
        methods = (self.corrected / "MS_DIAL_Materials_and_Methods.txt").read_text(encoding="utf-8")
        self.assertIn("corrected after the run (repair-gap-filled-zeros", methods)
        self.assertIn(os.path.join("corrected.partial", "run", "output"), methods, "the stand-in names the folder it was given: the mirror")
        with zipfile.ZipFile(self.corrected / "MS_DIAL_publication_reporting_bundle.zip") as bundle:
            self.assertEqual(bundle.read("MS_DIAL_Materials_and_Methods.txt").decode("utf-8").splitlines(), methods.splitlines())
            self.assertIn("correction_after_the_run", json.loads(bundle.read("MS_DIAL_publication_report.json")))
            self.assertIn("qa_figures/one.svg", bundle.namelist())
        self.assertTrue((self.corrected / "qa_figures" / "one.svg").is_file())
        self.assertFalse((self.corrected / "run").exists())

    def test_changed_verdicts_stand_at_the_end_also_for_a_unit_done_before(self) -> None:
        for expected in ("1 repaired, 0 done before", "0 repaired, 1 done before"):
            code, out = self.run_script()
            self.assertEqual(code, 0, out)
            self.assertIn(expected, out)
            self.assertIn("QA verdicts changed by the correction (1):\n  unit: zeros", out)

    def test_tables_without_reports_are_not_done_when_reports_are_asked_for(self) -> None:
        self.run_script()
        shutil.rmtree(self.corrected)
        self.assertEqual(self.script(self.output, "--confirmed")[0], 0)
        self.assertIn("1 done before", self.script(self.output)[1], "the tables alone are what --no-reports asks for")
        code, out = self.run_script()
        self.assertEqual(code, 1)
        self.assertIn("it was made without QA and publication report; --replace makes it again", out)
        code, out, _ = self.script(self.output, "--interactive", self.interactive, "--confirmed", "--replace", reports=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.summary()["report"]["status"], "made")
        self.assertIn("1 done before", self.script(self.output)[1], "more than --no-reports asks for is done too")

    def test_a_unit_with_read_only_files_is_repaired_and_stays_read_only(self) -> None:
        # Without the column "In-silico matched" the report step also needs the peak tables, and gets links to them.
        table = self.output / "AlignResult-1.qa.tsv"
        table.write_text("".join(line.rpartition("\t")[0] + "\n" for line in table.read_text(encoding="utf-8").splitlines()), encoding="utf-8", newline="")
        (self.output / "injection.mdpeak").write_text("peaks", encoding="utf-8")
        manifest = self.output.parent / "provenance" / "run-manifest.json"
        manifest.parent.mkdir()
        manifest.write_text("{}", encoding="utf-8")
        settings = self.output / "workflow-settings.json"
        settings.write_text(json.dumps({**self.settings, "msp_annotators": ["one"]}), encoding="utf-8")
        files = [path for path in self.output.parent.rglob("*") if path.is_file()]
        for path in files:
            path.chmod(0o444)
        before = self.unit_files()
        for arguments in (("--interactive", self.interactive, "--confirmed"), ("--interactive", self.interactive, "--confirmed", "--replace")):
            code, out, err = self.script(self.output, *arguments, reports=True)
            self.assertEqual(code, 0, out + err)
            self.assertEqual(self.summary()["report"]["qa"]["verdicts_changed_by_the_correction"], ["zeros"], "with the original table judged again")
            self.assertEqual(self.unit_files(), before)
            self.assertFalse(any(os.access(path, os.W_OK) for path in files))
            (self.corrected / "AlignResult-1.mzTab").unlink()
        self.assertEqual([path.name for path in self.output.glob("corrected*")], ["corrected"])

    def test_a_report_step_that_writes_into_the_unit_is_stopped(self) -> None:
        code, out = self.run_script(write_to=str(self.root / "elsewhere.txt"))
        self.assertEqual(code, 1)
        self.assertIn("may not write there", out)
        self.assertFalse((self.root / "elsewhere.txt").exists())
        self.assertFalse(self.corrected.exists())

    def test_a_unit_with_a_standing_hold_gets_tables_but_no_report(self) -> None:
        manifest = self.output.parent / "provenance" / "run-manifest.json"
        manifest.parent.mkdir()
        manifest.write_text(json.dumps({"finalisation_holds": [{"step": "made_up", "blocks": ["sharing"]}]}), encoding="utf-8")
        code, out = self.run_script()
        self.assertEqual(code, 0, out)
        self.assertEqual((self.summary()["report"]["status"], self.summary()["report"]["holds"]), ("not_made", ["made_up"]))
        self.assertIn("no QA and publication report (1):\n  unit: the unit has a standing hold", out)
        self.assertFalse((self.corrected / "MS_DIAL_Materials_and_Methods.txt").exists())
        self.assertTrue((self.corrected / "AlignResult-1.mzTab").is_file())


if __name__ == "__main__":
    unittest.main()
