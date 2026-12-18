# DSF reference validation (EchoPod 0.16.0)

This validation uses the supplied `sample-dsd64-5s.dsf` file to verify DSF
container parsing, DSF channel-block ordering, LSB-first bit unpacking, and a
reference DSD64-to-PCM conversion at 176,400 Hz.

## Run

Requires Python 3, NumPy, and SciPy:

```sh
python tools/validate_dsf.py sample-dsd64-5s.dsf \
  --wav dsf-reference-176400.wav \
  --report dsf-validation-report.json
```

## Reference result for supplied sample

- DSF v1, uncompressed 1-bit stereo
- DSD64: 2,822,400 bit/s per channel
- 14,112,000 DSD bits/channel; 5.000 seconds
- 4,096-byte DSF channel blocks; 431 blocks/channel
- DSF channel bit order: LSB-first
- Decimation: 16:1
- PCM: 176,400 Hz, stereo, 24-bit, 882,000 frames/channel
- Left test tone: 1,000 Hz measured 1,000 Hz
- Right test tone: 500 Hz measured 500 Hz
- Peak levels: 0.5094 and 0.5123 FS; no clipping

## Scope and limitation

`tools/validate_dsf.py` is an offline reference decoder using a 513-tap
Kaiser-windowed FIR through SciPy. It establishes a golden parser/decoder
result for the supplied test file. It is **not** linked into EchoPod firmware,
not an embedded real-time implementation, and does not prove that the Echo
Mini can sustain this filter in real time. Firmware integration still needs a
lower-cost multistage decimator, target-cycle/RAM measurements, source routing,
seek handling, and on-device listening tests. DFF remains out of scope.
