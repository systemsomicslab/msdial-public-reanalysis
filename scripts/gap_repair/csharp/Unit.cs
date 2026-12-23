using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

/// <summary>A unit the tool must not touch: something in it does not agree with something else.</summary>
sealed class Refusal : Exception
{
    public Refusal(string message) : base(message) { }
    public static void Unless(bool ok, string message) { if (!ok) throw new Refusal(message); }
}

/// <summary>One row of the alignment: its cells as _PeakProperties.arf stores them, and what the gap filler takes from the detected ones.</summary>
sealed class Row
{
    public int[] Peak; // the peak of the file's own peak list; negative in a gap-filled cell
    public double[] Height, Time;
    public float[] Mass, Noise;
    /// <summary>Centre and width of the detected peaks, and the range over which the chromatograms are stored. NaN without a detected peak.</summary>
    public double Centre = double.NaN, Width, From, To;
    public double FirstDetected, LastDetected, MedianDetected;
}

/// <summary>One finished unit: names, settings, RT correction and the cells of the alignment. Only reads.</summary>
sealed class Unit
{
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    public string Folder, Chromatograms, Properties, HeightTable, AlignmentTable, QaTable, MzTab;
    public string[] Files;
    public double MinimumPeakHeight, TimeTolerance, MassTolerance;
    public int SmoothingLevel;
    /// <summary>From a file's own time to the corrected one, and back; null for a file without correction.</summary>
    public Func<double, double>[] Correct, Restore;
    public List<Row> Rows;
    public string PropertiesSha256;

    static double Number(string s) => double.Parse(s, Inv);

    public static Unit Open(string folder) {
        var u = new Unit { Folder = folder };
        string One(string pattern, SearchOption option = SearchOption.TopDirectoryOnly) {
            var f = Directory.GetFiles(folder, pattern, option);
            Refusal.Unless(f.Length == 1, f.Length + " files " + pattern + " in the output folder instead of one");
            return f[0];
        }
        var method = File.ReadAllText(One("method.txt"));
        string Optional(string key) {
            var m = Regex.Match(method, "^" + Regex.Escape(key) + @":[ \t]*(.*?)\r?$", RegexOptions.Multiline);
            return m.Success ? m.Groups[1].Value.Trim() : null;
        }
        string Setting(string key) { var v = Optional(key); Refusal.Unless(v != null, "method.txt has no \"" + key + "\""); return v; }
        void Only(string key, string value) { var v = Setting(key); Refusal.Unless(v == value, "\"" + key + ": " + v + "\" is not supported, only " + value); }
        Only("Machine category", "LCMS");
        Only("Smoothing method", "TimeBasedLinearWeightedMovingAverage");
        Only("Force insert peaks in gap filling", "True");
        Only("Alignment light mode", "False");
        Only("Execute RT correction", "False");
        Only("Replace true zero values with 1/2 of minimum peak height over all samples", "False");
        u.MinimumPeakHeight = Number(Setting("Minimum peak height"));
        u.TimeTolerance = float.Parse(Setting("Retention time tolerance for alignment"), Inv); // the program keeps both as float
        u.MassTolerance = float.Parse(Setting("MS1 tolerance for centroid"), Inv);
        u.SmoothingLevel = int.Parse(Setting("Smoothing level"), Inv);
        u.HeightTable = One("*_Height.txt"); u.AlignmentTable = One("*.mdalign"); u.QaTable = One("*.qa.tsv"); u.MzTab = One("*.mzTab");
        u.Chromatograms = One("*.EIC.aef", SearchOption.AllDirectories);
        u.Properties = One("*_PeakProperties.arf", SearchOption.AllDirectories);
        using (var r = new StreamReader(One("*.mdpeakid.tsv"))) u.Files = (r.ReadLine() ?? "").Split('\t').Skip(1).ToArray();
        Refusal.Unless(u.Files.Length > 0, "the peak ID table names no file");
        u.ReadCorrection(Optional("Execute automatic RT correction for alignment") == "True");
        return u;
    }

    // ---- RT correction for alignment

    const string CorrectionSummary = "automatic_alignment_rt_correction_summary.tsv", CorrectionAnchors = "automatic_alignment_rt_correction_anchors.tsv";

    static List<Dictionary<string, string>> Table(string path) {
        var lines = File.ReadAllLines(path); var head = lines[0].Split('\t');
        return lines.Skip(1).Where(x => x.Length > 0).Select(x => {
            var f = x.Split('\t'); var d = new Dictionary<string, string>();
            for (int i = 0; i < head.Length; i++) d[head[i]] = i < f.Length ? f[i] : "";
            return d;
        }).ToList();
    }

