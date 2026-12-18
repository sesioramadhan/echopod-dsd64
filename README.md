# EchoPod 0.16.0 — Native DSD64 Mod (`88.2 kHz / 24-bit`)

An unofficial community fork of **EchoPod 0.16.0** for the **Snowsky / FiiO Echo Mini** digital audio player. It adds native **DSD64 (`.dsf`)** playback using a bit-exact verified **88.2 kHz / 24-bit (32× decimation)** 256-tap symmetric Kaiser low-pass filter packed inside Core 1's existing `64 KB` FLAC bank—with no memory expansion or unnecessary code churn.

> **Production Build (`0xac1f377c`):** `HIFIEC90.IMG` · `SHA-256: 6A5A635EBF1A55AFB63F03D2D8A5E93521C117FA4476236CE4F187C9B7023387`. Compared against a flat-to-20 kHz Remez alternative in a 16-trial foobar2000 blind ABX test (`8/16, p = 0.5982`); kept the Kaiser filter for lower ultrasonic residue and wider headroom.

### Caution
**Use at your own risk.** Installing custom firmware carries inherent risks. The authors and contributors are not responsible for bricked devices, lost data, or hardware damage. This is an independent community modification and is not affiliated with or endorsed by FiiO, Snowsky, or the original EchoPod developer.

---

## ✨ Features

- **Native DSD64 (`.dsf`) Playback:** Decimates `2,822,400 Hz` DSD64 directly to **`88.2 kHz / 24-bit`** (2× CD rate; stock FiiO firmware downsamples to `44.1 kHz`).
- **256-Tap Symmetric Kaiser LPF (`kaiser26k_b9`):** `FC = 26 kHz, β = 9.0` folded into a `16 × 256` `int32_t` lookup table using Cortex-M3 `__RBIT`, with `0x69` idle-pattern start-up history.
- **Zero Memory Overhead:** Runs inside Core 1's existing `64 KB` FLAC bank (`39,232 / 65,536 B` used; `dsf_decimator.c.obj` = `17,418 B`, `core1_dsf.c.obj` = `656 B`).
- **Bit-Exact Verified DSP:** Confirmed bit-exact (`max|diff| = 0`, `lag +0`, `exact-equal = 1.0000`) against an independent host renderer (`dsd_filter_lab.py`), including start-up frames `0..7`.
- **Blind ABX Validated:** Tested level-matched (`+0.001 dB` broadband RMS diff) against a flat-to-20 kHz Remez alternative in `foo_abx 2.2.3` (`8/16, p = 0.5982` — no reliably audible difference on the test clip).
- **Author Field Tested:** Personally reflashed **5 times** on my own Echo Mini and used across **5 × 3-hour listening sessions (~15 hours total)** with no crashes, freezes, or playback issues observed. *(Results may vary with different SD cards, library sizes, or tracks.)*

| Firmware | DSD64 (`.dsf`) Output | Filter / Notes |
| :--- | :--- | :--- |
| **Stock FiiO** | Downsampled to `44.1 kHz` | Official firmware |
| **EchoPod 0.16.0** | Not supported natively | Upstream base (MP3 / FLAC / AAC / Opus / Vorbis) |
| **This Mod (`0xac1f377c`)** | **Native `88.2 kHz / 24-bit` (32×)** | 256-tap Kaiser LPF (`−2.88 dB @ 20 kHz`), bit-exact verified |

---

## 📥 Installation

1. Connect your **Echo Mini** to your computer via USB-C.
2. Copy `HIFIEC90.IMG` directly to the root directory of the player (`D:\HIFIEC90.IMG`).
3. Verify the SHA-256 hash on `D:\HIFIEC90.IMG` matches:
   ```text
   6A5A635EBF1A55AFB63F03D2D8A5E93521C117FA4476236CE4F187C9B7023387
   ```
4. Safely eject `D:`, disconnect the USB-C cable, and wait for the update to complete and restart.

> **Recovery:** `TODO_ADD_LINK_OR_STEPS_TO_REFLASH_STOCK_IMG` *(Note: copying an `.IMG` off the drive beforehand does not back up internal flash.)*

---

## 🎧 Audio Engine & Filter Specifications

Decoding is handled inside Core 1's existing FLAC bank using integer-only LUT accumulation clamped to `±8,388,607` (no extra shift).

