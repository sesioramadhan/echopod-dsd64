import math, re
from pathlib import Path

def patch_once(path_str, old, new):
    p = Path(path_str)
    txt = p.read_text(encoding="utf-8")
    assert old in txt, f"NOT FOUND in {path_str}: {old!r}"
    p.write_text(txt.replace(old, new, 1), encoding="utf-8")
    print(f"OK  {path_str}")

# 1. dsf_decimator.h
patch_once(
    r"src\codec\include\codec\dsf_decimator.h",
    "#define DSF_DECIM_BYTES_PER_FRAME 2u",
    "#define DSF_DECIM_BYTES_PER_FRAME 4u",
)

# 2. audio.c
patch_once(
    r"platform\device\board\audio.c",
    "return (TrackProbe){SOURCE_DSF, 176400};",
    "return (TrackProbe){SOURCE_DSF, 88200};",
)

# 3. core1_stream.c
patch_once(
    r"platform\device\logic\core1_stream.c",
    "uint32_t out_rate = reader.info.sample_rate_hz / 16u;",
    "uint32_t out_rate = reader.info.sample_rate_hz / 32u;",
)
patch_once(
    r"platform\device\logic\core1_stream.c",
    "uint32_t playable = (uint32_t)(reader.info.sample_count / 16u);",
    "uint32_t playable = (uint32_t)(reader.info.sample_count / 32u);",
)

# 4. core1_dsf.h
patch_once(
    r"platform\device\logic\include\device\core1_dsf.h",
    "uint8_t in_l[DSF_BLOCK_FRAMES * 2];",
    "uint8_t in_l[DSF_BLOCK_FRAMES * 4];",
)
patch_once(
    r"platform\device\logic\include\device\core1_dsf.h",
    "uint8_t in_r[DSF_BLOCK_FRAMES * 2];",
    "uint8_t in_r[DSF_BLOCK_FRAMES * 4];",
)

# 5. core1_dsf.c
patch_once(
    r"platform\device\logic\core1_dsf.c",
    "uint64_t byte_index = (uint64_t)d->frame_position * 2u;",
    "uint64_t byte_index = (uint64_t)d->frame_position * 4u;",
)
patch_once(
    r"platform\device\logic\core1_dsf.c",
    "(size_t)want_frames * 2u, &got_bytes);",
    "(size_t)want_frames * 4u, &got_bytes);",
)
patch_once(
    r"platform\device\logic\core1_dsf.c",
    "uint32_t got_frames = (uint32_t)(got_bytes / 2u);",
    "uint32_t got_frames = (uint32_t)(got_bytes / 4u);",
)

# 6. dsf_host_test.c
patch_once(
    "dsf_host_test.c",
    "uint32_t out_rate = r.info.sample_rate_hz / 16u;",
    "uint32_t out_rate = r.info.sample_rate_hz / 32u;",
)
patch_once(
    "dsf_host_test.c",
    "uint32_t total_frames = (uint32_t)(r.info.sample_count / 16u);",
    "uint32_t total_frames = (uint32_t)(r.info.sample_count / 32u);",
)
patch_once(
    "dsf_host_test.c",
    "want * 2u, &got_bytes);",
    "want * 4u, &got_bytes);",
)
patch_once(
    "dsf_host_test.c",
    "uint32_t got_frames = (uint32_t)(got_bytes / 2u);",
    "uint32_t got_frames = (uint32_t)(got_bytes / 4u);",
)

# 7. dsf_decimator.c: 256-tap symmetric Kaiser LUT (16 x 256, Velvet FC=26kHz, beta=9.0)
HALF_BYTES = 16
N_TAPS = HALF_BYTES * 2 * 8   # 256 taps
FS_DSD = 2822400.0
FC_HZ = 26000.0
BETA = 9.0
TARGET_GAIN = 6291456.0

def i0(x):
    s, term, k = 1.0, 1.0, 1
    half = x * 0.5
    while True:
        term *= (half / k) ** 2
        s += term
        if term < 1e-12 * s:
            return s
        k += 1

mid = (N_TAPS - 1) / 2.0
denom = i0(BETA)
raw = []
for n in range(N_TAPS):
    x = n - mid
    sinc = (2.0 * FC_HZ / FS_DSD) if x == 0.0 else math.sin(2.0 * math.pi * FC_HZ * x / FS_DSD) / (math.pi * x)
    r = (2.0 * n / (N_TAPS - 1)) - 1.0
    win = i0(BETA * math.sqrt(max(0.0, 1.0 - r * r))) / denom
    raw.append(sinc * win)

dc_sum = sum(raw)
taps = [h * (TARGET_GAIN / dc_sum) for h in raw]
worst_abs = sum(abs(h) for h in taps)

def mag_db(freq):
    re_v = sum(taps[n] * math.cos(2.0 * math.pi * freq * n / FS_DSD) for n in range(N_TAPS))
    im_v = sum(taps[n] * math.sin(2.0 * math.pi * freq * n / FS_DSD) for n in range(N_TAPS))
    return 20.0 * math.log10(max(math.hypot(re_v, im_v) / TARGET_GAIN, 1e-12))

