"""An invented finished unit for test_repair_gap_filled_zeros.py: the two binaries MS-DIAL leaves (.EIC.aef and
_PeakProperties.arf), the four tables that agree with them, and a campaign ledger that names the unit.

Scans lie 0.01 min apart. A chromatogram is given as {time: raw intensity}; the .aef holds it as MS-DIAL stores it,
smoothed over the range of its row with the triangle 1 2 3 4 3 2 1. All names and numbers are made up.
"""

from __future__ import annotations

import sqlite3
import statistics
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STEP = 0.01
SCANS = [struct.unpack("<f", struct.pack("<f", index * STEP))[0] for index in range(1, 400)]
NOISE = 10.0

# A narrow peak that starts beside a stretch of zeros: the shape the faulty rule missed.
PEAK = [40, 200, 700, 1006, 700, 200, 40]  # smoothed: a top of 569


def peak(at: float, scale: float = 1.0) -> dict[int, float]:
    """Raw intensities by scan number, with the top at the time given."""
    top = round(at / STEP)
    return {top - 3 + offset: value * scale for offset, value in enumerate(PEAK)}


def smooth(raw: dict[int, float], scan: int, low: int, high: int) -> float:
    total = weight = 0.0
    for other in range(max(low, scan - 3), min(high, scan + 3) + 1):
        share = 4 - abs(other - scan)
        total += raw.get(other, 0.0) * share
        weight += share
    return total / weight


@dataclass
class Cell:
    height: float
    time: float
    raw: dict[int, float] = field(default_factory=dict)  # on the file's own time axis
    detected: bool = False


@dataclass
class Row:
    cells: list[Cell]
    mass: float = 200.0
    width: float = 0.3


def detected(at: float = 1.0, height: float = 5000.0, shift: float = 0.0) -> Cell:
    """A detected peak; shift is how far the file's own axis lies behind the corrected one."""
    return Cell(height=height, time=at, raw=peak(at + shift, height / 569), detected=True)


def gap(raw: dict[int, float] | None = None, height: float = 0.0, time: float = 0.99) -> Cell:
    return Cell(height=height, time=time, raw=raw or {})


# ---- MessagePack and LZ4, as far as the file needs them

def _int(value: int) -> bytes:
    return struct.pack(">Bi", 0xD2, value)


def _double(value: float) -> bytes:
    return struct.pack(">Bd", 0xCB, value)


def _array(items: list[bytes]) -> bytes:
    head = bytes([0x90 | len(items)]) if len(items) < 16 else struct.pack(">BH", 0xDC, len(items))
    return head + b"".join(items)


NIL = b"\xc0"


def _time(value: float) -> bytes:
    axis = _array([_int(1), _array([_double(value), _int(0), _int(0)])])
    return _array([axis, NIL, NIL, NIL, _int(0)])


def _cell(file_id: int, cell: Cell, row: Row) -> bytes:
    keys: list[bytes] = [NIL] * 53
    keys[0], keys[1] = _int(file_id), b"\xa4file"
    keys[3] = _int(7 if cell.detected else -2)
    half = row.width / 2 if cell.detected else 0.03
    keys[14], keys[15], keys[16] = _time(cell.time - half), _time(cell.time), _time(cell.time + half)
    keys[18], keys[20], keys[22] = _double(cell.height), _double(cell.height), _double(row.mass)
    keys[37] = _array([struct.pack(">Bf", 0xCA, NOISE), _double(1.0)])
    return _array(keys)