    void ReadCorrection(bool requested) {
        int n = Files.Length;
        Correct = new Func<double, double>[n]; Restore = new Func<double, double>[n];
        var path = Path.Combine(Folder, CorrectionSummary);
        // Without its record a correction cannot be undone: every time in the tables would be read on the wrong axis.
        Refusal.Unless(File.Exists(path) || !requested, "the run corrected retention times and " + CorrectionSummary + " is missing");
        if (!File.Exists(path)) return;
        var summary = Table(path); var order = new int[n];
        Refusal.Unless(summary.Count == n, CorrectionSummary + " has " + summary.Count + " files, the alignment " + n);
        var anchors = Table(Path.Combine(Folder, CorrectionAnchors)).Where(x => x["Used"] == "True").GroupBy(x => int.Parse(x["File ID"], Inv)).ToDictionary(g => g.Key, g => g.ToList());
        var maps = new Dictionary<int, (Func<double, double> Correct, Func<double, double> Restore)>();
        foreach (var x in summary) {
            int f = int.Parse(x["File ID"], Inv);
            Refusal.Unless(f >= 0 && f < n && x["File name"] == Files[f], CorrectionSummary + " names the files in another order");
            order[f] = int.Parse(x["Analytical order"], Inv);
            var source = x["Model source"];
            if (source == "DetectedAnchors" || source == "Reference") {
                Refusal.Unless(anchors.ContainsKey(f), "no used anchor is recorded for " + Files[f]);
                maps[f] = Piecewise(anchors[f].Select(q => (Number(q["Original RT (min)"]), Number(q["Reference RT (min)"]), Number(q["Quality score"]))));
            }
            else Refusal.Unless(source == "NearestBlank" || source == "InterpolatedBlank" || source == "Uncorrected", "unknown source of an RT correction: " + source);
        }
        foreach (var x in summary.Where(x => x["Model source"] == "NearestBlank" || x["Model source"] == "InterpolatedBlank")) {
            int f = int.Parse(x["File ID"], Inv);
            var from = Regex.Matches(x["Note"], @"\d+").Cast<Match>().Select(q => int.Parse(q.Value, Inv)).ToArray();
            Refusal.Unless((from.Length == 1 || from.Length == 2) && from.All(maps.ContainsKey), "the RT correction of " + Files[f] + " cannot be read from its note");
            if (from.Length == 1) { maps[f] = maps[from[0]]; continue; }
            var l = maps[from[0]]; var r = maps[from[1]];
            double span = order[from[1]] - order[from[0]], w = span == 0 ? .5 : (order[f] - order[from[0]]) / span;
            w = Math.Max(0, Math.Min(1, w));
            Func<double, double> c = v => l.Correct(v) * (1 - w) + r.Correct(v) * w;
            maps[f] = (c, v => Bisect(c, v));
        }
        foreach (var p in maps) { Correct[p.Key] = p.Value.Correct; Restore[p.Key] = p.Value.Restore; }
    }

    static double Bisect(Func<double, double> c, double v) {
        double m = 1, lo = v - m, hi = v + m;
        for (int i = 0; i < 24 && c(lo) > v; i++) { m *= 2; lo = v - m; }
        m = 1;
        for (int i = 0; i < 24 && c(hi) < v; i++) { m *= 2; hi = v + m; }
        for (int i = 0; i < 80; i++) { var q = (lo + hi) / 2; if (c(q) < v) lo = q; else hi = q; }
        return (lo + hi) / 2;
    }

    static (Func<double, double>, Func<double, double>) Piecewise(IEnumerable<(double Own, double Reference, double Quality)> points) {
        var p = points.OrderBy(x => x.Own).GroupBy(x => x.Own).Select(g => g.OrderByDescending(x => x.Quality).First()).ToArray();
        var o = p.Select(x => x.Own).ToArray(); var c = p.Select(x => x.Reference).ToArray();
        return (v => Interpolate(v, o, c), v => Interpolate(v, c, o));
    }

    static double Interpolate(double v, double[] x, double[] y) {
        int n = x.Length - 1;
        if (v <= x[0]) return v + y[0] - x[0];
        if (v >= x[n]) return v + y[n] - x[n];
        int lo = 0, hi = n;
        while (hi - lo > 1) { int m = lo + (hi - lo) / 2; if (x[m] <= v) lo = m; else hi = m; }
        return y[lo] + (v - x[lo]) / (x[hi] - x[lo]) * (y[hi] - y[lo]);
    }

