#!/usr/bin/env python3
"""Validate DSF container layout and produce a 176.4 kHz PCM reference WAV.

Dependencies: numpy, scipy. Offline reference only; not embedded firmware decoder.
"""
from __future__ import annotations
import argparse, json, struct, wave
from pathlib import Path
import numpy as np
from scipy.signal import firwin, resample_poly

def u32(data, offset): return struct.unpack_from("<I", data, offset)[0]
def u64(data, offset): return struct.unpack_from("<Q", data, offset)[0]

def parse_dsf(path):
    data = path.read_bytes()
    if len(data) < 92 or data[:4] != b"DSD ": raise ValueError("Missing DSF DSD header")
    dsd_chunk_size, declared_file_size, metadata_offset = u64(data,4),u64(data,12),u64(data,20)
    if dsd_chunk_size != 28 or declared_file_size > len(data): raise ValueError("Invalid DSF header sizes")
    if data[28:32] != b"fmt " or u64(data,32) != 52: raise ValueError("Malformed DSF fmt chunk")
    version, fmtid, channel_type, channels, dsd_rate = struct.unpack_from("<IIIII",data,40)
    bits_per_sample, sample_count, block_size = u32(data,60),u64(data,64),u32(data,72)
    if version != 1 or fmtid != 0 or bits_per_sample != 1: raise ValueError("Unsupported DSF encoding")
    if channels not in (1,2) or not dsd_rate or not block_size: raise ValueError("Unsupported DSF layout")
    if data[80:84] != b"data": raise ValueError("Missing DSF data chunk")
    data_chunk_size, data_offset = u64(data,84),92
    channel_bytes=(sample_count+7)//8
    blocks=(channel_bytes+block_size-1)//block_size
    required=blocks*block_size*channels
    if data_offset+required>len(data) or data_chunk_size>len(data)-80: raise ValueError("Truncated DSF data")
    channel_data=[bytearray() for _ in range(channels)]
    cursor=data_offset
    for _ in range(blocks):
        for c in range(channels):
            take=min(block_size,channel_bytes-len(channel_data[c]))
            channel_data[c].extend(data[cursor:cursor+take]); cursor+=block_size
    streams=[np.unpackbits(np.frombuffer(bytes(raw),dtype=np.uint8),bitorder="little")[:sample_count].astype(np.float64)*2-1 for raw in channel_data]
    info={"container":"DSF","version":version,"channel_type":channel_type,"channels":channels,
          "dsd_rate_hz":dsd_rate,"bits_per_sample":bits_per_sample,"dsd_samples_per_channel":sample_count,
          "duration_seconds":sample_count/dsd_rate,"block_size_bytes":block_size,"blocks_per_channel":blocks,
          "metadata_offset":metadata_offset,"data_chunk_size":data_chunk_size,"data_offset":data_offset,
          "source_file_bytes":len(data),"dsd_bit_order":"LSB-first"}
    return info,streams

def peak_frequency(x, rate, expected):
    window=np.hanning(len(x)); spectrum=np.abs(np.fft.rfft(x*window)); freq=np.fft.rfftfreq(len(x),1/rate)
    band=np.flatnonzero((freq>=expected-100)&(freq<=expected+100))
    i=int(band[np.argmax(spectrum[band])])
    if 0<i<len(spectrum)-1:
        a,b,c=np.log(spectrum[i-1:i+2]+1e-30); den=a-2*b+c
        if den: i+=0.5*(a-c)/den
    return float(i*rate/len(x))

def write_pcm24(path, pcm, rate):
    peak=float(np.max(np.abs(pcm)))
    if peak>1: raise ValueError(f"PCM over full scale: {peak}")
    q=np.clip(np.rint(pcm*8388607),-8388608,8388607).astype(np.int32).astype(np.uint32)
    packed=np.empty((len(q),q.shape[1],3),dtype=np.uint8)
    packed[:,:,0]=q&255; packed[:,:,1]=(q>>8)&255; packed[:,:,2]=(q>>16)&255
    with wave.open(str(path),"wb") as out:
        out.setnchannels(pcm.shape[1]); out.setsampwidth(3); out.setframerate(rate); out.writeframes(packed.tobytes())

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("input",type=Path)
    ap.add_argument("--wav",type=Path,default=Path("dsf-reference-176400.wav"))
    ap.add_argument("--report",type=Path,default=Path("dsf-validation-report.json"))
    a=ap.parse_args()
    info,streams=parse_dsf(a.input); target=176400
    if info["dsd_rate_hz"]%target: raise ValueError("DSD rate not integer-divisible to 176400 Hz")
    factor=info["dsd_rate_hz"]//target
    if factor!=16: raise ValueError(f"Reference filter validates DSD64 only; factor={factor}")
    if info["dsd_samples_per_channel"]%factor: raise ValueError("DSD count not aligned to decimation factor")
    taps=firwin(513,0.9/factor,window=("kaiser",8.6))
    channels=[resample_poly(x,1,factor,window=taps,padtype="constant") for x in streams]
    pcm=np.column_stack(channels); expected_frames=info["dsd_samples_per_channel"]//factor
    if len(pcm)!=expected_frames: raise AssertionError(f"Expected {expected_frames} frames, got {len(pcm)}")
    expected=(1000.0,500.0)
    metrics=[]
    for c,x in enumerate(channels):
        f=peak_frequency(x,target,expected[c] if c<2 else 1000.0)
        metrics.append({"channel":c,"expected_test_tone_hz":expected[c] if c<2 else 1000.0,
                        "measured_tone_hz":round(f,4),"rms":float(np.sqrt(np.mean(x*x))),
                        "peak":float(np.max(np.abs(x)))})
    write_pcm24(a.wav,pcm,target)
    info.update({"target_pcm_rate_hz":target,"decimation_factor":factor,
       "decoder":"513-tap Kaiser-windowed FIR reference via scipy resample_poly",
       "filter_cutoff_hz":round((0.9/factor)*(info["dsd_rate_hz"]/2),2),"filter_taps":513,
       "pcm_frames_per_channel":len(pcm),"pcm_duration_seconds":len(pcm)/target,"pcm_bits":24,
       "channel_metrics":metrics,"reference_wav":str(a.wav),
       "validation":"PASS" if all(abs(m["measured_tone_hz"]-m["expected_test_tone_hz"])<2 for m in metrics) else "CHECK"})
    a.report.write_text(json.dumps(info,indent=2)+"\n")
    print(json.dumps(info,indent=2))
if __name__=="__main__": main()
