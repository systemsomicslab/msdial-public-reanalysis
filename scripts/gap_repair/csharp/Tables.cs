using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading.Tasks;

/// <summary>
/// Writes corrected copies of the tables of one unit into another folder. The originals are only read. Every old height
/// is compared with the peak properties first, and a table that does not agree is refused. Text is read one byte to one
/// character, so whatever is not changed stays the same byte for byte.
/// </summary>
sealed class Tables
{
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    static readonly Encoding Raw = Encoding.GetEncoding(28591);
    public const string CorrectedList = "gap_filled_zeros_corrected.tsv", UndecidedList = "gap_filled_zeros_undecided.tsv";

    readonly Unit unit; readonly Dictionary<int, Cell[]> fixes; readonly string destination, tool; readonly int files;
    readonly string[] names; // the file names as they stand in a table read one byte to one character
    /// <summary>Old values of gap-filled cells, and old class values, that the formulas used for the new ones do not give.</summary>
    public long TimesNotReproduced, SignalToNoiseNotReproduced, ClassValuesNotReproduced;

    public Tables(Unit unit, Dictionary<int, Cell[]> fixes, string destination, string tool) {
        this.unit = unit; this.fixes = fixes; this.destination = destination; this.tool = tool; files = unit.Files.Length;
        names = unit.Files.Select(x => Raw.GetString(Encoding.UTF8.GetBytes(x))).ToArray();
    }

