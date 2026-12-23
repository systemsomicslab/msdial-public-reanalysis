using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;

/// <summary>A gap-filled cell whose value changes, or whose value cannot be decided (Why is then the reason).</summary>
struct Cell
{
    public int Row, File;
    public double Old, New, Area;
    /// <summary>Time of the new peak on the corrected axis, float as the program stores it.</summary>
    public float Time;
    public string Why;
    /// <summary>The row of which the new top is already the detected peak in this file, or -1.</summary>
    public int OtherRow;
    /// <summary>Minutes between the new peak and the range of the row's detected peaks, 0 inside.</summary>
    public double Outside;
}

/// <summary>Finds the gap-filled cells that are 0 only because the flat-stretch rule took the zeros beside a peak for the peak.</summary>
sealed class Repair
{
    /// <summary>Two tops are called the same peak within this many minutes (and the m/z window of the chromatogram).</summary>
    public const double SamePeakMinutes = 0.02;

    readonly Unit unit; readonly int threads;
    public Dictionary<int, Cell[]> Corrected = new Dictionary<int, Cell[]>();
    public List<Cell> Undecided = new List<Cell>();
    public long GapCells, ZeroCells;
    public string ChromatogramsSha256;

    public Repair(Unit unit, int threads) { this.unit = unit; this.threads = threads; }
    ParallelOptions Parallelism => new ParallelOptions { MaxDegreeOfParallelism = threads };

    /// <summary>A stored number and a repeated one count as equal within the rounding of the tables.</summary>
    static double Tolerance(double height) => Math.Max(0.5, 1e-3 * height);
    public static string Whole(double height) => Math.Round(height, 0).ToString(CultureInfo.InvariantCulture);

    public void Run() {
        int rows = unit.Rows.Count; var spare = new ConcurrentBag<GapFill>();
        using (var sha = SHA256.Create()) using (var file = new ChromatogramFile(unit.Chromatograms, unit.Files.Length, true)) {
            Refusal.Unless(file.Rows == rows, "the chromatogram file has " + file.Rows + " rows, the peak properties " + rows);
            var scans = Scans(out var covered);
            var head = file.Head(); sha.TransformBlock(head, 0, head.Length, null, 0);
            // One thread reads ahead (and takes the check sum) while the others work on the block before.
            Task<byte[]> Next(int a, int b) => Task.Run(() => { var x = file.Read(a, b); sha.TransformBlock(x, 0, x.Length, null, 0); return x; });
            int from = 0, to = file.Block(0); var next = rows > 0 ? Next(from, to) : null;
            while (from < rows) {
                var bytes = next.GetAwaiter().GetResult(); int start = from, count = to - from;
                from = to; to = file.Block(from); next = from < rows ? Next(from, to) : null;
                var found = new List<Cell>[count];
                try {
                    Parallel.For(0, found.Length, Parallelism, () => spare.TryTake(out var x) ? x : new GapFill(), (i, _, work) => {
                        found[i] = Decide(start + i, file.Parse(bytes, start, start + i), scans, covered, work); return work;
                    }, spare.Add);
                }
                catch (AggregateException e) { throw e.Flatten().InnerExceptions[0]; }
                foreach (var cells in found) {
                    if (cells == null) continue;
                    var fix = cells.Where(c => c.Why == null).ToArray();
                    if (fix.Length > 0) Corrected[fix[0].Row] = fix;
                    Undecided.AddRange(cells.Where(c => c.Why != null));
                }
            }
            sha.TransformFinalBlock(new byte[0], 0, 0); ChromatogramsSha256 = Bytes.Hex(sha.Hash);
        }
        Locate();
        // First the zeros, which may be wrong in the table, the largest estimated value first.
        Undecided = Undecided.OrderBy(c => c.Old < 0.5 ? 0 : 1).ThenByDescending(c => c.New).ThenBy(c => c.Row).ThenBy(c => c.File).ToList();
    }

    /// <summary>The scan times of every file on its own axis, read from a small set of rows whose stored ranges cover the retention time axis.</summary>
    float[][] Scans(out List<(double From, double To)> covered) {
        var rows = unit.Rows; int n = unit.Files.Length; covered = new List<(double, double)>();
        var order = Enumerable.Range(0, rows.Count).OrderBy(i => rows[i].From).ToArray(); var pick = new List<int>();
        double end = double.NegativeInfinity; int p = 0;
        while (p < order.Length) {
            int best = -1;
            while (p < order.Length && rows[order[p]].From <= end - 0.25) { if (best < 0 || rows[order[p]].To > rows[best].To) best = order[p]; p++; }
            if (best < 0 || rows[best].To <= end) {
                if (p >= order.Length) break;
                best = order[p]; p++;
                if (rows[best].To <= end) continue;
            }
            pick.Add(best); var x = rows[best];
            if (x.From > end - 0.06) covered.Add((x.From, x.To));
            else { var q = covered[covered.Count - 1]; covered[covered.Count - 1] = (q.From, Math.Max(q.To, x.To)); }
            end = Math.Max(end, x.To);
        }
        var times = new Dictionary<float, int>[n]; for (int f = 0; f < n; f++) times[f] = new Dictionary<float, int>();
        using (var file = new ChromatogramFile(unit.Chromatograms, n, false)) {
            foreach (var i in pick.OrderBy(i => i)) {
                var row = file.Parse(file.Read(i, i + 1), i, i);
                for (int f = 0; f < n; f++) {
                    var t = row[f].Time;
                    for (int k = 0; k < t.Length;) { // two scans may carry the same time
                        int q = k + 1; while (q < t.Length && t[q] == t[k]) q++;
                        if (!times[f].TryGetValue(t[k], out var c) || c < q - k) times[f][t[k]] = q - k;
                        k = q;
                    }
                }
            }
        }
        return times.Select(x => x.OrderBy(v => v.Key).SelectMany(v => Enumerable.Repeat(v.Key, v.Value)).ToArray()).ToArray();
    }