print(f"\nKaiser-256 Velvet (88.2 kHz): worst_abs={worst_abs:.0f} (clamp +/-8388607), DC={sum(taps):.1f}")
for f in [1000, 10000, 20000, 22050, 44100, 66150, 88200, 176400]:
    print(f"  {f:6d} Hz : {mag_db(f):+6.2f} dB")

rows = []
for b_idx in range(HALF_BYTES):
    b_taps = taps[b_idx * 8 : (b_idx + 1) * 8]
    entries = [str(int(round(sum((1.0 if (v & (1 << bit)) else -1.0) * b_taps[bit] for bit in range(8))))) for v in range(256)]
    rows.append("    { " + ", ".join(entries) + " }")

lut_code = "static const int32_t dsf_fir_sym_lut[16][256] = {\n" + ",\n".join(rows) + "\n};\n\n"

helper_code = (
    "static inline uint32_t dsf_rbit8(uint8_t x) {\n"
    "#if defined(__arm__) && (defined(__ARM_ARCH_7M__) || defined(__ARM_ARCH_7EM__))\n"
    "    uint32_t r;\n"
    "    __asm__(\"rbit %0, %1\" : \"=r\"(r) : \"r\"((uint32_t)x));\n"
    "    return r >> 24;\n"
    "#else\n"
    "    uint32_t v = x;\n"
    "    v = ((v & 0xF0u) >> 4) | ((v & 0x0Fu) << 4);\n"
    "    v = ((v & 0xCCu) >> 2) | ((v & 0x33u) << 2);\n"
    "    v = ((v & 0xAAu) >> 1) | ((v & 0x55u) << 1);\n"
    "    return v;\n"
    "#endif\n"
    "}\n\n"
    "static inline int32_t dsf_clamp24(int32_t x) {\n"
    "    if (x > 8388607) return 8388607;\n"
    "    if (x < -8388608) return -8388608;\n"
    "    return x;\n"
    "}\n\n"
)

p = Path(r"src\codec\dsf_decimator.c")
txt = p.read_text(encoding="utf-8")
txt = re.sub(r"static const int32_t dsf_fir_sym_lut\[\d+\]\[256\] = \{.*?\};\s*", "", txt, flags=re.DOTALL)
txt = re.sub(r"static inline uint32_t dsf_rbit8\(.*?\n\}\s*", "", txt, flags=re.DOTALL)
txt = re.sub(r"static inline int32_t dsf_clamp24\(.*?\n\}\s*", "", txt, flags=re.DOTALL)

start = txt.index("static inline int32_t decim_one_sample")
end = txt.index("\nvoid dsf_decim_process", start)

acc_lines = []
for k in range(16):
    old_idx = -28 + k
    new_idx = 3 - k
    new_expr = f"b{new_idx}" if new_idx >= 0 else f"h[{new_idx}]"
    acc_lines.append(f"        dsf_fir_sym_lut[{k:2d}][h[{old_idx:3d}]] + dsf_fir_sym_lut[{k:2d}][dsf_rbit8({new_expr})]")

new_fn = (
    lut_code + helper_code +
    "static inline int32_t decim_one_sample(uint8_t *hist_ch,\n"
    "                                       uint32_t pos,\n"
    "                                       uint8_t b0, uint8_t b1,\n"
    "                                       uint8_t b2, uint8_t b3) {\n"
    "    hist_ch[pos] = b0; hist_ch[pos + 1u] = b1;\n"
    "    hist_ch[pos + 2u] = b2; hist_ch[pos + 3u] = b3;\n"
    "    hist_ch[pos + DSF_DECIM_HIST_BYTES] = b0;\n"
    "    hist_ch[pos + DSF_DECIM_HIST_BYTES + 1u] = b1;\n"
    "    hist_ch[pos + DSF_DECIM_HIST_BYTES + 2u] = b2;\n"
    "    hist_ch[pos + DSF_DECIM_HIST_BYTES + 3u] = b3;\n"
    "    const uint8_t *h = &hist_ch[pos + DSF_DECIM_HIST_BYTES];\n"
    "    (void)dsf_fir_taps;\n"
    "    int32_t acc =\n" + " +\n".join(acc_lines) + ";\n"
    "    return dsf_clamp24(acc);\n"
    "}\n"
)

# Update n * 2u -> n * 4u in both process functions (leave out_pcm[n * 2u] untouched!)
tail = txt[end:]
tail = tail.replace("in_l[n * 2u], in_l[n * 2u + 1u]", "in_l[n * 4u], in_l[n * 4u + 1u], in_l[n * 4u + 2u], in_l[n * 4u + 3u]")
tail = tail.replace("in_r[n * 2u], in_r[n * 2u + 1u]", "in_r[n * 4u], in_r[n * 4u + 1u], in_r[n * 4u + 2u], in_r[n * 4u + 3u]")
tail = tail.replace("pos = (pos + 2u) & (DSF_DECIM_HIST_BYTES - 1u);", "pos = (pos + 4u) & (DSF_DECIM_HIST_BYTES - 1u);")

p.write_text(txt[:start] + new_fn + tail, encoding="utf-8")
print("OK  src\\codec\\dsf_decimator.c (256-tap symmetric Kaiser LUT, 4 bytes/frame)")