    sealed class Lines : IDisposable
    {
        readonly StreamReader r; readonly StringBuilder b = new StringBuilder(); readonly char[] buffer = new char[1 << 20]; int p, n;
        public Lines(string path) { r = new StreamReader(new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 1 << 22, FileOptions.SequentialScan), Raw, false, 1 << 20); }
        /// <summary>The next line with its line end, or null.</summary>
        public string Next() {
            b.Clear();
            while (true) {
                if (p == n) { n = r.Read(buffer, 0, buffer.Length); p = 0; if (n == 0) return b.Length > 0 ? b.ToString() : null; }
                int e = Array.IndexOf(buffer, '\n', p, n - p);
                if (e >= 0) { b.Append(buffer, p, e - p + 1); p = e + 1; return b.ToString(); }
                b.Append(buffer, p, n - p); p = n;
            }
        }
        public void Dispose() => r.Dispose();
    }

    static string[] Split(string line, out string end) {
        end = line.EndsWith("\r\n") ? "\r\n" : line.EndsWith("\n") ? "\n" : "";
        return line.Substring(0, line.Length - end.Length).Split('\t');
    }

    StreamWriter Create(string name, Encoding encoding) => new StreamWriter(new FileStream(Path.Combine(destination, name), FileMode.CreateNew, FileAccess.Write, FileShare.Read, 1 << 22), encoding, 1 << 20);
    StreamWriter Copy(string source) => Create(Path.GetFileName(source), Raw);

    static string Time(double v) => Math.Round(v, 3).ToString(Inv);
    static string SignalToNoise(double height, float noise) => Math.Round((double)((float)height / noise), 1).ToString(Inv);
    static string Full(double v) => (double.IsNaN(v) ? 0d : v).ToString(Inv);
    static double Mean(double[] x) { double s = 0; foreach (var v in x) s += v; return s / x.Length; }
    static double Deviation(double[] x) { double m = Mean(x), s = 0; foreach (var v in x) s += Math.Pow(v - m, 2); return Math.Sqrt(s / (x.Length - 1)); }

    public void Write(List<Cell> undecided, int threads) {
        try {
            Parallel.Invoke(new ParallelOptions { MaxDegreeOfParallelism = threads },
                () => WriteQa(), () => WriteMzTab(undecided.Count(c => c.Old < 0.5), undecided.Count(c => c.Old >= 0.5)), () => WriteHeights(unit.HeightTable), () => WriteHeights(unit.AlignmentTable), () => WriteLists(undecided));
        }
        catch (AggregateException e) { var all = e.Flatten().InnerExceptions; throw all.FirstOrDefault(x => x is Refusal) ?? all[0]; }
    }

    void WriteLists(List<Cell> undecided) {
        var utf8 = new UTF8Encoding(false);
        using (var w = Create(CorrectedList, utf8)) {
            w.WriteLine("Alignment ID\tFile\tHeight before\tHeight after\tRT before (min)\tRT after (min)\tArea after\tTop is already a detected peak of row\tDistance to the RT range of the row's detected peaks (min)");
            foreach (var row in fixes.OrderBy(x => x.Key)) foreach (var c in row.Value)
                w.WriteLine(string.Join("\t", c.Row, unit.Files[c.File], Repair.Whole(c.Old), Repair.Whole(c.New), Time(unit.Rows[c.Row].Time[c.File]), Time(c.Time),
                    c.Area.ToString("0.###", Inv), c.OtherRow < 0 ? "" : c.OtherRow.ToString(Inv), Time(c.Outside)));
        }
        using (var w = Create(UndecidedList, utf8)) {
            w.WriteLine("Alignment ID\tFile\tHeight (kept)\tEstimated height\tEstimated RT (min)\tReason");
            foreach (var c in undecided) w.WriteLine(string.Join("\t", c.Row, unit.Files[c.File], Repair.Whole(c.Old), Repair.Whole(c.New), Time(c.Time), c.Why));
        }
    }

    void WriteHeights(string source) {
        string name = Path.GetExtension(source) == ".mdalign" ? "the .mdalign table" : "the height table";
        using (var r = new Lines(source)) using (var w = Copy(source)) {
            int first = -1;
            for (int k = 0; k < 5; k++) { // class, file type, injection order, batch, column names
                var l = r.Next(); Refusal.Unless(l != null, name + " has no header"); w.Write(l); var q = Split(l, out _);
                if (k == 0) first = Array.IndexOf(q, "Class") + 1;
                if (k == 4) Refusal.Unless(first > 0 && q.Length == first + files && q.Skip(first).SequenceEqual(names), name + " has other files or another order of files than the alignment");
            }
            for (int i = 0; i < unit.Rows.Count; i++) {
                var l = r.Next(); Refusal.Unless(l != null, name + " has fewer rows than the alignment");
                var q = Split(l, out var end); var heights = unit.Rows[i].Height;
                Refusal.Unless(q.Length == first + files && q[0] == i.ToString(Inv), "row " + i + " of " + name + " is not that of the alignment");
                for (int f = 0; f < files; f++) Refusal.Unless(q[first + f] == Repair.Whole(heights[f]), "a height in row " + i + " of " + name + " is not that of the peak properties");
                if (!fixes.TryGetValue(i, out var fix)) { w.Write(l); continue; }
                foreach (var c in fix) q[first + c.File] = Repair.Whole(c.New);
                w.Write(string.Join("\t", q)); w.Write(end);
            }
            Refusal.Unless(r.Next() == null, name + " has more rows than the alignment");
        }
    }

    void WriteQa() {
        const string name = "the QA table";
        using (var r = new Lines(unit.QaTable)) using (var w = Copy(unit.QaTable)) {
            var head = r.Next(); Refusal.Unless(head != null, name + " is empty"); w.Write(head);
            var columns = Split(head, out _); int h = Array.IndexOf(columns, "Height"), t = Array.IndexOf(columns, "RT"), s = Array.IndexOf(columns, "SN"), file = Array.IndexOf(columns, "File");
            Refusal.Unless(h > 0 && t > 0 && s > 0 && file > 0, name + " has not the columns File, Height, RT and SN");
            for (int i = 0; i < unit.Rows.Count; i++) {
                var row = unit.Rows[i]; int next = 0; fixes.TryGetValue(i, out var fix);
                for (int f = 0; f < files; f++) {
                    var l = r.Next(); Refusal.Unless(l != null, name + " has fewer lines than the alignment has cells");
                    var q = Split(l, out var end);
                    Refusal.Unless(q.Length == columns.Length && q[0] == i.ToString(Inv) && q[file] == names[f] && q[h] == Repair.Whole(row.Height[f]), "the line of row " + i + ", file " + (f + 1) + " of " + name + " is not that of the peak properties");
                    if (row.Peak[f] < 0) { if (q[t] != Time(row.Time[f])) TimesNotReproduced++; if (q[s] != SignalToNoise(row.Height[f], row.Noise[f])) SignalToNoiseNotReproduced++; }
                    if (fix == null || next == fix.Length || fix[next].File != f) { w.Write(l); continue; }
                    var c = fix[next++]; q[h] = Repair.Whole(c.New); q[t] = Time(c.Time); q[s] = SignalToNoise(c.New, row.Noise[f]);
                    w.Write(string.Join("\t", q)); w.Write(end);
                }
            }
            Refusal.Unless(r.Next() == null, name + " has more lines than the alignment has cells");
        }
    }

    static string Between(string key, string before, string after) => key.StartsWith(before, StringComparison.Ordinal) && key.EndsWith(after, StringComparison.Ordinal) ? key.Substring(before.Length, key.Length - before.Length - after.Length) : null;

    void WriteMzTab(int undecidedZeros, int undecidedValues) {
        const string name = "the mzTab"; long features = 0, summaries = 0; int software = 0; bool told = false;
        var assays = new Dictionary<int, string>(); var members = new SortedDictionary<int, int[]>();
        int[] inFeature = null, inSummary = null, means = null, deviations = null; int[][] groups = null; int featureId = -1, summaryId = -1;
        using (var r = new Lines(unit.MzTab)) using (var w = Copy(unit.MzTab)) for (string l; (l = r.Next()) != null;) {
            bool isSoftware = l.StartsWith("MTD\tsoftware[", StringComparison.Ordinal);
            if (software > 0 && !told && !isSoftware) { // after the last program named: this one, in the order of use
                Split(l, out var end); long n = fixes.Sum(x => (long)x.Value.Length); string key = "MTD\tsoftware[" + (software + 1) + "]";
                w.Write(key + "\t[, , " + tool.Split(' ')[0] + ", " + tool.Split(' ')[1] + "]" + end);
                w.Write(key + "-setting[1]\tAbundances corrected after the run: " + n + " gap-filled cells stored as 0 were filled again from the stored chromatograms with the former peak rule of MS-DIAL; class means and variations follow" + end);
                w.Write(key + "-setting[2]\tGap-filled cells that could not be decided and keep the stored value: " + undecidedZeros + " stored as 0, " + undecidedValues + " with a value" + end);
                told = true;
            }
            if (l.StartsWith("MTD\t", StringComparison.Ordinal)) {
                w.Write(l); var m = Split(l, out _); if (m.Length < 3) continue; string part;
                if (isSoftware) software = Math.Max(software, int.Parse(m[1].Substring(9, m[1].IndexOf(']') - 9), Inv));
                else if ((part = Between(m[1], "study_variable[", "]-assay_refs")) != null) members[int.Parse(part, Inv)] = m[2].Split('|').Select(x => int.Parse(Between(x.Trim(), "assay[", "]"), Inv) - 1).OrderBy(x => x).ToArray();
                else if ((part = Between(m[1], "assay[", "]")) != null && part.All(char.IsDigit)) assays[int.Parse(part, Inv)] = m[2];
                continue;
            }
            if (l.StartsWith("SMH\t", StringComparison.Ordinal) || l.StartsWith("SFH\t", StringComparison.Ordinal)) {
                w.Write(l); var columns = Split(l, out _); var at = new int[files];
                for (int f = 0; f < files; f++) {
                    at[f] = Array.IndexOf(columns, "abundance_assay[" + (f + 1) + "]");
                    Refusal.Unless(at[f] > 0 && assays.TryGetValue(f + 1, out var a) && a == names[f], "assay " + (f + 1) + " of " + name + " is not file " + (f + 1) + " of the alignment");
                }
                if (l[1] == 'F') { inFeature = at; featureId = Array.IndexOf(columns, "SMF_ID"); continue; }
                inSummary = at; summaryId = Array.IndexOf(columns, "SML_ID"); groups = members.Values.ToArray();
                means = members.Keys.Select(k => Array.IndexOf(columns, "abundance_study_variable[" + k + "]")).ToArray();
                deviations = members.Keys.Select(k => Array.IndexOf(columns, "abundance_variation_study_variable[" + k + "]")).ToArray();
                Refusal.Unless(summaryId > 0 && means.All(k => k > 0) && deviations.All(k => k > 0), name + " lacks a column of a study variable");
                continue;
            }
            bool feature = l.StartsWith("SMF\t", StringComparison.Ordinal), summary = l.StartsWith("SML\t", StringComparison.Ordinal);
            if (!feature && !summary) { w.Write(l); continue; }
            var where = feature ? inFeature : inSummary; Refusal.Unless(where != null && (feature ? featureId : summaryId) > 0, name + " has rows without their header");
            var q = Split(l, out var lineEnd); int i = int.Parse(q[feature ? featureId : summaryId], Inv);
            Refusal.Unless(i >= 0 && i < unit.Rows.Count, name + " has a row the alignment has not"); var row = unit.Rows[i];
            for (int f = 0; f < files; f++) Refusal.Unless(q[where[f]] == Repair.Whole(row.Height[f]), "an abundance in row " + i + " of " + name + " is not that of the peak properties");
            if (feature) features++; else summaries++;
            double[] Group(double[] x, int g) => groups[g].Select(k => x[k]).ToArray();
            if (summary) for (int g = 0; g < groups.Length; g++) { var x = Group(row.Height, g); if (q[means[g]] != Full(Mean(x)) || q[deviations[g]] != Full(Deviation(x))) ClassValuesNotReproduced++; }
            if (!fixes.TryGetValue(i, out var fix)) { w.Write(l); continue; }
            foreach (var c in fix) q[where[c.File]] = Repair.Whole(c.New);
            if (summary) {
                var heights = (double[])row.Height.Clone(); foreach (var c in fix) heights[c.File] = c.New;
                for (int g = 0; g < groups.Length; g++) if (groups[g].Any(k => heights[k] != row.Height[k])) { var x = Group(heights, g); q[means[g]] = Full(Mean(x)); q[deviations[g]] = Full(Deviation(x)); }
            }
            w.Write(string.Join("\t", q)); w.Write(lineEnd);
        }
        Refusal.Unless(told, name + " names no software");
        Refusal.Unless(features == unit.Rows.Count && summaries == unit.Rows.Count, name + " has " + summaries + " summary and " + features + " feature rows, the alignment " + unit.Rows.Count);
    }
}
