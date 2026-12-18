#include "dsf_decimator.h"
#include "dsf_fir_lut.h"
#if defined(__STDC_VERSION__) && (__STDC_VERSION__ >= 201112L)
_Static_assert(DSF_DECIM_HIST_BYTES == DSF_FIR_BYTES,
               "DSF_DECIM_HIST_BYTES must match DSF_FIR_BYTES in dsf_fir_lut.h");
_Static_assert((DSF_DECIM_HIST_BYTES & (DSF_DECIM_HIST_BYTES - 1u)) == 0u,
               "DSF_DECIM_HIST_BYTES must be a power of 2");
#endif
#include <string.h>

/* DSD silence pattern is 0x69 (alternating 0/1 density with zero DC) */
#define DSF_SILENCE_BYTE 0x69u

static inline int32_t clamp_s24(int32_t x) {
    if (x >  8388607) return  8388607;
    if (x < -8388608) return -8388608;
    return x;
}

void dsf_decim_reset(dsf_decimator_t *d) {
    if (!d) return;
    memset(d->hist, DSF_SILENCE_BYTE, sizeof(d->hist));
    d->hist_pos = 0u;
}

void dsf_decim_init(dsf_decimator_t *d, uint32_t channels) {
    if (!d) return;
    d->channels = (channels == 1u) ? 1u : 2u;
    dsf_decim_reset(d);
}

static inline int32_t decim_one_sample(uint8_t *hist_ch,
                                       uint32_t pos,
                                       uint8_t b0,
                                       uint8_t b1) {
    /* Push 2 new bytes (16 DSD bits) into mirrored ring buffer */
    hist_ch[pos]                        = b0;
    hist_ch[pos + DSF_DECIM_HIST_BYTES] = b0;
    uint32_t p1 = (pos + 1u) & (DSF_DECIM_HIST_BYTES - 1u);
    hist_ch[p1]                         = b1;
    hist_ch[p1 + DSF_DECIM_HIST_BYTES]  = b1;

    /* Oldest byte sits at (pos + 2) & 63; mirrored array allows linear read */
    const uint8_t *src = &hist_ch[(pos + 2u) & (DSF_DECIM_HIST_BYTES - 1u)];
    int32_t acc = 0;

    for (uint32_t i = 0u; i < DSF_DECIM_HIST_BYTES; ++i) {
        acc += dsf_fir_lut[i][src[i]];
    }
    return clamp_s24(acc);
}

void dsf_decim_process(dsf_decimator_t *d,
                       const uint8_t *in_l,
                       const uint8_t *in_r,
                       int32_t *out_pcm,
                       size_t frames) {
    if (!d || !in_l || !out_pcm || frames == 0u) return;
    if (d->channels != 1u && d->channels != 2u) return;
    if (d->channels == 2u && !in_r) return;

    uint32_t pos = d->hist_pos;

    if (d->channels == 1u) {
        for (size_t n = 0u; n < frames; ++n) {
            out_pcm[n] = decim_one_sample(d->hist[0], pos,
                                          in_l[n * 2u], in_l[n * 2u + 1u]);
            pos = (pos + 2u) & (DSF_DECIM_HIST_BYTES - 1u);
        }
    } else {
        for (size_t n = 0u; n < frames; ++n) {
            out_pcm[n * 2u]      = decim_one_sample(d->hist[0], pos,
                                                    in_l[n * 2u], in_l[n * 2u + 1u]);
            out_pcm[n * 2u + 1u] = decim_one_sample(d->hist[1], pos,
                                                    in_r[n * 2u], in_r[n * 2u + 1u]);
            pos = (pos + 2u) & (DSF_DECIM_HIST_BYTES - 1u);
        }
    }

    d->hist_pos = pos;
}