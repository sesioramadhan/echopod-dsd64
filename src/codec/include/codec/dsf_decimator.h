#ifndef ECHOPOD_DSF_DECIMATOR_H
#define ECHOPOD_DSF_DECIMATOR_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DSF_DECIM_MAX_CH     2u
#define DSF_DECIM_HIST_BYTES 64u   /* 512 taps / 8 bits per byte */
#define DSF_DECIM_BYTES_PER_FRAME 4u /* 16 DSD bits -> 1 PCM sample */

typedef struct {
    /* Double-buffered 64-byte history avoids modulo inside the 64-tap inner loop */
    uint8_t  hist[DSF_DECIM_MAX_CH][DSF_DECIM_HIST_BYTES * 2u];
    uint32_t hist_pos; /* 0 .. DSF_DECIM_HIST_BYTES - 1 */
    uint32_t channels; /* 1 or 2 */
} dsf_decimator_t;

void dsf_decim_init(dsf_decimator_t *d, uint32_t channels);
void dsf_decim_reset(dsf_decimator_t *d);

/*
 * Decimates DSD64 LSB-first bytes into interleaved 24-bit signed PCM
 * stored in int32_t (range [-8388608, 8388607]).
 *
 * in_l / in_r: must provide at least `frames * 2` bytes per active channel.
 *              For mono (channels == 1), in_r may be NULL.
 * out_pcm:     receives `frames * channels` int32_t samples.
 */
void dsf_decim_process(dsf_decimator_t *d,
                       const uint8_t *in_l,
                       const uint8_t *in_r,
                       int32_t *out_pcm,
                       size_t frames);


void dsf_decim_process_planar(dsf_decimator_t *d,
                              const uint8_t *in_l,
                              const uint8_t *in_r,
                              int32_t *out_l,
                              int32_t *out_r,
                              size_t frames);

#ifdef __cplusplus
}
#endif

#endif