using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

/// <summary>
/// GapRepair.exe &lt;output folder of a unit&gt; &lt;existing folder for the results&gt; &lt;threads&gt; &lt;"name version" of the tool&gt; [end-with-input]
/// Writes the corrected tables and two lists into the folder and one line of JSON with the counts to the standard output.
/// Exit codes: 0 done, 3 the unit is refused (nothing in it is wrong for the reader, but it does not fit together), 1 any other error.
/// Started by scripts/repair-gap-filled-zeros.py, which gives the folder its final name.
/// </summary>
static class Program
{
    [DllImport("kernel32.dll")] static extern bool SetPriorityClass(IntPtr process, uint priority);
    [DllImport("ntdll.dll")] static extern int NtSetInformationProcess(IntPtr process, int kind, ref int value, int size);
    const uint IdlePriority = 0x40; const int IoPriority = 33;

    /// <summary>The lowest priority for processor and disk. Not the background mode of Windows (0x00100000), which sets both
    /// but also holds the process to 32 MB of memory: a large unit then does little but page.</summary>
    static bool GiveWay() {
        var me = Process.GetCurrentProcess().Handle; int veryLow = 0;
        return SetPriorityClass(me, IdlePriority) & NtSetInformationProcess(me, IoPriority, ref veryLow, sizeof(int)) == 0;
    }

    static int Main(string[] a) {
        CultureInfo.DefaultThreadCurrentCulture = CultureInfo.CurrentCulture = CultureInfo.InvariantCulture;
        Console.OutputEncoding = new UTF8Encoding(false);
        try {
            string output = Path.GetFullPath(a[0]), destination = Path.GetFullPath(a[1]); int threads = Math.Max(1, Math.Min(4, int.Parse(a[2]))); string tool = a[3];
            bool gaveWay = GiveWay();
            if (a.Length > 4 && a[4] == "end-with-input") // the input is a pipe of the script: it ends when the script does, however that happens
                new Thread(() => { while (Console.OpenStandardInput().ReadByte() >= 0) { } Environment.Exit(4); }) { IsBackground = true }.Start();
            var clock = Stopwatch.StartNew(); double at = 0; var seconds = new Dictionary<string, object>();
            void Lap(string step) { double t = clock.Elapsed.TotalSeconds; seconds[step] = Math.Round(t - at, 1); at = t; }
            var unit = Unit.Open(output); unit.ReadRows(); Lap("read_cells");
            var repair = new Repair(unit, threads); repair.Run(); Lap("decide");
            var tables = new Tables(unit, repair.Corrected, destination, tool); tables.Write(repair.Undecided, threads); Lap("write_tables");
            var all = repair.Corrected.Values.SelectMany(x => x).ToList(); var zeros = repair.Undecided.Where(c => c.Old < 0.5).ToList();
            var result = new Dictionary<string, object> {
                ["rows"] = unit.Rows.Count, ["files"] = unit.Files.Length, ["minimum_peak_height"] = unit.MinimumPeakHeight,
                ["gap_filled_cells"] = repair.GapCells, ["gap_filled_cells_stored_as_0"] = repair.ZeroCells, ["rows_corrected"] = repair.Corrected.Count,
                ["corrected"] = Sizes(unit, all, true), ["undecided_zeros"] = Sizes(unit, zeros, false),
                ["undecided_cells_with_a_value"] = repair.Undecided.Count - zeros.Count,
                ["undecided_reasons"] = repair.Undecided.GroupBy(c => c.Why).OrderByDescending(g => g.Count()).ToDictionary(g => g.Key, g => (object)g.Count()),
                ["old_values_not_reproduced"] = new Dictionary<string, object> { ["qa_rt"] = tables.TimesNotReproduced, ["qa_sn"] = tables.SignalToNoiseNotReproduced, ["mztab_class_values"] = tables.ClassValuesNotReproduced },
                ["sha256"] = new Dictionary<string, object> { [Path.GetFileName(unit.Chromatograms)] = repair.ChromatogramsSha256, [Path.GetFileName(unit.Properties)] = unit.PropertiesSha256 },
                ["lowest_priority"] = gaveWay, ["seconds"] = seconds, ["peak_memory_mb"] = Process.GetCurrentProcess().PeakWorkingSet64 >> 20,
            };
            Console.WriteLine(new JavaScriptSerializer { MaxJsonLength = int.MaxValue }.Serialize(result));
            return 0;
        }
        catch (Refusal e) { Console.Error.WriteLine("refused: " + e.Message); return 3; }
        catch (Exception e) { Console.Error.WriteLine(e.GetType().Name + ": " + e.Message); return 1; }
    }

    /// <summary>Counts by the size of the value: against the minimum peak height, and against the median of the row's detected peaks.</summary>
    static Dictionary<string, object> Sizes(Unit unit, List<Cell> cells, bool located) {
        double floor = unit.MinimumPeakHeight; Func<Cell, double> ratio = c => c.New / unit.Rows[c.Row].MedianDetected;
        var sizes = new List<(string Name, Func<Cell, bool> In)> { ("cells", c => true) };
        if (floor > 0) { sizes.Add(("at_or_above_minimum_peak_height", c => c.New >= floor)); sizes.Add(("from_a_tenth_of_minimum_peak_height", c => c.New >= floor / 10 && c.New < floor)); }
        sizes.Add(("at_least_half_of_the_rows_detected_median", c => ratio(c) >= .5)); sizes.Add(("from_a_tenth_of_the_rows_detected_median", c => ratio(c) >= .1 && ratio(c) < .5));
        var r = new Dictionary<string, object>();
        foreach (var s in sizes) {
            var x = cells.Where(s.In).ToList();
            if (!located) { r[s.Name] = x.Count; continue; }
            r[s.Name] = new Dictionary<string, object> { ["cells"] = x.Count, ["top_is_a_detected_peak_of_another_row"] = x.Count(c => c.OtherRow >= 0), ["more_than_0.02_min_outside_the_detected_range"] = x.Count(c => c.Outside > 0.02) };
        }
        return r;
    }
}
