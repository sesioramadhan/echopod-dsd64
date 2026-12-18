#!/usr/bin/env python3
"""Delay-aligned reference diff + audiophile metrics for DSD64 -> 176.4 kHz PCM."""
import sys, wave
import numpy as np

def load_s24_wav(path):
    with wave.open(path, "rb") as w:
        ch = w.getnchannels()
        sr = w.getframerate()
        sw = w.getsampwidth()
        nf = w.getnframes()
        raw = w.readframes(nf)
    assert sw == 3, f"Expected 24-bit WAV, got {sw * 8}-bit"
    b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
    x = b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)
    x = np.where(x & 0x800000, x - 0x1000000, x)
    return sr, ch, x.reshape(nf, ch).astype(np.float64) / 8388608.0

def find_best_shift(ref, tst, max_shift=64):
    best_s, best_mse = 0, float("inf")
    start, end = 4096, len(ref) - 4096
    r = ref[start:end]
    for s in range(-max_shift, max_shift + 1):
        t = tst[start + s : end + s]
        mse = float(np.mean((t - r) ** 2))
        if mse < best_mse:
            best_mse, best_s = mse, s
    return best_s

def tone_power(freqs, pwr, target_hz, bw_hz=15.0):
    mask = np.abs(freqs - target_hz) <= bw_hz
    return float(np.sum(pwr[mask]))

def analyze_channel(sig, sr, expected_hz, other_hz):
    # Remove DC before FFT so it doesn't bias noise floor
    dc = float(np.mean(sig))
    s = sig - dc
    n = len(s)
    win = np.hanning(n)
    # Coherent power scaling
    win_pwr = float(np.sum(win ** 2))
    spec = np.fft.rfft(s * win)
    pwr = (np.abs(spec) ** 2) / win_pwr
    freqs = np.fft.rfftfreq(n, 1.0 / sr)

    fund_idx = int(np.argmax(pwr))
    fund_hz = float(freqs[fund_idx])

    # Fundamental power (±15 Hz around peak)
    p_fund = tone_power(freqs, pwr, fund_hz, 15.0)
    # Crosstalk power from the opposite channel's tone
    p_xtalk = tone_power(freqs, pwr, other_hz, 15.0)

    # In-band (20 Hz - 20 kHz) total power minus fundamental = noise + distortion
    inband = (freqs >= 20.0) & (freqs <= 20000.0)
    not_fund = np.abs(freqs - fund_hz) > 15.0
    p_thdn = float(np.sum(pwr[inband & not_fund]))

    # Harmonics H2..H5 inside audio band
    p_harm = 0.0
    for h in range(2, 6):
        hf = fund_hz * h
        if hf <= 20000.0:
            p_harm += tone_power(freqs, pwr, hf, 15.0)

    p_noise_only = max(p_thdn - p_harm, 1e-24)
    p_ultra = float(np.sum(pwr[freqs > 20000.0]))

    def db_ratio(num, den):
        return 10.0 * np.log10((num + 1e-24) / (den + 1e-24))

    return {
        "fund_hz": fund_hz,
        "dc": dc,
        "rms": float(np.sqrt(np.mean(sig ** 2))),
        "peak": float(np.max(np.abs(sig))),
        "snr_inband_db": db_ratio(p_fund, p_noise_only),
        "thdn_inband_db": -db_ratio(p_fund, p_thdn),
        "thd_db": -db_ratio(p_fund, p_harm),
        "xtalk_db": db_ratio(p_fund, p_xtalk),
        "ultra_rel_db": -db_ratio(p_fund, p_ultra),
    }

def main(ref_path, test_path):
    sr_r, ch_r, ref = load_s24_wav(ref_path)
    sr_t, ch_t, tst = load_s24_wav(test_path)
    print(f"Ref:  {ref.shape[0]} frames/ch @ {sr_r} Hz, {ch_r} ch")
    print(f"Test: {tst.shape[0]} frames/ch @ {sr_t} Hz, {ch_t} ch")
    assert sr_r == sr_t and ch_r == ch_t and ref.shape == tst.shape, "Format/length mismatch!"

    expected = [1000.0, 500.0]
    start, end = 4096, len(ref) - 4096

    for c in range(ch_r):
        shift = find_best_shift(ref[:, c], tst[:, c])
        r = ref[start:end, c]
        t = tst[start + shift : end + shift, c]

        err = t - r
        err_rms = float(np.sqrt(np.mean(err ** 2)))
        max_abs = float(np.max(np.abs(err)))
        sig_rms = float(np.sqrt(np.mean(t ** 2)))
        snr_ref_db = 20.0 * np.log10((sig_rms + 1e-24) / (err_rms + 1e-24))

        m = analyze_channel(t, sr_t, expected[c], expected[1 - c])
        mr = analyze_channel(r, sr_r, expected[c], expected[1 - c])

        print(f"\n--- Channel {c} (expect {expected[c]:.0f} Hz) ---")
        print(f"  Aligned shift        : {shift:+d} samples")
        print(f"  SNR vs ref (aligned) : {snr_ref_db:.1f} dB  (diff RMS={err_rms:.6f}, max={max_abs:.6f})")
        print(f"  Tone / RMS / Peak    : {m['fund_hz']:.2f} Hz | {m['rms']:.6f} | {m['peak']:.6f}")
        print(f"  DC offset            : {m['dc']:+.8f}")
        print(f"  In-band SNR (20-20k) : {m['snr_inband_db']:.1f} dB  (ref: {mr['snr_inband_db']:.1f} dB)")
        print(f"  THD+N (20-20k)       : {m['thdn_inband_db']:.1f} dB  (ref: {mr['thdn_inband_db']:.1f} dB)")
        print(f"  THD (H2-H5)          : {m['thd_db']:.1f} dB  (ref: {mr['thd_db']:.1f} dB)")
        print(f"  Channel separation   : {m['xtalk_db']:.1f} dB  (ref: {mr['xtalk_db']:.1f} dB)")
        print(f"  Ultrasonic (>20 kHz) : {m['ultra_rel_db']:.1f} dB rel  (ref: {mr['ultra_rel_db']:.1f} dB)")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])