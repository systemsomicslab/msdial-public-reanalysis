using System;

/// <summary>
/// Repeats the LC-MS gap filler of MS-DIAL 5 on one stored chromatogram of the alignment (.EIC.aef).
/// The stored chromatogram is smoothed over the row's own range; the gap filler smoothed the raw points over the
/// window of the cell. So the smoothing is undone, the points are smoothed again over the window, and the peak is
/// chosen by a rule. One instance is used by one thread at a time.
/// </summary>
sealed class GapFill
{
    /// <summary>What a rule gives for one cell. Certain: every point that decides it is stored in the file.</summary>
    public struct Result { public double Height, Time, Area; public bool Certain; }

    public enum Rule
    {
        /// <summary>MS-DIAL 5 since PR #657: every point of a flat stretch passes as a peak top.</summary>
        FlatPasses,
        /// <summary>The former rule, and that of the repaired program: a top falls on at least one side.</summary>
        MustFall,
        /// <summary>MustFall, with values that differ by less than the rounding of the stored numbers taken as equal.</summary>
        MustFallBeyondRounding,
    }

    double[] raw = new double[256], factor = new double[256 * 16], work = new double[256];
    bool[] zero = new bool[256];
    int[] index = new int[256], first = new int[256], offset = new int[257];
    double[] smoothed = new double[256];
    bool[] known = new bool[256];

    void Need(int n) {
        if (raw.Length >= n) return;
        int m = n * 2;
        raw = new double[m]; work = new double[m]; zero = new bool[m]; index = new int[m]; first = new int[m]; offset = new int[m + 1];
    }

    /// <summary>
    /// The stored y is the raw x smoothed with a triangle over time, y_i = sum K_ij x_j / sum K_ij. K is positive
    /// definite, so x = K^-1 (D y), solved by a skyline Cholesky decomposition. Where y is 0, every x under its
    /// triangle is 0.
    /// </summary>
    public void Desmooth(float[] t, float[] y, int level) {
        int n = t.Length;
        Need(n);
        if (n == 0) return;
        if (n == 1) { raw[0] = y[0]; return; }
        double step = ((double)t[n - 1] - t[0]) / (n - 1), d = level + 1, width = step * d;
        // A point on the very edge of the triangle has no weight, or one too small to tell from rounding.
        double inside = width * (1 - 1e-3);
        Array.Clear(zero, 0, n);
        for (int i = 0; i < n; i++) {
            if (y[i] != 0f) continue;
            for (int j = i; j >= 0 && t[i] - (double)t[j] < inside; j--) zero[j] = true;
            for (int j = i + 1; j < n && t[j] - (double)t[i] < inside; j++) zero[j] = true;
        }
        int m = 0;
        for (int i = 0; i < n; i++) { raw[i] = 0; if (!zero[i]) index[m++] = i; }
        if (m == 0) return;
        int size = 0;
        for (int r = 0; r < m; r++) {
            int c = r;
            while (c > 0 && t[index[r]] - (double)t[index[c - 1]] < width) c--;
            first[r] = c; offset[r] = size - c; size += r - c + 1;
        }
        if (factor.Length < size) factor = new double[size * 2];
        var a = factor;
        for (int r = 0; r < m; r++) {
            int i = index[r];
            double sum = 0;
            for (int j = i; j >= 0; j--) { double f = d - (t[i] - (double)t[j]) / step; if (f <= 0) break; sum += f; }
            for (int j = i + 1; j < n; j++) { double f = d - (t[j] - (double)t[i]) / step; if (f <= 0) break; sum += f; }
            double b = sum * y[i];
            for (int c = first[r]; c <= r; c++) {
                double v = d - (t[i] - (double)t[index[c]]) / step;
                for (int k = Math.Max(first[r], first[c]); k < c; k++) v -= a[offset[r] + k] * a[offset[c] + k];
                a[offset[r] + c] = c < r ? v / a[offset[c] + c] : Math.Sqrt(Math.Max(v, 1e-9));
            }
            for (int k = first[r]; k < r; k++) b -= a[offset[r] + k] * work[k];
            work[r] = b / a[offset[r] + r];
        }
        for (int r = m - 1; r >= 0; r--) {
            double v = work[r] / a[offset[r] + r];
            work[r] = v;
            for (int k = first[r]; k < r; k++) work[k] -= a[offset[r] + k] * v;
        }
        // Rounding leaves small errors of both signs. They cancel when the points are smoothed again, so they stay.
        for (int r = 0; r < m; r++) raw[index[r]] = work[r];
    }

