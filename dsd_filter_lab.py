#!/usr/bin/env python3
"""
dsd_filter_lab.py - DSD64 -> 88.2 kHz / 24-bit decimation filter lab (Echo Mini DSD mod)

What it does
  1. Designs two 256-tap symmetric FIR sets at fs = 2,822,400 Hz:
       kaiser26k_b9   : windowed sinc, Fc = 26 kHz, Kaiser beta = 9.0  (current build)
       remez_flat20k  : equiripple, flat 0-20 kHz, continuous stopband from 68.2 kHz (= 88.2k-20k,
                        where the first alias reaches 20 kHz) up to Nyquist.
                        (--flat-design foldbands = stopbands only on k*88.2k+/-20k: audio-band alias
                        -81 dB but ~38 dB MORE 20-44 kHz output noise on my synthetic test. Not default.)
  2. Quantizes to int, forces exact DC gain, prints worst_abs vs +/-8,388,607,
     prints the quantized DFT response, and emits 16x256 int32 LUT C headers.
  3. (--dsf) Renders the SAME .dsf through both LUTs to 88.2 kHz / 24-bit WAV,
     level-matched, for ABX in foobar2000.
  4. (--dsf) Prints the ultrasonic (>20 kHz) energy breakdown: what the DSD input carries,
     what reaches the output directly, and what folds in from 88.2k+-f etc.

ASSUMPTIONS I COULD NOT VERIFY (I have not seen your dsf_decimator.c) - check them:
  A. LUT convention (--lut-bit-order lsb, default):
        LUT[j][b] = sum_{n=0..7} sgn(bit n of b) * h[8*j + n],   sgn(1)=+1, sgn(0)=-1
        window = 32 bytes, oldest -> newest, DSF bit0 = earliest sample
        byte i <  16 : LUT[i][byte]
        byte i >= 16 : LUT[31-i][rbit8(byte)]        (mirror via symmetry)
     "msb" = bit 7 <-> tap 8*j. If your table differs, use --compare-lut / --verify-ref.
  B. One output per 4 input bytes, window ends on the newest of those 4 bytes.
  C. Start-up history = --pad byte (default 0x69 = DSD idle pattern). Firmware may use 0x00.
  D. Output sample = integer sum of 32 LUT entries, clamped to +/-8,388,607 (no extra shift).
  --verify-ref runs a lag search and tells you whether A-D reproduce your own host-test WAV.

Needs: numpy, scipy.   Usage examples at the bottom (or run with -h).
"""
import argparse
import hashlib
import os
import re
import struct
import sys
import wave

import numpy as np
from scipy.signal import freqz, remez, welch

FS_IN = 2_822_400
DECIM = 32
FS_OUT = FS_IN // DECIM          # 88,200
NTAPS = 256
CLIP = 8_388_607
FULL = 8_388_608.0
KAISER_GAIN = 6_291_456
REPORT_FREQS = [1000, 10000, 20000, 22050, 44100, 66150, 88200]
RBIT8 = np.array([int(f"{i:08b}"[::-1], 2) for i in range(256)], dtype=np.int64)


# ----------------------------------------------------------------------------- designs
def _sym(h):
    h = (h + h[::-1]) / 2.0
    return h / h.sum()


def design_kaiser(fc=26000.0, beta=9.0):
    n = np.arange(NTAPS) - (NTAPS - 1) / 2.0
    return _sym(np.sinc(2.0 * fc / FS_IN * n) * np.kaiser(NTAPS, beta))


def fold_bands(pass_edge=20000.0):
    """Input bands that alias into 0..pass_edge after /32 decimation."""
    out, k = [], 1
    while k * FS_OUT - pass_edge < FS_IN / 2:
        out.append((k * FS_OUT - pass_edge, min(k * FS_OUT + pass_edge, FS_IN / 2)))
        k += 1
    return out