### Shipped Table Numbers (`src/codec/dsf_decimator.c`)
| Metric | Value | Notes |
| :--- | :--- | :--- |
| **Sample Rate / Depth** | `88.2 kHz / 24-bit` | `32×` decimation from `2,822,400 Hz` (DSD64) |
| **Filter Design** | `kaiser26k_b9` | 256-tap symmetric Kaiser (`FC = 26 kHz, β = 9.0`) |
| **DC Gain (shipped LUT)** | `6,291,366` | `−0.00012 dB` vs. `6,291,456` target (per-entry float rounding) |
| **`worst_abs`** | `6,907,434` | **`+1,481,183`** counts headroom vs. `±8,388,607` limit |
| **Start-up History Pad** | `0x69` | Balanced DSD idle pattern |
| **Main Code Window** | `152,816 / 157,292 B` | `4,476 B` free |

### Frequency Response (Deliberate HF Roll-Off)
| Frequency | Relative Response | Notes |
| :--- | :--- | :--- |
| `1 kHz` | `0.00 dB` | Passband reference |
| `10 kHz` | `−0.49 dB` | Gentle top-octave taper |
| `20 kHz` | `−2.88 dB` | Deliberate roll-off (not flat-to-20 kHz) |
| `22.05 kHz` | `−3.77 dB` | Above audible range |
| `44.1 kHz` | `−28.21 dB` | Mild ultrasonic attenuation |
| `66.15 kHz` | `−97.48 dB` | Deep stopband rejection |
| `88.2 kHz` | `−93.61 dB` | Alias suppression |

> **Volume Note:** On the 5 s test clip, peak output was `−8.51 dBFS` (at `0.75 FS` gain). DSD tracks will generally play quieter than `0 dBFS` PCM/FLAC tracks.

---

## 🔬 Verification, ABX Test & Limitations

- **Bit-Exact Check (`dsd_filter_lab.py` vs. `dsf_out_88k_256.wav`):**
  Loaded the shipped `16 × 256` LUT directly with `pad = 0x69` → **`lag +0`, `max|diff| = 0`, `exact-equal = 1.0000`** (including start-up frames `0..7`). `441,000 / 441,000` frames at `88,200 Hz`, `0` clips, `0` spikes.
- **Blind ABX vs. Flat-to-20 kHz Remez (`foo_abx 2.2.3`):**
  - Level-matched within `+0.000 dB @ 1 kHz` and `+0.001 dB` broadband RMS.
  - Result on 5 s `sample-dsd64-5s.dsf` via Windows Primary Sound Driver: **`8/16` (`p = 0.5982`)** — no reliably audible difference on this clip.
  - Kept `kaiser26k_b9` for **`~9 dB` lower ultrasonic noise** in `20–44.1 kHz` (`−61.7` to `−76.4 dBFS` vs. `−55.2` to `−58.0 dBFS`) and wider headroom (`+1,481,183` vs. `+10,875` counts).
- **Known Limitations (Not Measured):**
  On-device CPU load, battery life, analog THD+N / SNR / IMD, real-music ultrasonic analog capture, seek/pause/resume edge cases, gapless playback, DSD metadata/tags, and DSD128. *(Host decode speedup of `1.52×` vs. earlier `176.4 kHz` reflects x86 overhead; both do `2,822,400` LUT lookups/s/ch.)*

---

## 🛠️ Firmware Checksums & Files

- **File:** `HIFIEC90.IMG` (Target: Snowsky / FiiO Echo Mini)
- **Internal CRC:** `0xac1f377c`
- **SHA-256:** `6A5A635EBF1A55AFB63F03D2D8A5E93521C117FA4476236CE4F187C9B7023387`
- **Modified / Added Files:** `src/codec/dsf_decimator.c`, `core1_dsf.c`, `patch_88k_256.py`, `dsf_host_test.c`

---

## 🙏 Credits & Acknowledgments

This mod is an unofficial community fork of **[EchoPod 0.16.0](https://github.com/REAL_UPSTREAM_AUTHOR/REAL_UPSTREAM_REPO)** by **BasilSkyWalk** and the EchoPod open-source community. All credit for the core firmware, UI, library management, existing codecs (MP3 / FLAC / AAC / Opus / Vorbis), and hardware drivers goes to the upstream authors. Original licenses are kept intact.