    /// <summary>
    /// Smooths the raw points over scans[from..to), the window of the gap filler. stored is the index in scans of the
    /// first stored point and count their number; a smoothed value is known when every point under its triangle is stored.
    /// </summary>
    public void Resmooth(float[] scans, int from, int to, int stored, int count, int level) {
        int n = to - from;
        if (smoothed.Length < n) { smoothed = new double[n * 2]; known = new bool[n * 2]; }
        if (n == 0) return;
        if (n == 1) { int q = from - stored; bool k = q >= 0 && q < count; smoothed[0] = k ? raw[q] : 0; known[0] = k; return; }
        double step = ((double)scans[to - 1] - scans[from]) / (n - 1), d = level + 1, width = step * d;
        int low = from;
        for (int i = from; i < to; i++) {
            double t = scans[i], x = 0, sum = 0;
            bool ok = true;
            while (low < to && scans[low] <= t - width) low++;
            for (int k = low; k < to; k++) {
                if (scans[k] >= t + width) break;
                double f = d - Math.Abs(t - scans[k]) / step;
                sum += f;
                int q = k - stored;
                if (q >= 0 && q < count) x += raw[q] * f; else ok = false;
            }
            smoothed[i - from] = Math.Max(0, x / sum);
            known[i - from] = ok;
        }
    }

    static bool Up(double a, double b) => a <= b + 1e-4 * Math.Max(a, b) + 1e-3;

    static bool IsTop(double[] v, int i, Rule rule) {
        switch (rule) {
            case Rule.FlatPasses:
                return v[i - 1] <= v[i] && v[i] >= v[i + 1] && (v[i - 2] <= v[i - 1] || v[i + 1] >= v[i + 2]);
            case Rule.MustFall:
                return (v[i - 2] <= v[i - 1] && v[i - 1] <= v[i] && v[i] > v[i + 1])
                    || (v[i - 1] < v[i] && v[i] >= v[i + 1] && v[i + 1] >= v[i + 2]);
            default:
                return (Up(v[i - 2], v[i - 1]) && Up(v[i - 1], v[i]) && !Up(v[i], v[i + 1]))
                    || (!Up(v[i], v[i - 1]) && Up(v[i + 1], v[i]) && Up(v[i + 2], v[i + 1]));
        }
    }

    /// <summary>The peak the gap filler takes in the smoothed window: the top nearest to the centre within the tolerance;
    /// without one ("Force insert peaks" is on) the scan nearest to the centre.</summary>
    public Result Pick(float[] scans, int from, int n, double centre, double tolerance, Rule rule) {
        var v = smoothed; var kn = known; var r = new Result();
        if (n == 0) { r.Certain = true; return r; }
        int best = -1; double distance = 0;
        for (int i = 2; i + 2 < n; i++) {
            double t = scans[from + i];
            if (t < centre - tolerance) continue;
            if (centre + tolerance < t) break;
            if (IsTop(v, i, rule) && (best < 0 || distance > Math.Abs(t - centre))) { best = i; distance = Math.Abs(t - centre); }
        }
        bool sure = true; int left, right, top;
        if (best < 0) {
            top = 0; double min = double.MaxValue;
            for (int i = 0; i < n; i++) { double x = Math.Abs(scans[from + i] - centre); if (x < min) { min = x; top = i; } }
            left = Math.Max(top - 1, 0);
            int limit = Math.Max(top - 5, 0);
            while (limit < left) { if (v[left - 1] > v[left]) break; left--; }
            right = Math.Min(top + 1, n - 1); limit = Math.Min(top + 5, n - 1);
            while (right < limit) { if (v[right] < v[right + 1]) break; right++; }
            for (int i = 2; i + 2 < n; i++)
                if (Math.Abs(scans[from + i] - centre) <= tolerance) for (int k = i - 2; k <= i + 2; k++) sure &= kn[k];
            sure &= kn[top];
        }
        else {
            top = best;
            left = Math.Max(top - 2, 0);
            while (left > 0) { if (v[left - 1] >= v[left]) break; left--; }
            right = Math.Min(top + 2, n - 1);
            while (right < n - 1) { if (v[right] <= v[right + 1]) break; right++; }
            for (int i = left + 1; i <= right - 1; i++)
                if (v[i - 1] <= v[i] && v[i] >= v[i + 1] && (v[i - 1] != v[i] || v[i] != v[i + 1]) && v[top] - v[i] < 0) top = i;
            for (int i = 2; i + 2 < n; i++)
                if (Math.Abs(scans[from + i] - centre) <= distance) for (int k = i - 2; k <= i + 2; k++) sure &= kn[k];
            for (int k = Math.Max(0, left - 1); k <= Math.Min(n - 1, right + 1); k++) sure &= kn[k];
        }
        double area = 0;
        for (int i = left; i < right; i++) area += (v[i] + v[i + 1]) / 2 * ((double)scans[from + i + 1] - scans[from + i]);
        r.Area = area * 60; r.Height = v[top]; r.Time = scans[from + top]; r.Certain = sure;
        return r;
    }
}