def design_remez_flat(pass_edge=20000.0, stop_weight=1.0, mode="continuous"):
    if mode == "continuous":
        edges, des, wt = [0.0, pass_edge, FS_OUT - pass_edge, FS_IN / 2], [1.0, 0.0], [1.0, stop_weight]
    else:
        edges, des, wt = [0.0, pass_edge], [1.0], [1.0]
        for lo, hi in fold_bands(pass_edge):
            edges += [lo, hi]
            des.append(0.0)
            wt.append(stop_weight)
    h = remez(NTAPS, edges, des, weight=wt, fs=FS_IN, maxiter=500, grid_density=64)
    return _sym(h)


# ----------------------------------------------------------------------------- quantize
def quantize(h, gain):
    """Symmetric int coefficients with sum == gain exactly (residual put on centre pair)."""
    if gain % 2:
        raise ValueError("gain must be even to keep symmetry with an exact DC sum")
    q = np.rint(h / h.sum() * gain).astype(np.int64)
    assert np.array_equal(q, q[::-1]), "quantized taps lost symmetry"
    r = gain - int(q.sum())
    q[NTAPS // 2 - 1] += r // 2
    q[NTAPS // 2] += r // 2
    assert int(q.sum()) == gain
    return q


def pick_clip_free_gain(h):
    """Largest even gain whose QUANTIZED worst_abs <= CLIP."""
    ratio = np.abs(h).sum() / h.sum()
    g = (int(CLIP / ratio) + 8) & ~1
    while True:
        q = quantize(h, g)
        if int(np.abs(q).sum()) <= CLIP:
            return g, q
        g -= 2


def H_at(q, freqs):
    n = np.arange(NTAPS)
    f = np.atleast_1d(np.asarray(freqs, dtype=np.float64))
    return np.abs(np.exp(-2j * np.pi * np.outer(f / FS_IN, n)) @ q.astype(np.float64))


# ----------------------------------------------------------------------------- LUT
def build_lut(q, order="lsb"):
    lut = np.zeros((16, 256), dtype=np.int64)
    b = np.arange(256)
    for j in range(16):
        for n in range(8):
            sgn = 2 * ((b >> n) & 1) - 1
            tap = 8 * j + (n if order == "lsb" else 7 - n)
            lut[j] += sgn * q[tap]
    return lut


def lut_as_lsb(lut, order):
    return lut if order == "lsb" else lut[:, RBIT8]


def lut_effective(lut_lsb):
    """(32,256) table: row i = what byte i of the window (oldest->newest) contributes."""
    eff = np.empty((32, 256), dtype=np.int64)
    for i in range(32):
        eff[i] = lut_lsb[i] if i < 16 else lut_lsb[31 - i][RBIT8]
    return eff


def lut_selftest(q, lut_lsb, trials=4000, seed=1):
    """LUT+mirror result must equal direct integer convolution, bit-exact."""
    rng = np.random.default_rng(seed)
    bits = rng.integers(0, 2, size=(trials, NTAPS))
    direct = ((2 * bits - 1) * q[None, :]).sum(axis=1)
    by = np.packbits(bits.reshape(trials, 32, 8), axis=2, bitorder="little")[:, :, 0].astype(np.int64)
    eff = lut_effective(lut_as_lsb(lut_lsb, "lsb"))
    got = sum(eff[i][by[:, i]] for i in range(32))
    return int(np.abs(direct - got).max())


def emit_header(path, cname, q, lut, order, gain, worst):
    sha = hashlib.sha256(lut.astype("<i4").tobytes()).hexdigest()
    with open(path, "w") as f:
        f.write(f"/* generated by dsd_filter_lab.py  - {cname}\n")
        f.write(f" * taps=256 symmetric, DC gain={gain}, worst_abs={worst} (limit {CLIP})\n")
        f.write(f" * LUT bit order: {order}  "
                + ("LUT[j][b]=sum_n sgn(bit n)*h[8j+n]\n" if order == "lsb"
                   else "LUT[j][b]=sum_n sgn(bit n)*h[8j+7-n]\n"))
        f.write(" * window byte i>=16 uses LUT[31-i][rbit8(byte)]\n")
        f.write(f" * sha256(int32 LE LUT) = {sha}\n */\n")
        f.write("#include <stdint.h>\n")
        f.write(f"#define {cname}_GAIN {gain}\n")
        f.write(f"static const int32_t {cname}[16][256] = {{\n")
        for j in range(16):
            f.write("  {\n")
            for r in range(0, 256, 8):
                f.write("    " + ", ".join(f"{int(v)}" for v in lut[j, r:r + 8]) + ",\n")
            f.write("  },\n")
        f.write("};\n")
    return sha


def parse_c_ints(path):
    t = open(path, errors="ignore").read()
    m = re.search(r"\[\s*16\s*\]\s*\[\s*256\s*\]\s*=\s*\{(.*?)\}\s*;", t, re.S)
    if m:                       # works on a whole .c file: only the table body is parsed
        t = m.group(1)
    t = re.sub(r"/\*.*?\*/", "", t, flags=re.S)
    t = re.sub(r"//[^\n]*", "", t)
    t = "\n".join(l for l in t.splitlines() if not l.lstrip().startswith("#"))
    t = re.sub(r"\[[^\]]*\]", "", t)
    out = []
    for tok in re.findall(r"(?<![\w.])[-+]?(?:0[xX][0-9a-fA-F]+|\d+)(?![\w.])", t):
        v = int(tok, 16) if "x" in tok.lower() else int(tok)
        out.append(v - (1 << 32) if v >= (1 << 31) else v)
    return np.array(out, dtype=np.int64)


def taps_from_lut(path, order):
    """Recover the 256 int taps from a shipped LUT; refuse if it is not a plain +/-1 symmetric LUT."""
    v = parse_c_ints(path)
    if v.size != 4096:
        raise SystemExit(f"{path}: found {v.size} integers in the table, expected 4096")
    lut = v.reshape(16, 256)
    q = np.empty(NTAPS, dtype=np.int64)
    for j in range(16):
        for n in range(8):
            d = int(lut[j][1 << n] - lut[j][0])
            if d % 2:
                raise SystemExit("odd LUT difference: table is not a plain +/-1 sign LUT")
            q[8 * j + (n if order == "lsb" else 7 - n)] = d // 2
    q[NTAPS // 2:] = q[:NTAPS // 2][::-1]
    if not np.array_equal(build_lut(q, order), lut):
        raise SystemExit("round-trip failed: table is not a plain +/-1 sign LUT of 128 symmetric taps")
    return q


# ----------------------------------------------------------------------------- DSF I/O
def load_dsf(path):
    d = open(path, "rb").read()
    if d[:4] != b"DSD ":
        raise SystemExit("not a DSF file (no 'DSD ' magic)")
    pos = struct.unpack_from("<Q", d, 4)[0]
    if d[pos:pos + 4] != b"fmt ":
        raise SystemExit("fmt chunk not where expected")
    fmt_sz = struct.unpack_from("<Q", d, pos + 4)[0]
    (_ver, fid, _ct, nch, sfreq, bps, nsamp, blk, _r) = struct.unpack_from("<IIIIIIQII", d, pos + 12)
    pos += fmt_sz
    if d[pos:pos + 4] != b"data":
        raise SystemExit("data chunk not where expected")
    dsz = struct.unpack_from("<Q", d, pos + 4)[0]
    if fid != 0:
        raise SystemExit(f"format id {fid}: only raw DSD supported")
    if sfreq != FS_IN:
        raise SystemExit(f"DSD rate {sfreq}: this lab handles DSD64 (2,822,400) only")
    cnt = min(dsz - 12, len(d) - (pos + 12))
    raw = np.frombuffer(d, np.uint8, count=cnt, offset=pos + 12)
    nblk = len(raw) // (blk * nch)
    raw = raw[:nblk * blk * nch].reshape(nblk, nch, blk).transpose(1, 0, 2).reshape(nch, -1)
    raw = raw[:, :(nsamp + 7) // 8]
    if bps == 8:     # MSB-first storage per DSF spec (as I recall it): normalise to LSB-first
        raw = RBIT8[raw].astype(np.uint8)
    return [np.ascontiguousarray(raw[c]) for c in range(nch)], nsamp


def write_wav24(path, x, rate):
    x = np.ascontiguousarray(x, dtype="<i4")
    b = x.reshape(-1).view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(x.shape[1])
        w.setsampwidth(3)
        w.setframerate(rate)
        w.writeframes(b)


def read_wav24(path):
    with wave.open(path, "rb") as w:
        if w.getsampwidth() != 3:
            raise SystemExit("reference WAV is not 24-bit")
        nch, raw = w.getnchannels(), w.readframes(w.getnframes())
    a = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int64)
    v = a[:, 0] | (a[:, 1] << 8) | (a[:, 2] << 16)
    return np.where(v >= 1 << 23, v - (1 << 24), v).reshape(-1, nch)


# ----------------------------------------------------------------------------- render
def render_channel(data, eff, pad_byte, chunk=1 << 19):
    nout = len(data) // 4
    padded = np.concatenate([np.full(28, pad_byte, np.uint8), data[:nout * 4]])
    out = np.empty(nout, np.int64)
    for s in range(0, nout, chunk):
        e = min(nout, s + chunk)
        base = 4 * np.arange(s, e)
        acc = np.zeros(e - s, np.int64)
        for i in range(32):
            acc += eff[i][padded[base + i]]
        out[s:e] = acc
    return out


def render_all(chans, lut_lsb, pad_byte):
    eff = lut_effective(lut_lsb)
    cols = [render_channel(c, eff, pad_byte) for c in chans]
    return np.stack(cols, axis=1)            # int64, unscaled, (frames, ch)


def verify_against_ref(ours, ref_path, maxlag=64, skip=8, span=200_000):
    ref = read_wav24(ref_path)
    if ref.shape[1] != ours.shape[1]:
        print(f"  verify: channel count differs (ref {ref.shape[1]} vs ours {ours.shape[1]})")
        return
    best = None
    for lag in range(-maxlag, maxlag + 1):
        a = ours[max(lag, 0):]
        b = ref[max(-lag, 0):]
        n = min(len(a), len(b), span)
        if n <= skip + 100:
            continue
        diff = np.abs(a[skip:n] - b[skip:n])
        cand = (int(diff.max()), lag, float((diff == 0).mean()))
        if best is None or cand < best:
            best = cand
    if best is None:
        print("  verify: not enough overlap")
        return
    mx, lag, frac = best
    a0, b0 = ours[max(lag, 0):], ref[max(-lag, 0):]
    su = int(np.abs(a0[:skip] - b0[:skip]).max()) if min(len(a0), len(b0)) >= skip else -1
    print(f"  (frames 0..{skip - 1} depend on the start-up history byte, assumption C: max|diff|={su})")
    verdict = "BIT-EXACT (assumptions A-D reproduce your host test)" if mx == 0 else (
        "close, not exact (quantization/rounding/shift differs)" if mx < 64 else "DOES NOT MATCH (see notes A-D)")
    print(f"  verify vs {os.path.basename(ref_path)}: best lag {lag:+d} frames, max|diff|={mx}, "
          f"exact-equal fraction={frac:.4f} -> {verdict}")


# ----------------------------------------------------------------------------- analysis
def dbfs(p):
    return 10.0 * np.log10(p / 0.5 + 1e-30)           # full-scale sine = 0 dBFS


def band_power(f, S, lo, hi):
    m = (f >= lo) & (f < hi)
    return float(S[m].sum() * (f[1] - f[0]))


OUT_BANDS = [(20.0, 20000.0), (20000.0, 25000.0), (25000.0, 30000.0),
             (30000.0, 35000.0), (35000.0, 40000.0), (40000.0, 44100.0)]
IN_BANDS = [(20.0, 20000.0), (20000.0, 44100.0), (44100.0, 68200.0), (68200.0, 108200.0),
            (108200.0, 156400.0), (156400.0, 352800.0)]


def analytic_bands(q, fW, S):
    """Output power per band split into direct / first images (88.2k+-f) / higher images."""
    res = []
    for lo, hi in OUT_BANDS:
        m = (fW >= lo) & (fW < hi)
        fb = fW[m]
        df = fW[1] - fW[0]

        def pw(freqs):
            freqs = freqs[(freqs >= 0) & (freqs <= FS_IN / 2)]
            if freqs.size == 0:
                return 0.0
            return float((H_at(q, freqs) ** 2 * np.interp(freqs, fW, S)).sum() * df / FULL ** 2)

        direct = pw(fb)
        k1 = pw(FS_OUT - fb) + pw(FS_OUT + fb)
        kn = sum(pw(k * FS_OUT - fb) + pw(k * FS_OUT + fb) for k in range(2, 17))
        res.append((direct, k1, kn))
    return res


def ultrasonic_report(chans, sets, renders, seconds):
    nbytes = int(seconds * FS_IN / 8) // 4 * 4
    b = chans[0][:nbytes]
    x = (2.0 * np.unpackbits(b, bitorder="little") - 1.0).astype(np.float32)
    fW, S = welch(x, fs=FS_IN, window="blackmanharris", nperseg=2 ** 16, detrend=False)
    print(f"\n=== Ultrasonic breakdown (ch0, first {len(x) / FS_IN:.1f} s) - dB re full-scale sine ===")
    print("DSD input power per band (what the filter faces):")
    for lo, hi in IN_BANDS:
        print(f"  {lo / 1000:7.1f}-{hi / 1000:7.1f} kHz : {dbfs(band_power(fW, S, lo, hi)):7.1f} dB")
    nfr = int(seconds * FS_OUT)
    for name, q in sets.items():
        x_out = renders[name][:nfr, 0].astype(np.float64) / FULL
        fo, So = welch(x_out, fs=FS_OUT, window="blackmanharris", nperseg=2 ** 14, detrend=False)
        ana = analytic_bands(q, fW, S)
        print(f"\n[{name}]  (own quantized gain, unscaled)")
        print("  band kHz      direct   fold88.2k+-f  fold k>=2   analytic-total | measured(WAV)")
        for (lo, hi), (d, k1, kn) in zip(OUT_BANDS, ana):
            tot = d + k1 + kn
            meas = band_power(fo, So, lo, hi)
            print(f"  {lo / 1000:5.1f}-{hi / 1000:5.1f}  {dbfs(d):9.1f}   {dbfs(k1):11.1f}  {dbfs(kn):9.1f}   "
                  f"{dbfs(tot):12.1f}   | {dbfs(meas):8.1f}")
    print("  (analytic vs measured should agree within ~1-2 dB; large gaps = suspect the analysis, not the filter)")


# ----------------------------------------------------------------------------- level match
def rms(a):
    return float(np.sqrt(np.mean(a.astype(np.float64) ** 2)))


def band_levels_db(x):
    f, S = welch(x.astype(np.float64) / FULL, fs=FS_OUT, window="blackmanharris", nperseg=2 ** 14, detrend=False)
    return {k: 10 * np.log10(band_power(f, S, lo, hi) + 1e-30)
            for k, (lo, hi) in {"20-2k": (20, 2000), "2k-10k": (2000, 10000),
                                "10k-20k": (10000, 20000), "20k-44.1k": (20000, 44100)}.items()}


# ----------------------------------------------------------------------------- synthetic test file
def make_synth_dsf(path, seconds=1.0):
    n = int(FS_IN * seconds)
    t = np.arange(n) / FS_IN
    chans = []
    for c, ph in enumerate((0.0, 0.7)):
        x = 0.18 * np.sin(2 * np.pi * 1000 * t + ph) + 0.12 * np.sin(2 * np.pi * 10000 * t) \
            + 0.06 * np.sin(2 * np.pi * 18000 * t)
        y = np.empty(n, np.uint8)
        e1 = e2 = 0.0
        for i in range(n):                      # 2nd-order error-feedback 1-bit modulator
            w = x[i] - 2.0 * e1 + e2
            v = 1.0 if w >= 0 else -1.0
            y[i] = 1 if v > 0 else 0
            e2, e1 = e1, v - w
        chans.append(np.packbits(y, bitorder="little"))
    blk = 4096
    nb = -(-len(chans[0]) // blk)
    data = np.zeros((nb, 2, blk), np.uint8)
    for c in range(2):
        padded = np.zeros(nb * blk, np.uint8)
        padded[:len(chans[c])] = chans[c]
        data[:, c, :] = padded.reshape(nb, blk)
    payload = data.tobytes()
    with open(path, "wb") as f:
        f.write(b"DSD " + struct.pack("<QQQ", 28, 28 + 52 + 12 + len(payload), 0))
        f.write(b"fmt " + struct.pack("<QIIIIIIQII", 52, 1, 0, 2, 2, FS_IN, 1, n, blk, 0))
        f.write(b"data" + struct.pack("<Q", 12 + len(payload)) + payload)


# ----------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dsf", help="DSD64 .dsf to render/analyse")
    ap.add_argument("--out", default="dsd_filter_out")
    ap.add_argument("--lut-bit-order", choices=["lsb", "msb"], default="lsb")
    ap.add_argument("--pad", default="0x69", help="start-up history byte (default 0x69; firmware may use 0x00)")
    ap.add_argument("--match", choices=["1k", "rms"], default="1k",
                    help="level match: equal gain at 1 kHz (default) or equal broadband RMS")
    ap.add_argument("--flat-design", choices=["continuous", "foldbands"], default="continuous")
    ap.add_argument("--flat-gain", type=int, help="override flat-set gain (even); default = max clip-free")
    ap.add_argument("--analyze-seconds", type=float, default=10.0)
    ap.add_argument("--kaiser-from-lut", metavar="FILE.c",
                    help="use the taps recovered from YOUR shipped table as the Kaiser set "
                         "(accepts a whole dsf_decimator.c; makes --verify-ref exact if A-D hold)")
    ap.add_argument("--compare-lut", help="your existing C LUT header (4096 ints) to compare against")
    ap.add_argument("--verify-ref", help="WAV from your dsf_host_test (Kaiser build) to bit-compare")
    ap.add_argument("--write-raw", action="store_true", help="also write unscaled WAVs (for --verify-ref tests)")
    ap.add_argument("--no-ultrasonic", action="store_true")
    ap.add_argument("--synth-test", metavar="OUT.dsf", help="write a 1 s synthetic stereo DSD64 test file and exit")
    a = ap.parse_args()

    if a.synth_test:
        make_synth_dsf(a.synth_test)
        print("wrote", a.synth_test)
        return
    pad = int(a.pad, 0)
    os.makedirs(a.out, exist_ok=True)

    # ---- designs + quantization
    hk, hf = design_kaiser(), design_remez_flat(mode=a.flat_design)
    qk = quantize(hk, KAISER_GAIN)
    if a.flat_gain:
        gf, qf = a.flat_gain, quantize(hf, a.flat_gain)
    else:
        gf, qf = pick_clip_free_gain(hf)
    gk = KAISER_GAIN
    if a.kaiser_from_lut:
        mine = qk
        qk = taps_from_lut(a.kaiser_from_lut, a.lut_bit_order)
        gk = int(qk.sum())
        dd = qk - mine
        print(f"[kaiser-from-lut] using YOUR taps: DC gain {gk} (nominal {KAISER_GAIN}, "
              f"{20 * np.log10(gk / KAISER_GAIN):+.5f} dB), worst_abs {int(np.abs(qk).sum())}; "
              f"vs generator's own design: {int(np.count_nonzero(dd))} taps differ "
              f"(min {int(dd.min())}, max {int(dd.max())}); table round-trip OK")
        if int(np.abs(dd).max()) > 2:
            print("  WARNING: recovered taps differ from Kaiser Fc 26k / beta 9 by more than 2 LSB. Either the "
                  f"bit order is wrong (this run assumed '{a.lut_bit_order}'; try the other) or your design differs. "
                  "Round-trip cannot tell the orders apart; --verify-ref can.")
    sets = {"kaiser26k_b9": (qk, gk, "DSF_LUT_KAISER26K"),
            "remez_flat20k": (qf, gf, "DSF_LUT_REMEZ_FLAT20K")}

    print("=== Quantized sets ===")
    luts = {}
    for name, (q, g, cname) in sets.items():
        worst = int(np.abs(q).sum())
        lut = build_lut(q, a.lut_bit_order)
        err = lut_selftest(q, lut_as_lsb(lut, a.lut_bit_order))
        lut_worst = 2 * int(np.abs(lut).max(axis=1).sum())
        sha = emit_header(os.path.join(a.out, f"lut_{name}.h"), cname, q, lut, a.lut_bit_order, g, worst)
        luts[name] = lut
        print(f"[{name}] gain(DC)={int(q.sum())} (exact={int(q.sum()) == g})  worst_abs={worst}  "
              f"limit={CLIP}  headroom={CLIP - worst:+d}  {'PASS' if worst <= CLIP else 'FAIL: CLIPS'}")
        print(f"   LUT self-test vs direct convolution: max err={err} ({'OK' if err == 0 else 'BUG'}); "
              f"LUT worst={lut_worst} ({'matches' if lut_worst == worst else 'MISMATCH'}); "
              f"entries int32-safe={int(np.abs(lut).max()) < 2 ** 31}")
        print(f"   LUT sha256={sha[:16]}...  -> lut_{name}.h   coeff range [{q.min()}, {q.max()}]")

    print("\n=== Quantized DFT response (exact DFT of the int taps) ===")
    print(f"{'freq Hz':>9} | " + " | ".join(f"{n:>26}" for n in sets))
    print(f"{'':>9} | " + " | ".join(f"{'rel own DC / abs vs 6291456':>26}" for _ in sets))
    for fr in REPORT_FREQS:
        cells = []
        for name, (q, g, _) in sets.items():
            m = float(H_at(q, fr)[0])
            cells.append(f"{20 * np.log10(m / g):9.2f} / {20 * np.log10(m / KAISER_GAIN):9.2f}  ".rjust(26))
        print(f"{fr:9d} | " + " | ".join(cells))

    if a.compare_lut:
        v = parse_c_ints(a.compare_lut)
        print(f"\n=== compare-lut: {a.compare_lut} ===")
        if v.size != 4096:
            print(f"  found {v.size} integers, expected 4096 - strip other numbers from the file and retry")
        else:
            theirs = v.reshape(16, 256)
            for name in sets:
                for order in ("lsb", "msb"):
                    ours = build_lut(sets[name][0], order)
                    d = np.abs(ours - theirs)
                    print(f"  vs {name:14s} order={order}: identical={bool(d.max() == 0)}  max|diff|={int(d.max())}  "
                          f"differing entries={int((d != 0).sum())}")

    if not a.dsf:
        print("\n(no --dsf given: headers written; pass a .dsf to render WAVs / ultrasonic report)")
        return

    # ---- render
    chans, nsamp = load_dsf(a.dsf)
    print(f"\n=== Render {os.path.basename(a.dsf)}: {len(chans)} ch, {nsamp / FS_IN:.2f} s, pad=0x{pad:02x}, "
          f"lut-bit-order={a.lut_bit_order} ===")
    raw = {}
    for name in sets:
        raw[name] = render_all(chans, lut_as_lsb(luts[name], a.lut_bit_order), pad)
        mx = int(np.abs(raw[name]).max())
        print(f"[{name}] frames={raw[name].shape[0]}  peak={mx} ({20 * np.log10(mx / FULL + 1e-30):.2f} dBFS)  "
              f"clips={int((np.abs(raw[name]) > CLIP).sum())}")
    stem = os.path.splitext(os.path.basename(a.dsf))[0]
    if a.write_raw:
        for name in sets:
            write_wav24(os.path.join(a.out, f"{stem}_{name}_RAW.wav"),
                        np.clip(raw[name], -CLIP, CLIP), FS_OUT)
    if a.verify_ref:
        print("\n=== verify-ref (Kaiser set, unscaled) ===")
        verify_against_ref(raw["kaiser26k_b9"], a.verify_ref)

    # ---- level match (scale the louder one DOWN; never up -> no new clipping)
    if a.match == "1k":
        lv = {n: float(H_at(sets[n][0], 1000.0)[0]) for n in sets}
    else:
        lv = {n: rms(raw[n]) for n in sets}
    ref = min(lv.values())
    scale = {n: ref / lv[n] for n in sets}
    print(f"\n=== Level match ({a.match}) ===")
    out_scaled = {}
    for n in sets:
        y = raw[n].astype(np.float64) * scale[n]
        out_scaled[n] = np.clip(np.rint(y), -CLIP, CLIP).astype(np.int32)
        p = os.path.join(a.out, f"{stem}_{n}_matched.wav")
        write_wav24(p, out_scaled[n], FS_OUT)
        print(f"[{n}] scale={20 * np.log10(scale[n]):+.3f} dB  -> {p}")
    n1, n2 = list(sets)
    r_db = 20 * np.log10(rms(out_scaled[n1]) / rms(out_scaled[n2]))
    g_db = 20 * np.log10(float(H_at(sets[n1][0], 1000.0)[0]) * scale[n1] /
                         (float(H_at(sets[n2][0], 1000.0)[0]) * scale[n2]))
    print(f"matched result: 1 kHz gain diff {g_db:+.3f} dB | broadband RMS diff ({n1} - {n2}) {r_db:+.3f} dB "
          f"-> {'within 0.1 dB' if abs(r_db) <= 0.1 and abs(g_db) <= 0.1 else 'EXCEEDS 0.1 dB on one metric (see --match)'}")
    b1, b2 = band_levels_db(out_scaled[n1][:, 0]), band_levels_db(out_scaled[n2][:, 0])
    print("band level diff (" + f"{n1} - {n2}" + ", ch0): " +
          "  ".join(f"{k}: {b1[k] - b2[k]:+.2f} dB" for k in b1))
    print("ABX: load both *_matched.wav in foobar2000 (ABX Comparator), same output device, "
          "no DSP/EQ, volume untouched.")

    if not a.no_ultrasonic:
        ultrasonic_report(chans, {n: sets[n][0] for n in sets}, raw, a.analyze_seconds)


if __name__ == "__main__":
    main()

# Examples
#   python dsd_filter_lab.py                                  # headers + quantized report only
#   python dsd_filter_lab.py --synth-test synth.dsf           # make a 1 s synthetic DSD64 file
#   python dsd_filter_lab.py --dsf music.dsf --out out        # render + level-match + ultrasonic report
#   python dsd_filter_lab.py --dsf test.dsf --compare-lut your_lut.h --verify-ref host_test.wav --pad 0x00
