using System;
using System.IO;

/// <summary>The part of MessagePack that a _PeakProperties.arf uses: arrays, numbers, nil, and chunks compressed as LZ4 blocks.</summary>
sealed class MessagePackReader
{
    readonly byte[] b; readonly int end; public int Position;
    public MessagePackReader(byte[] buffer, int length) { b = buffer; end = length; }

    static InvalidDataException Bad(byte code) => new InvalidDataException("unexpected MessagePack type 0x" + code.ToString("x2"));
    int Take(int n) { int p = Position; if (n < 0 || p > end - n) throw new EndOfStreamException("a MessagePack value is cut off"); Position = p + n; return p; }
    uint U16() { int p = Take(2); return (uint)(b[p] << 8 | b[p + 1]); }
    uint U32() { int p = Take(4); return (uint)b[p] << 24 | (uint)b[p + 1] << 16 | (uint)b[p + 2] << 8 | b[p + 3]; }
    ulong U64() { ulong high = U32(); return high << 32 | U32(); }

    public bool TryNil() { if (Position < end && b[Position] == 0xc0) { Position++; return true; } return false; }

    public int ArrayHeader() {
        byte c = b[Take(1)];
        if (c >= 0x90 && c <= 0x9f) return c & 15;
        if (c == 0xdc) return (int)U16();
        if (c == 0xdd) return checked((int)U32());
        throw Bad(c);
    }

    public int Int32() {
        byte c = b[Take(1)];
        if (c <= 0x7f) return c;
        if (c >= 0xe0) return (sbyte)c;
        switch (c) {
            case 0xcc: return b[Take(1)];
            case 0xcd: return (int)U16();
            case 0xce: return checked((int)U32());
            case 0xd0: return (sbyte)b[Take(1)];
            case 0xd1: return (short)U16();
            case 0xd2: return (int)U32();
        }
        throw Bad(c);
    }

    public unsafe double Double() {
        byte c = b[Position < end ? Position : Take(1)];
        if (c == 0xcb) { Position++; ulong v = U64(); return *(double*)&v; }
        if (c == 0xca) return Single();
        return Int32();
    }

    public unsafe float Single() {
        byte c = b[Position < end ? Position : Take(1)];
        if (c == 0xca) { Position++; uint v = U32(); return *(float*)&v; }
        return Int32();
    }

    /// <summary>Passes over one value of any type.</summary>
    public void Skip() {
        long left = 1;
        while (left-- > 0) {
            byte c = b[Take(1)];
            if (c <= 0x7f || c >= 0xe0 || c == 0xc0 || c == 0xc2 || c == 0xc3) continue;
            if (c <= 0x8f) { left += 2 * (c & 15); continue; }
            if (c <= 0x9f) { left += c & 15; continue; }
            if (c <= 0xbf) { Take(c & 31); continue; }
            switch (c) {
                case 0xc4: case 0xd9: Take(b[Take(1)]); break;
                case 0xc5: case 0xda: Take((int)U16()); break;
                case 0xc6: case 0xdb: Take(checked((int)U32())); break;
                case 0xc7: Take(b[Take(1)] + 1); break;
                case 0xc8: Take((int)U16() + 1); break;
                case 0xc9: Take(checked((int)U32() + 1)); break;
                case 0xcc: case 0xd0: Take(1); break;
                case 0xcd: case 0xd1: Take(2); break;
                case 0xca: case 0xce: case 0xd2: Take(4); break;
                case 0xcb: case 0xcf: case 0xd3: Take(8); break;
                case 0xd4: Take(2); break;
                case 0xd5: Take(3); break;
                case 0xd6: Take(5); break;
                case 0xd7: Take(9); break;
                case 0xd8: Take(17); break;
                case 0xdc: left += U16(); break;
                case 0xdd: left += U32(); break;
                case 0xde: left += 2 * U16(); break;
                case 0xdf: left += 2L * U32(); break;
                default: throw Bad(c);
            }
        }
    }

    const byte Lz4Type = 99;

    /// <summary>The next compressed chunk of a stream (extension type 99: the length, then one LZ4 block), or null at its end.</summary>
    public static byte[] NextChunk(Func<byte[], int, int> read) {
        var head = new byte[11];
        int n = read(head, 11);
        if (n == 0) return null;
        var r = new MessagePackReader(head, n);
        if (n < 11 || head[0] != 0xc9 || head[5] != Lz4Type || head[6] != 0xd2) throw new InvalidDataException("not a chunk of LZ4-compressed MessagePack");
        r.Position = 1; int packed = checked((int)r.U32()) - 5;
        r.Position = 7; int length = (int)r.U32();
        if (packed < 0 || length < 0) throw new InvalidDataException("a chunk with a negative length");
        var source = new byte[packed];
        if (read(source, packed) != packed) throw new EndOfStreamException("a chunk is cut off");
        var target = new byte[length];
        Unpack(source, target);
        return target;
    }

    /// <summary>LZ4 block format: tokens of literals and matches.</summary>
    static unsafe void Unpack(byte[] source, byte[] target) {
        int s = 0, t = 0, sn = source.Length, tn = target.Length;
        if (tn == 0) return;
        fixed (byte* sp = source, tp = target) {
            while (true) {
                if (s >= sn) throw new InvalidDataException("an LZ4 block is cut off");
                int token = sp[s++], length = token >> 4;
                if (length == 15) for (int x = 255; x == 255; length += x) { if (s >= sn) throw new InvalidDataException("an LZ4 block is cut off"); x = sp[s++]; }
                if (length < 0 || length > sn - s || length > tn - t) throw new InvalidDataException("an LZ4 literal runs over the end");
                Buffer.MemoryCopy(sp + s, tp + t, tn - t, length);
                s += length; t += length;
                if (s == sn) break; // the last token has no match
                if (s + 2 > sn) throw new InvalidDataException("an LZ4 block is cut off");
                int back = sp[s] | sp[s + 1] << 8; s += 2;
                length = token & 15;
                if (length == 15) for (int x = 255; x == 255; length += x) { if (s >= sn) throw new InvalidDataException("an LZ4 block is cut off"); x = sp[s++]; }
                length += 4;
                if (back == 0 || back > t || length < 0 || length > tn - t) throw new InvalidDataException("an LZ4 match points outside the block");
                byte* from = tp + t - back, to = tp + t;
                if (back >= 8) { int k = length; while (k >= 8) { *(ulong*)to = *(ulong*)from; to += 8; from += 8; k -= 8; } while (k-- > 0) *to++ = *from++; }
                else for (int k = 0; k < length; k++) to[k] = from[k];
                t += length;
            }
        }
        if (t != tn) throw new InvalidDataException("an LZ4 block has " + t + " bytes instead of " + tn);
    }
}