    List<Cell> Decide(int i, ChromatogramFile.Eic[] eics, float[][] allScans, List<(double From, double To)> covered, GapFill work) {
        var row = unit.Rows[i]; if (double.IsNaN(row.Centre)) return null;
        List<Cell> found = null; int gaps = 0, zeros = 0;
        for (int f = 0; f < eics.Length; f++) {
            if (row.Peak[f] >= 0) continue; // detected: never touched
            var eic = eics[f]; var scans = allScans[f]; var restore = unit.Restore[f];
            double old = row.Height[f], centre = row.Centre, width = row.Width;
            gaps++; if (old < 0.5) zeros++;
            if (restore != null) { centre = restore(row.Centre); width = Math.Max(0, restore(row.Centre + row.Width / 2) - restore(row.Centre - row.Width / 2)); }
            double window = Math.Max(width, (double)0.2f);
            int from = Lower(scans, centre - window * 1.5), to = Upper(scans, centre + window * 1.5), stored = 0, count = eic.Time.Length;
            bool inside = false; double a = row.Centre - window * 1.5, z = row.Centre + window * 1.5;
            foreach (var c in covered) if (a >= c.From - 0.02 && z <= c.To + 0.02) inside = true;
            if (count > 0) {
                stored = Lower(scans, eic.Time[0]);
                if (stored + count > scans.Length || scans[stored] != eic.Time[0] || scans[stored + count - 1] != eic.Time[count - 1]) inside = false;
            }
            work.Desmooth(eic.Time, eic.Height, unit.SmoothingLevel);
            work.Resmooth(scans, from, to, stored, count, unit.SmoothingLevel);
            var now = work.Pick(scans, from, to - from, centre, unit.TimeTolerance, GapFill.Rule.FlatPasses);
            var then = work.Pick(scans, from, to - from, centre, unit.TimeTolerance, GapFill.Rule.MustFall);
            var firm = work.Pick(scans, from, to - from, centre, unit.TimeTolerance, GapFill.Rule.MustFallBeyondRounding);
            bool flat = Math.Abs(then.Height - firm.Height) > Tolerance(then.Height);
            bool same = Math.Abs(now.Height - old) <= Tolerance(old), differs = Math.Abs(then.Height - old) > Tolerance(old);
            if (same && !differs) continue;
            string why = !inside ? "the stored chromatograms do not cover the window of the cell"
                : flat ? "a flat stretch: the order of its points lies within rounding"
                : !now.Certain || !then.Certain ? "a part of the window is not stored"
                : !same ? "the stored height is not reproduced"
                : old >= 0.5 ? "the stored height lies on a flat stretch above 0" : null;
            if (why == null && Whole(then.Height) == Whole(old)) continue;
            var correct = unit.Correct[f];
            (found = found ?? new List<Cell>()).Add(new Cell {
                Row = i, File = f, Old = old, New = then.Height, Area = then.Area, Why = why, OtherRow = -1,
                Time = (float)(correct == null ? then.Time : correct(then.Time)),
            });
        }
        Interlocked.Add(ref GapCells, gaps); Interlocked.Add(ref ZeroCells, zeros);
        return found;
    }

    static int Lower(float[] x, double v) { int a = 0, b = x.Length; while (a < b) { int m = (a + b) / 2; if (x[m] < v) a = m + 1; else b = m; } return a; }
    static int Upper(float[] x, double v) { int a = 0, b = x.Length; while (a < b) { int m = (a + b) / 2; if (x[m] <= v) a = m + 1; else b = m; } return a; }

    /// <summary>
    /// Says of every corrected cell what its new peak is: how far it lies from the row's detected peaks, and whether it is
    /// already the detected peak of another row in the same file (m/z within the window of the chromatogram, the time within SamePeakMinutes).
    /// </summary>
    void Locate() {
        var byFile = new List<(int Row, int Index)>[unit.Files.Length];
        foreach (var p in Corrected) for (int k = 0; k < p.Value.Length; k++) (byFile[p.Value[k].File] = byFile[p.Value[k].File] ?? new List<(int, int)>()).Add((p.Key, k));
        Parallel.For(0, byFile.Length, Parallelism, f => {
            if (byFile[f] == null) return;
            var rows = Enumerable.Range(0, unit.Rows.Count).Where(i => unit.Rows[i].Peak[f] >= 0).ToArray();
            var mass = rows.Select(i => unit.Rows[i].Mass[f]).ToArray(); Array.Sort(mass, rows);
            foreach (var (i, k) in byFile[f]) {
                ref var c = ref Corrected[i][k]; var row = unit.Rows[i];
                c.Outside = Math.Max(0, Math.Max(row.FirstDetected - c.Time, c.Time - row.LastDetected));
                double own = row.Mass[f], best = SamePeakMinutes, bestMass = double.MaxValue;
                for (int j = Lower(mass, own - unit.MassTolerance); j < rows.Length && mass[j] <= own + unit.MassTolerance; j++) {
                    double t = Math.Abs(unit.Rows[rows[j]].Time[f] - c.Time), m = Math.Abs(mass[j] - own);
                    if (t < best || t == best && m < bestMass) { best = t; bestMass = m; c.OtherRow = rows[j]; }
                }
            }
        });
    }
}
