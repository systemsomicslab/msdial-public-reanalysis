# Repair of gap-filled zeros

`scripts/repair-gap-filled-zeros.py` corrects the alignment tables of finished units in which cells are 0 although
the file has signal. It writes corrected copies into a new folder and never changes a file of the unit.

## What was wrong

When a feature is not detected in a file, MS-DIAL looks for its peak again in the chromatogram of that file (gap
filling): it smooths the points in a window around the retention time of the row and takes the peak top nearest to
that time. Since MsdialWorkbench PR #657 (October 2025) the LC-MS gap filler accepts a point as a peak top when
neither neighbour is higher. Every point of a flat stretch passes, also a stretch of zeros. If such a stretch lies
nearer to the expected time than the real peak, the cell becomes 0. Before that change a top had to fall on at least
one side, and the repair of the program (MsdialWorkbench PR #1083) asks for that again.

Every unit of the campaigns that was looked at was made with the faulty rule. In the median unit about 1 % of all
cells of the alignment are such wrong zeros; the range is from none to about a quarter. The part is largest where many
files have a true zero baseline. Detected peaks, annotations and MS/MS spectra are not affected.

## What the repair does

The unit keeps the smoothed chromatogram of every cell (`*.EIC.aef`) and the cells themselves (`*_PeakProperties.arf`),
so neither the raw data nor a run of MS-DIAL is needed. For every gap-filled cell the program `scripts/gap_repair/csharp`

1. undoes the smoothing over the stored range and smooths the points again over the window the gap filler used;
2. repeats the faulty rule, and requires that it gives the stored height;
3. applies the former rule. If that gives another height and the stored one is 0, the cell is corrected.

A cell stays as it is and is listed as undecided when a point that matters is not stored, when the stored height is not
reproduced, when a flat stretch is decided only by the rounding of the stored numbers, or when the stored height is not
0. Detected cells are never touched. A unit is refused as a whole when a table does not agree with the binary in any
height, when a file is missing or cut off, when retention times were corrected and the record of it is missing, or when
the run had other settings than the ones the rule was checked for (LC-MS, forced insertion, linear weighted moving
average). It is refused too when an input has another check sum than the run recorded in
`provenance/run-manifest.json`, and when more than 10 % of its gap-filled cells (and more than 50) cannot be decided:
the settings or the files are then not those of the run. In 485 units of the campaigns the largest part was 4.7 %.

Checked against units run twice on the same raw data, with the faulty and with the repaired program: of 12,962 cells
that differ, 12,719 were corrected to the value of the repaired program and 242 were listed as undecided. Checked against raw data
of nine units: 96 % of the wrong zeros were corrected, 4 % listed, and about 0.1 % passed over without being listed.

## What it does not prove

**It restores the former rule of the program, not the truth.** A restored value is what MS-DIAL would have written
before October 2025, and that can be the peak of a neighbouring compound:

- Of the restored values at or above the minimum peak height, about four in ten lie nearer to another row of the same
  m/z or are already the detected peak of another row in that file. Of all restored values it is about 6 %. The part
  differs much between units: in the unit with the most files, 80 % of the values at or above the minimum peak height
  are already the detected peak of another row.
- About three quarters of the restored tops lie more than 0.02 min outside the retention time range of the row's
  detected peaks.

`gap_filled_zeros_corrected.tsv` says both for every cell, so a reader can leave such values out. A zero can also be
right: it stays where the former rule gives 0 too.

Not corrected, because they are not made from the four tables: the binaries of the project (the MS-DIAL GUI goes on
showing the old values), the peak links by correlation between samples, the candidate and lipid retention time lists,
and the data mining handoff.

## The new folder

By default `corrected`, beside the tables of the unit (`--place` puts it elsewhere):

| File | Content |
|---|---|
| `*_Height.txt`, `*.mdalign`, `*.qa.tsv`, `*.mzTab` | The four tables. Everything that is not corrected is the same byte for byte. In the mzTab the class means and variations follow, and `software[n]` with its settings names this tool, its version and the number of cells. |
| `gap_filled_zeros_corrected.tsv` | Every changed cell: row, file, height and retention time before and after, area, the row of which the new top is already the detected peak in this file, and the distance to the retention time range of the row's detected peaks. |
| `gap_filled_zeros_undecided.tsv` | Every undecided cell with the reason and the estimated height. Cells stored as 0 come first, the largest estimate at the top. |
| `gap_filled_zeros_summary.json` | Counts by size, SHA-256, size and time of all inputs, SHA-256 and size of all outputs, version and commit of the tool, QA verdicts before and after. |
| `qa_figures/`, `MS_DIAL_*`, `Supplementary_Table_MS_DIAL.*` | QA figures and publication report, made again from the corrected QA table. Methods and QA results carry a paragraph about the correction. |

The folder appears under its name only when it is complete; until then it is called `corrected.partial`.

The next run calls a unit done only when its folder fits: made by the same version of the tool, from the files the unit
has now, with every output in it, and with the reports when they are asked for. Otherwise it names the reason, leaves the
folder as it is and counts the unit as not repaired. `--replace` removes such a folder and makes it again, unless it holds
a file this tool did not write.

The gate (`scripts/verify-run-invariants.py`) reads the unit's own tables and gives the same report with and without the
new folder. A program that searches the output folder with all its subfolders finds two mzTab files from then on.
`find_mztab_files` of MS-DIAL Interactive is one: do not make the unit's own publication report again while `corrected`
lies there, or use `--place`.

### QA and publication report

`msdial_generate_lcms_qa` and `msdial_generate_publication_report` need the server, but only pass the work on.
`scripts/gap_repair/reports.py` calls the same functions directly, from the checkout given with `--interactive`, in a
process that may write only into the new folder. With the version of MS-DIAL Interactive that made the original report,
the new one differs only in the values that follow from the corrected cells and in the added paragraph. A newer version
can also change the text. When a QA verdict differs from the one of the run, the original table is judged again with
the same version, and only what the correction caused is reported as changed.

**A verdict can turn from pass to fail, and that is not a fault of the repair.** The run-order intensity correlation uses
the median of all heights above 0 of an injection. A cell that was 0 did not count there; restored it does, and many
restored values are small, so the median falls, by a different amount in each injection. The median RSD of the QC
injections can rise too. In 18 of 504 finished units a verdict changed, mostly this one. Of the 15 changed
verdicts of the 211 units looked at more closely, 7 went from pass to fail and 8 from fail to pass. The end of the output
lists all units with a changed verdict, and the new verdict stands in the new publication report.

Two things the server does are left out: it does not take the new files into the unit's list of retained files, and a
unit with a standing hold of its finalisation gets its tables but no report. The end of the output names such units; when
the hold is released, remove the folder and repeat the command.

## How to run

It needs Windows, the .NET SDK (the program is built at the first use) and a checkout of MS-DIAL Interactive.

One unit; without `--confirmed` it only prints the plan and writes nothing:

```text
python -I -X utf8 scripts/repair-gap-filled-zeros.py <workspace>\output --interactive <checkout of MS-DIAL Interactive>
```

All finished units, from the ledgers on that day:

```text
python -I -X utf8 scripts/repair-gap-filled-zeros.py --campaigns <workspace root>\_campaigns ^
    --exclude <list of units whose output is not valid> ^
    --interactive <checkout> --record <file.jsonl> --confirmed
```

- The ledgers are opened read only. A unit is taken when it is finished and has output, also when it was held at the
  end. The plan lists each unit that is left alone, with the reason, and says when the same unit ran again later.
- `--exclude` takes a workspace or a unit key on every line, or a table with a column of workspaces. In a table only the
  workspace counts, because a unit that ran again has the same key in another workspace.
- The command can be stopped and repeated: finished units are passed over, a half-made one is made again.
- One unit that fails does not stop the others. The exit code is 0 only when every finished unit that is not excluded is
  repaired, now or before. It is 1 also when a unit was left alone because a file is missing or doubled or because of a
  folder that does not fit. These units stand once more at the end of the output.
- `--record` gets one line for every unit of the plan at each confirmed run: repaired, done before, excluded, not finished,
  left alone or failed, with the reason. The last line of a unit counts.
- A unit whose report cannot be made again fails as a whole; `--no-reports` gives its tables alone.
- The chromatograms and cells of a unit may lie deeper than 259 characters; the tool reads them there.
- The plan refuses a unit for which it would have to write a path of more than 259 characters. The longest one of the campaigns
  has 254 (a temporary name of a QA figure). `--place` with a short folder helps; it keeps repository, accession and unit
  as folders.
- For campaigns the tool must be a clean commit, which every summary names.

It works at the lowest priority for processor and disk, two units at a time with two threads each (`--jobs`). Measured
beside other work that kept the computer fully busy: 8 s for a unit with 0.1 GB of chromatograms, 52 s for 1.6 GB,
106 s for 3.8 GB and 12 min for 18.6 GB (1139 files). The unit with the largest chromatograms, 43 GB, took 6 min on a
computer that was less busy. About half of the time is the QA. A unit takes up to 3.7 GB of memory, so two at a time can take
about 7.5 GB. The preview estimates the time and the space of all units; for 151 units with 99 GB of chromatograms it said
37 min and it took 34.