    // ---- _PeakProperties.arf

    /// <summary>The cells of every row. The file holds arrays of rows, each row an array of AlignmentChromPeakFeature.</summary>
    public void ReadRows() {
        Rows = new List<Row>(); int n = Files.Length; var left = new double[n]; var right = new double[n]; var heights = new List<double>();
        using (var sha = SHA256.Create())
        using (var fs = new FileStream(Properties, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 1 << 20, FileOptions.SequentialScan)) {
            int Read(byte[] b, int k) { int got = Bytes.Fill(fs, b, k); sha.TransformBlock(b, 0, got, null, 0); return got; }
            for (byte[] chunk; (chunk = MessagePackReader.NextChunk(Read)) != null;) {
                var r = new MessagePackReader(chunk, chunk.Length);
                int rows = r.ArrayHeader();
                r.Position = 5; // the program always leaves five bytes for this header, whatever its form
                for (; rows > 0; rows--) {
                    Refusal.Unless(r.ArrayHeader() == n, "row " + Rows.Count + " of the peak properties has not one cell per file");
                    var x = new Row { Peak = new int[n], Height = new double[n], Time = new double[n], Mass = new float[n], Noise = new float[n] };
                    for (int c = 0; c < n; c++) ReadCell(r, x, c, left, right);
                    Describe(x, left, right, heights); Rows.Add(x);
                }
            }
            sha.TransformFinalBlock(new byte[0], 0, 0); PropertiesSha256 = Bytes.Hex(sha.Hash);
        }
    }

    // The keys of AlignmentChromPeakFeature that are needed (MsdialCore/DataObj/AlignmentChromPeakFeature.cs).
    const int FileId = 0, PeakId = 3, TimeLeft = 14, TimeTop = 15, TimeRight = 16, HeightTop = 18, Mass = 22, PeakShape = 37;
    const int EstimatedNoise = 0; // the first key of ChromatogramPeakShape

    static void ReadCell(MessagePackReader r, Row x, int c, double[] left, double[] right) {
        int keys = r.ArrayHeader(), file = -1;
        for (int k = 0; k < keys; k++) {
            switch (k) {
                case FileId: file = r.Int32(); break;
                case PeakId: x.Peak[c] = r.Int32(); break;
                case TimeLeft: left[c] = Time(r); break;
                case TimeTop: x.Time[c] = Time(r); break;
                case TimeRight: right[c] = Time(r); break;
                case HeightTop: x.Height[c] = r.Double(); break;
                case Mass: x.Mass[c] = (float)r.Double(); break;
                case PeakShape:
                    if (r.TryNil()) break;
                    for (int j = 0, m = r.ArrayHeader(); j < m; j++) if (j == EstimatedNoise) x.Noise[c] = r.Single(); else r.Skip();
                    break;
                default: r.Skip(); break;
            }
        }
        Refusal.Unless(file == c, "file ID " + file + " at cell " + c + " of the peak properties");
    }

    /// <summary>The retention time of a ChromXs: [RT, RI, drift time, m/z, main type], where RT is a union [kind, [value, type, unit]].</summary>
    static double Time(MessagePackReader r) {
        if (r.TryNil()) return double.NaN;
        double v = double.NaN;
        for (int k = 0, n = r.ArrayHeader(); k < n; k++) {
            if (k > 0) { r.Skip(); continue; }
            if (r.TryNil()) continue;
            r.ArrayHeader(); r.Skip();
            for (int j = 0, m = r.ArrayHeader(); j < m; j++) if (j == 0) v = r.Double(); else r.Skip();
        }
        return v;
    }

    /// <summary>Centre, width and stored range of the row, as GapFiller and the alignment's chromatogram export take them.</summary>
    static void Describe(Row x, double[] left, double[] right, List<double> heights) {
        double min = double.MaxValue, max = double.MinValue, sum = 0, widths = 0, widest = 0; int n = 0;
        heights.Clear();
        for (int f = 0; f < x.Peak.Length; f++) {
            if (x.Peak[f] < 0) continue;
            double t = x.Time[f], w = right[f] - left[f];
            min = Math.Min(min, t); max = Math.Max(max, t); sum += t; widths += w; widest = Math.Max(widest, w); n++;
            heights.Add(x.Height[f]);
        }
        if (n == 0) return;
        x.Centre = sum / n; x.Width = widest; x.From = min - widths / n * 1.5; x.To = max + widths / n * 1.5;
        if (x.To - x.From > 5) { x.From = x.Centre - 2.5; x.To = x.Centre + 2.5; }
        heights.Sort();
        x.FirstDetected = min; x.LastDetected = max; x.MedianDetected = (heights[(n - 1) / 2] + heights[n / 2]) / 2;
    }
}