def lz4_block(data: bytes) -> bytes:
    """A greedy LZ4 block with matches, so that the reader has to follow them."""
    out, seen, start, at = bytearray(), {}, 0, 0

    def length(value: int) -> bytes:
        return b"" if value < 15 else b"\xff" * ((value - 15) // 255) + bytes([(value - 15) % 255])

    def token(literals: bytes, match: int | None) -> None:
        low = 0 if match is None else match - 4
        out.append(min(len(literals), 15) << 4 | min(low, 15))
        out.extend(length(len(literals)) + literals)

    while at < len(data) - 12:
        found = seen.get(data[at:at + 4])
        seen[data[at:at + 4]] = at
        if found is None or at - found > 0xFFFF:
            at += 1
            continue
        size = 4
        while at + size < len(data) - 5 and data[found + size] == data[at + size]:
            size += 1
        token(data[start:at], size)
        out.extend(struct.pack("<H", at - found) + length(size - 4))
        at += size
        start = at
    token(data[start:], None)
    return bytes(out)


def arf(rows: list[Row], per_chunk: int = 2) -> bytes:
    out = b""
    for first in range(0, len(rows), per_chunk):
        part = rows[first:first + per_chunk]
        plain = struct.pack(">BI", 0xDD, len(part)) + b"".join(
            _array([_cell(index, cell, row) for index, cell in enumerate(row.cells)]) for row in part)
        packed = lz4_block(plain)
        out += struct.pack(">BIB", 0xC9, len(packed) + 5, 99) + struct.pack(">Bi", 0xD2, len(plain)) + packed
    return out


def aef(rows: list[Row], shifts: list[float]) -> bytes:
    """Every row holds the chromatogram of every file over the row's range, on the file's own axis."""
    parts = []
    for row in rows:
        own = [cell for cell in row.cells if cell.detected]
        low = min(cell.time for cell in own) - row.width * 1.5
        high = max(cell.time for cell in own) + row.width * 1.5
        part = struct.pack("<ffffBi", 1.0, low, high, 0.0, 0, len(row.cells))
        for index, (cell, shift) in enumerate(zip(row.cells, shifts)):
            inside = [scan for scan in range(1, 400) if low + shift - 1e-6 <= scan * STEP <= high + shift + 1e-6]
            part += struct.pack("<iifff", index, len(inside), cell.time, cell.time, cell.time)
            for scan in inside:
                part += struct.pack("<ff", SCANS[scan - 1], smooth(cell.raw, scan, inside[0], inside[-1]))
        parts.append(part)
    pointers, at = [], 14 + 8 * len(parts)
    for part in parts:
        pointers.append(at)
        at += len(part)
    return b"CSS1".ljust(10, b"\0") + struct.pack("<i", len(parts)) + struct.pack(f"<{len(parts)}q", *pointers) + b"".join(parts)


# ---- the tables

METHOD = """#Data type
Machine category: LCMS

#Peak detection parameters
Smoothing method: TimeBasedLinearWeightedMovingAverage
Smoothing level: 3
Minimum peak height: 100
MS1 tolerance for centroid: 0.01

#Alignment parameters setting
Retention time tolerance for alignment: 0.1
Force insert peaks in gap filling: True
Alignment light mode: False
Execute RT correction: False
Replace true zero values with 1/2 of minimum peak height over all samples: False
Execute automatic RT correction for alignment: {correction}
"""


def whole(value: float) -> str:
    return f"{value:.0f}"


def number(value: float) -> str:
    return f"{value:.15g}"


@dataclass
class Made:
    output: Path
    names: list[str]
    rows: list[Row]

    def table(self, ending: str, folder: Path | None = None) -> Path:
        return next((folder or self.output).glob("*" + ending))

    def heights(self, folder: Path | None = None) -> list[list[str]]:
        lines = self.table("_Height.txt", folder).read_text(encoding="utf-8").splitlines()[5:]
        return [line.split("\t")[3:] for line in lines]


def write_unit(output: Path, rows: list[Row], shifts: list[float] | None = None) -> Made:
    """shifts: how far the own axis of each file lies behind the corrected one; None for a run without correction."""
    count = len(rows[0].cells)
    names = [f"Injection {index + 1} \u00b5" for index in range(count)]
    data = output / "msdial-intermediates" / "data"
    data.mkdir(parents=True)
    (output / "method.txt").write_text(METHOD.format(correction=shifts is not None), encoding="utf-8")
    (data / "AlignResult-1.EIC.aef").write_bytes(aef(rows, shifts or [0.0] * count))
    (data / "AlignResult-1_PeakProperties.arf").write_bytes(arf(rows))
    head = [["", "", "Class", *(["A"] * 2 + ["B"] * (count - 2))], ["", "", "File type", *["Sample"] * count],
            ["", "", "Injection order", *map(str, range(1, count + 1))], ["", "", "Batch ID", *["1"] * count],
            ["Alignment ID", "Average Rt(min)", "Metabolite name", *names]]
    lines = head + [[str(index), "1", "Unknown", *(whole(cell.height) for cell in row.cells)] for index, row in enumerate(rows)]
    text = "".join("\t".join(line) + "\r\n" for line in lines)
    for ending in ("_Height.txt", ".mdalign"):
        (output / f"AlignResult-1{ending}").write_text(text, encoding="utf-8", newline="")
    (output / "AlignResult-1.mdpeakid.tsv").write_text("\t".join(["Alignment ID", *names]) + "\n", encoding="utf-8")
    columns = ["Alignment ID", "Class", "File", "File type", "Injection order", "Height", "RT", "SN", "In-silico matched"]
    qa = ["\t".join(columns)]
    for index, row in enumerate(rows):
        for name, cell in zip(names, row.cells):
            qa.append("\t".join([str(index), "A", name, "Sample", "1", whole(cell.height), f"{cell.time:.3f}".rstrip("0").rstrip("."),
                                 f"{cell.height / NOISE:.1f}".removesuffix(".0"), "False"]))
    (output / "AlignResult-1.qa.tsv").write_text("\n".join(qa) + "\n", encoding="utf-8", newline="")
    groups = [[0, 1], list(range(2, count))]
    mztab = ["MTD\tmzTab-version\t2.0.0-M", "MTD\tsoftware[1]\t[MS, MS:1003082, MS-DIAL, 5.0]"]
    mztab += [f"MTD\tassay[{index + 1}]\t{name}" for index, name in enumerate(names)]
    for index, group in enumerate(groups):
        mztab.append(f"MTD\tstudy_variable[{index + 1}]-assay_refs\t" + "| ".join(f"assay[{item + 1}]" for item in group))
    assays = [f"abundance_assay[{index + 1}]" for index in range(count)]
    mztab.append("\t".join(["SMH", "SML_ID", *assays, "abundance_study_variable[1]", "abundance_study_variable[2]",
                            "abundance_variation_study_variable[1]", "abundance_variation_study_variable[2]"]))
    for index, row in enumerate(rows):
        values = [[row.cells[item].height for item in group] for group in groups]
        mztab.append("\t".join(["SML", str(index), *(whole(cell.height) for cell in row.cells), *(number(statistics.fmean(item)) for item in values),
                                *(number(statistics.stdev(item)) for item in values)]))
    mztab.append("\t".join(["SFH", "SMF_ID", *assays]))
    mztab += ["\t".join(["SMF", str(index), *(whole(cell.height) for cell in row.cells)]) for index, row in enumerate(rows)]
    (output / "AlignResult-1.mzTab").write_text("\n".join(mztab) + "\n", encoding="utf-8", newline="")
    if shifts is not None:
        summary = ["File ID\tFile name\tAnalytical order\tModel source\tNote"]
        anchors = ["File ID\tUsed\tOriginal RT (min)\tReference RT (min)\tQuality score"]
        for index, (name, shift) in enumerate(zip(names, shifts)):
            summary.append(f"{index}\t{name}\t{index + 1}\tDetectedAnchors\t")
            anchors += [f"{index}\tTrue\t{at + shift}\t{at}\t1" for at in (0.4, 3.0)] + [f"{index}\tFalse\t1.0\t2.0\t1"]
        for kind, content in (("summary", summary), ("anchors", anchors)):
            (output / f"automatic_alignment_rt_correction_{kind}.tsv").write_text("\n".join(content) + "\n", encoding="utf-8")
    return Made(output, names, rows)


def write_ledger(campaigns: Path, campaign: str, created: str, root: Path, units: list[dict[str, Any]]) -> Path:
    """The columns the script reads, of the ledger scripts/campaign/ledger.py writes."""
    folder = campaigns / campaign
    folder.mkdir(parents=True)
    connection = sqlite3.connect(folder / "ledger.sqlite")
    connection.execute("CREATE TABLE campaign(campaign_id TEXT, created_at TEXT, workspace_root TEXT)")
    connection.execute("INSERT INTO campaign VALUES(?, ?, ?)", (campaign, created, str(root)))
    connection.execute("CREATE TABLE unit(unit_key TEXT, catalog_unit_id TEXT, repository TEXT, accession TEXT, state TEXT,"
                       " terminal_reason TEXT, outputs_produced INTEGER, workspace TEXT)")
    for unit in units:
        connection.execute("INSERT INTO unit VALUES(?, ?, ?, ?, ?, ?, ?, ?)", (
            unit["key"], unit.get("catalog", unit["key"]), "example", "EX000001", unit.get("state", "done"),
            unit.get("reason", "completed"), unit.get("outputs", 1), str(unit["workspace"]) if unit["workspace"] else None))
    connection.commit()
    connection.close()
    return folder / "ledger.sqlite"
