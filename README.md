# EchoPod 0.16.0 — Native DSD64 & Global MC2205 Voicing (`88.2 kHz / 24-bit`)

An unofficial community fork of **EchoPod 0.16.0** for the **Snowsky / FiiO Echo Mini** digital audio player. It adds native **DSD64 (`.dsf`)** playback (`88.2 kHz / 24-bit`, 32× decimation), Core 1 `wake_core1` parity for DSF/QOA, and a lightweight global **McIntosh MC2205-inspired voicing stage** applied uniformly across **all audio formats** (FLAC, WAV, MP3, AAC, Opus, Ogg Vorbis, ALAC, QOA, and DSF).

> **Current Release (`v0.16.0-dsd.3`, CRC `0x6d3c1e72`):** `HIFIEC90.IMG` (8 GB) & `MINIV898.IMG` (512 MB) — identical binaries (`5,242,884` bytes).  
> **SHA-256:** `2d4878d28ef5d4d29eada3a3dc469f930a63338bebc33962071a3556d4be5e51`

### Caution
**Use at your own risk.** Installing custom firmware carries inherent risks. The authors and contributors are not responsible for bricked devices, lost data, or hardware damage. This is an independent community modification and is not affiliated with or endorsed by FiiO, Snowsky, or the original EchoPod developer.

---

## ✨ Features

- **Global MC2205-Inspired Voicing (`v0.16.0-dsd.3`):** Zero-float, zero-LUT fixed-point filter (`mc2205_voicing_chunk`) in `platform/device/logic/audio_engine.c` (`copy_pending()`), applied across **every format**—even when the user EQ is off.
- **Native DSD64 (`.dsf`) Playback:** Decimates `2,822,400 Hz` DSD64 directly to **`88.2 kHz / 24-bit`** (2× CD rate; stock FiiO firmware downsamples to `44.1 kHz`) using a symmetric Kaiser LUT low-pass filter (`kaiser26k_b9`) packed inside Core 1's existing `64 KB` FLAC bank.
- **Core 1 `wake_core1` Parity (`v0.16.0-dsd.2`):** Closed a missing `wake_core1(source)` call in `open_qoa` and `open_dsf` (`platform/device/logic/core1_stream.c`) to match the other Core 1 codec open paths.
- **Minimal Memory Footprint:** Adds only **`+268 B`** of code and **`+28 B`** in the `AudioEngine` struct (`0` extra resident table bytes). Core 1 FLAC bank remains at `39,232 / 65,536 B`.
- **Bit-Exact Verified DSD DSP:** Earlier DSF baseline (`0xac1f377c`) was confirmed bit-exact (`max|diff| = 0`, `lag +0`, `exact-equal = 1.0000`) against an independent host renderer (`dsd_filter_lab.py`), including start-up frames `0..7`.
- **Blind ABX Validated (DSF Filter):** Tested level-matched (`+0.001 dB` broadband RMS diff) against a flat-to-20 kHz Remez alternative in `foo_abx 2.2.3` (`8/16, p = 0.5982` — no reliably audible difference on the test clip).
- **Author Field Tested:** Prior DSF build (`0xac1f377c`) was reflashed 5 times and listened to across ~15 hours (`5 × 3-hour` sessions) with no crashes or freezes. Soak testing is ongoing on `v0.16.0-dsd.3`.

| Firmware | DSD64 (`.dsf`) Output | Global Voicing (All Formats) | Notes |
| :--- | :--- | :--- | :--- |
| **Stock FiiO** | Downsampled to `44.1 kHz` | None | Official firmware |
| **EchoPod 0.16.0** | Not supported natively | None (7-band EQ optional) | Upstream base (MP3 / FLAC / AAC / Opus / Vorbis) |
| **This Mod (`v0.16.0-dsd.3`)** | **Native `88.2 kHz / 24-bit` (32×)** | **Always-on subtle MC2205 tilt** | `wake_core1` parity fix included; CRC `0x6d3c1e72` |

### What It Sounds Like (MC2205-Inspired Character)
Rather than acting as a heavy EQ preset, this stage aims for the relaxed, balanced presentation associated with McIntosh's classic Autoformer-era solid-state amps—noticeable mostly on longer listening sessions:

- **Grounded Low End (~85 Hz, `+0.45 dB`):** Upright bass, bass guitar, and kick drums carry a slightly fuller, rounder weight without booming or muddying the lower mids.
- **Uncolored Midrange (`250 Hz – 4 kHz`, flat):** Vocals, horns, snares, and acoustic guitars stay natural, forward, and unscooped.
- **Relaxed Upper Octave (~16 kHz gentle roll-off):** Takes a subtle edge off glassy cymbals, hi-hats, and sharp *"s"* / *"t"* sibilance—especially on bright FLAC/WAV masters and compressed MP3s—without making the track sound dark or muffled.
- **Unstrained Peaks (`−0.6 dB` headroom trim):** Keeps loud horn stabs and dense mixes sounding open and unclipped. Level-match the volume up slightly when A/B comparing against stock EchoPod.
---

## 📥 Installation & Rollback

1. Download the matching `.IMG` for your model (**`HIFIEC90.IMG`** for 8 GB, **`MINIV898.IMG`** for 512 MB) and `SHA256SUMS.txt` from the latest release.
2. Verify the file size (`5,242,884` bytes) and SHA-256 hash match:
   ```text
   2d4878d28ef5d4d29eada3a3dc469f930a63338bebc33962071a3556d4be5e51
