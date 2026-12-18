#include "device/core1_dsf.h"

#include <stddef.h>

static int dsf_fio_read(void *ctx, void *dst, size_t len)
{
    DsfDecoder *d = ctx;
    if (d->byte_pos >= d->input.size) {
        return 0;
    }
    uint64_t rem = d->input.size - d->byte_pos;
    size_t want = (len > rem) ? (size_t)rem : len;
    if (!d->input.read(d->input.context, (uint32_t)d->byte_pos, dst, (uint32_t)want)) {
        return -1;
    }
    d->byte_pos += want;
    return (int)want;
}

static int dsf_fio_seek(void *ctx, uint64_t offset)
{
    DsfDecoder *d = ctx;
    if (offset > d->input.size) {
        return -1;
    }
    d->byte_pos = offset;
    return 0;
}

static uint64_t dsf_fio_size(void *ctx)
{
    DsfDecoder *d = ctx;
    return d->input.size;
}

static void start_dsf(void *context, FlacInput input, FlacInfo info, uint32_t first_sample,
                      const bool *starved)
{
    Core1Dsf *dsf = context;
    DsfDecoder *d = dsf->decoder;
    dsf->starved = starved;

    d->input = input;
    d->byte_pos = 0;
    d->frame_position = first_sample;
    d->target_frames = info.total_samples;

    d->reader.is_open = false;
}

static Core1DecodeResult decode_dsf(void *context, Core1Block *block)
{
    Core1Dsf *dsf = context;
    DsfDecoder *d = dsf->decoder;

    if (!d->reader.is_open) {
        d->byte_pos = 0;
        dsf_io_t io = {
            .ctx = d,
            .read = dsf_fio_read,
            .seek = dsf_fio_seek,
            .size = dsf_fio_size,
        };
        if (dsf_open(&d->reader, io) != DSF_OK) {
            d->reader.is_open = false;
            return *dsf->starved ? CORE1_STARVED : CORE1_FAILED;
        }
        dsf_decim_init(&d->decimator, d->reader.info.channels);
        if (d->frame_position > 0) {
            uint64_t byte_index = (uint64_t)d->frame_position * 4u;
            if (dsf_seek_byte(&d->reader, byte_index) != DSF_OK) {
                d->reader.is_open = false;
                return *dsf->starved ? CORE1_STARVED : CORE1_FAILED;
            }
        }
    }
    if (d->frame_position >= d->target_frames) {
        return CORE1_FINISHED;
    }

    uint32_t want_frames = DSF_BLOCK_FRAMES;
    uint32_t remaining = d->target_frames - d->frame_position;
    if (want_frames > remaining) {
        want_frames = remaining;
    }

    uint32_t ch = d->reader.info.channels;
    size_t got_bytes = 0;
    uint64_t saved_cur_block = d->reader.cur_block;
    uint64_t saved_emitted = d->reader.bytes_emitted_ch;
    uint32_t saved_blk_pos = d->reader.block_pos;
    uint32_t saved_blk_len = d->reader.block_valid_len;
    uint64_t saved_byte_pos = d->byte_pos;
    dsf_status_t st = dsf_read_bytes(&d->reader, d->in_l, (ch == 2u) ? d->in_r : NULL,
                                     (size_t)want_frames * 4u, &got_bytes);
    if (st != DSF_OK && st != DSF_ERR_EOF) {
        if (*dsf->starved) {
            d->reader.cur_block = saved_cur_block;
            d->reader.bytes_emitted_ch = saved_emitted;
            d->reader.block_pos = saved_blk_pos;
            d->reader.block_valid_len = saved_blk_len;
            d->byte_pos = saved_byte_pos;
            return CORE1_STARVED;
        }
        return CORE1_FAILED;
    }

    uint32_t got_frames = (uint32_t)(got_bytes / 4u);
    if (got_frames == 0) {
        return CORE1_FINISHED;
    }

    dsf_decim_process_planar(&d->decimator,
                             d->in_l, (ch == 2u) ? d->in_r : NULL,
                             d->out_l, (ch == 2u) ? d->out_r : NULL,
                             got_frames);
    block->channels[0] = d->out_l;
    block->channels[1] = (ch == 2u) ? d->out_r : d->out_l;

    block->narrow[0] = NULL;
    block->narrow[1] = NULL;
    block->stride = 1;
    block->first_sample = d->frame_position;
    block->samples = got_frames;
    d->frame_position += got_frames;
    block->position = (uint32_t)d->byte_pos;
    return CORE1_DECODED;
}

Core1Decoder core1_dsf_decoder(Core1Dsf *dsf, DsfDecoder *decoder)
{
    *dsf = (Core1Dsf){.decoder = decoder};
    return (Core1Decoder){start_dsf, decode_dsf, dsf};
}