static class Bytes
{
    /// <summary>Reads n bytes, fewer only at the end of the stream; the number read.</summary>
    public static int Fill(Stream s, byte[] b, int n) { int k = 0; while (k < n) { int r = s.Read(b, k, n - k); if (r <= 0) break; k += r; } return k; }
    public static string Hex(byte[] b) => string.Concat(b.Select(x => x.ToString("x2")));
}

/// <summary>The aligned chromatograms (.EIC.aef, CSS1): the number of rows, a pointer to each, then per row 21 bytes and, per file,
/// 20 bytes (file ID, number of points, top, left, right) and the points as pairs of float (time, smoothed height).</summary>
sealed class ChromatogramFile : IDisposable
{
    public sealed class Eic { public float[] Time, Height; }

    readonly FileStream fs; readonly long[] start; readonly int files;
    public int Rows => start.Length;

    public ChromatogramFile(string path, int files, bool sequential) {
        this.files = files;
        fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 1 << 20, sequential ? FileOptions.SequentialScan : FileOptions.RandomAccess);
        var head = new byte[14];
        Refusal.Unless(Bytes.Fill(fs, head, 14) == 14 && Encoding.ASCII.GetString(head, 0, 10).TrimEnd('\0', ' ') == "CSS1", "the chromatogram file is not of version CSS1");
        int n = BitConverter.ToInt32(head, 10); var b = new byte[8L * n];
        Refusal.Unless(Bytes.Fill(fs, b, b.Length) == b.Length, "the chromatogram file is cut off");
        start = new long[n]; Buffer.BlockCopy(b, 0, start, 0, b.Length);
        for (int i = 0; i < n; i++) Refusal.Unless(start[i] == (i == 0 ? 14 + 8L * n : start[i]) && Length(i) >= 21, "the rows of the chromatogram file do not follow one another");
    }

    long Length(int i) => (i + 1 < start.Length ? start[i + 1] : fs.Length) - start[i];

    /// <summary>The end of the block that starts at row from: at most 256 rows and, beyond the first, 128 MB.</summary>
    public int Block(int from) {
        if (from >= start.Length) return from;
        int to = from + 1; long size = Length(from);
        while (to < start.Length && to - from < 256 && size + Length(to) <= 1L << 27) size += Length(to++);
        return to;
    }

    /// <summary>The bytes of rows[from..to), read in one piece.</summary>
    public byte[] Read(int from, int to) {
        long length = start[to - 1] + Length(to - 1) - start[from];
        var b = new byte[length];
        if (fs.Position != start[from]) fs.Seek(start[from], SeekOrigin.Begin);
        Refusal.Unless(Bytes.Fill(fs, b, checked((int)length)) == length, "the chromatogram file is cut off");
        return b;
    }

    /// <summary>The chromatograms of row i from the bytes of Read(from, ...).</summary>
    public Eic[] Parse(byte[] b, int from, int i) {
        int p = checked((int)(start[i] - start[from])), end = checked((int)(p + Length(i)));
        Refusal.Unless(BitConverter.ToInt32(b, p + 17) == files, "row " + i + " of the chromatogram file has not one chromatogram per file");
        p += 21; var r = new Eic[files];
        for (int f = 0; f < files; f++) {
            Refusal.Unless(p + 20 <= end && BitConverter.ToInt32(b, p) == f, "row " + i + " of the chromatogram file: file " + f + " is missing");
            int n = BitConverter.ToInt32(b, p + 4); p += 20;
            Refusal.Unless(n >= 0 && p + 8L * n <= end, "row " + i + " of the chromatogram file is cut off");
            var e = new Eic { Time = new float[n], Height = new float[n] };
            for (int k = 0; k < n; k++, p += 8) { e.Time[k] = BitConverter.ToSingle(b, p); e.Height[k] = BitConverter.ToSingle(b, p + 4); }
            r[f] = e;
        }
        Refusal.Unless(p == end, "row " + i + " of the chromatogram file is longer than its points");
        return r;
    }

    /// <summary>What stands before the first row, for the check sum.</summary>
    public byte[] Head() { var b = new byte[14 + 8L * start.Length]; fs.Seek(0, SeekOrigin.Begin); Bytes.Fill(fs, b, b.Length); return b; }
    public void Dispose() => fs.Dispose();
}
