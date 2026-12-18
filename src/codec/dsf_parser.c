#include "codec/dsf_parser.h"
#include <string.h>

typedef enum {
    DSF_READ_OK = 0,
    DSF_READ_EOF,
    DSF_READ_IO
} dsf_read_result_t;

static uint32_t rd_le32(const uint8_t *p) {
    return ((uint32_t)p[0]) |
           ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) |
           ((uint32_t)p[3] << 24);
}

static uint64_t rd_le64(const uint8_t *p) {
    return ((uint64_t)rd_le32(p)) |
           ((uint64_t)rd_le32(p + 4) << 32);
}

static dsf_read_result_t read_exact(dsf_io_t *io, void *dst, size_t len) {
    uint8_t *p = (uint8_t *)dst;
    size_t got = 0;

    while (got < len) {
        int n = io->read(io->ctx, p + got, len - got);
        if (n < 0 || (n > 0 && (size_t)n > len - got)) {
            return DSF_READ_IO;
        }
        if (n == 0) {
            return DSF_READ_EOF;
        }
        got += (size_t)n;
    }

    return DSF_READ_OK;
}

dsf_status_t dsf_open(dsf_reader_t *r, dsf_io_t io) {
    if (!r || !io.read || !io.seek || !io.size) return DSF_ERR_INVALID_ARG;
    memset(r, 0, sizeof(*r));
    r->io = io;

    uint64_t actual_size = io.size(io.ctx);
    if (actual_size < DSF_HEADER_TOTAL) return DSF_ERR_TRUNCATED;
    if (io.seek(io.ctx, 0) != 0) return DSF_ERR_IO;

    uint8_t hdr[DSF_HEADER_TOTAL];
    dsf_read_result_t rr = read_exact(&r->io, hdr, sizeof(hdr));
    if (rr == DSF_READ_EOF) return DSF_ERR_TRUNCATED;
    if (rr == DSF_READ_IO)  return DSF_ERR_IO;

    /* 1. DSD chunk (0..27) */
    if (memcmp(hdr + 0, "DSD ", 4) != 0) return DSF_ERR_BAD_MAGIC;
    uint64_t dsd_chunk_sz = rd_le64(hdr + 4);
    uint64_t decl_file_sz = rd_le64(hdr + 12);
    uint64_t meta_off     = rd_le64(hdr + 20);
    if (dsd_chunk_sz != DSF_DSD_CHUNK_SIZE) return DSF_ERR_BAD_SIZE;
    if (decl_file_sz < DSF_HEADER_TOTAL || decl_file_sz > actual_size) {
        return DSF_ERR_TRUNCATED;
    }
    if (meta_off != 0 &&
        (meta_off < DSF_HEADER_TOTAL || meta_off >= decl_file_sz)) {
        return DSF_ERR_BAD_METADATA_OFFSET;
    }

    /* 2. fmt chunk (28..79) */
    const uint8_t *f = hdr + DSF_DSD_CHUNK_SIZE;
    if (memcmp(f + 0, "fmt ", 4) != 0) return DSF_ERR_BAD_MAGIC;
    uint64_t fmt_sz       = rd_le64(f + 4);
    uint32_t fmt_ver      = rd_le32(f + 12);
    uint32_t fmt_id       = rd_le32(f + 16);
    uint32_t ch_type      = rd_le32(f + 20);
    uint32_t ch_count     = rd_le32(f + 24);
    uint32_t rate_hz      = rd_le32(f + 28);
    uint32_t bps          = rd_le32(f + 32);
    uint64_t sample_count = rd_le64(f + 36);
    uint32_t block_sz     = rd_le32(f + 44);
    uint32_t reserved     = rd_le32(f + 48);

    if (fmt_sz != DSF_FMT_CHUNK_SIZE) return DSF_ERR_BAD_SIZE;
    if (fmt_ver != 1u || fmt_id != 0u || bps != 1u || reserved != 0u) {
        return DSF_ERR_UNSUPPORTED_FMT;
    }
    if ((ch_count != 1u && ch_count != 2u) || ch_type != ch_count) {
        return DSF_ERR_UNSUPPORTED_CHANNELS;
    }
    if (rate_hz != DSF_DSD64_RATE_HZ) return DSF_ERR_UNSUPPORTED_RATE;
    if (sample_count == 0u) return DSF_ERR_BAD_SIZE;
    if (block_sz != 4096u) return DSF_ERR_BAD_BLOCK_SIZE;

    /* 3. data chunk header (80..91) */
    const uint8_t *d = f + DSF_FMT_CHUNK_SIZE;
    if (memcmp(d + 0, "data", 4) != 0) return DSF_ERR_BAD_MAGIC;
    uint64_t data_chunk_sz = rd_le64(d + 4);
    if (data_chunk_sz < DSF_DATA_HDR_SIZE) return DSF_ERR_BAD_SIZE;

    uint64_t payload = data_chunk_sz - DSF_DATA_HDR_SIZE;
    if (decl_file_sz < DSF_HEADER_TOTAL ||
        decl_file_sz > actual_size ||
        payload > decl_file_sz - DSF_HEADER_TOTAL) {
        return DSF_ERR_TRUNCATED;
    }
    if (meta_off != 0 && meta_off < DSF_HEADER_TOTAL + payload) {
        return DSF_ERR_BAD_METADATA_OFFSET;
    }

    uint64_t stride = (uint64_t)block_sz * (uint64_t)ch_count;
    if (payload == 0 || (payload % stride) != 0) return DSF_ERR_BAD_SIZE;

    uint64_t total_blocks = payload / stride;
    uint64_t valid_bytes_ch =
        sample_count / 8u + ((sample_count % 8u) != 0u);
    uint64_t expected_blocks =
        valid_bytes_ch / block_sz + ((valid_bytes_ch % block_sz) != 0u);
    if (total_blocks != expected_blocks) return DSF_ERR_BAD_SIZE;

    r->info.file_size_bytes    = decl_file_sz;
    r->info.metadata_offset    = meta_off;
    r->info.data_offset        = DSF_HEADER_TOTAL;
    r->info.data_payload_bytes = payload;
    r->info.sample_count       = sample_count;
    r->info.total_blocks       = total_blocks;
    r->info.format_version     = fmt_ver;
    r->info.format_id          = fmt_id;
    r->info.channel_type       = ch_type;
    r->info.channels           = ch_count;
    r->info.sample_rate_hz     = rate_hz;
    r->info.bits_per_sample    = bps;
    r->info.block_size_bytes   = block_sz;
    r->valid_bytes_per_ch      = valid_bytes_ch;
    r->is_open                 = true;
    return DSF_OK;
}

static dsf_status_t load_next_block(dsf_reader_t *r) {
    if (r->cur_block >= r->info.total_blocks ||
        r->bytes_emitted_ch >= r->valid_bytes_per_ch) {
        return DSF_ERR_EOF;
    }

    const uint32_t bsz = r->info.block_size_bytes;
    for (uint32_t ch = 0; ch < r->info.channels; ++ch) {
        dsf_read_result_t rr = read_exact(&r->io, r->ch_buf[ch], bsz);
        if (rr == DSF_READ_EOF) return DSF_ERR_TRUNCATED;
        if (rr == DSF_READ_IO)  return DSF_ERR_IO;
    }

    uint64_t rem = r->valid_bytes_per_ch - r->bytes_emitted_ch;
    r->block_valid_len = (rem < bsz) ? (uint32_t)rem : bsz;
    r->block_pos = 0;
    r->cur_block++;
    return DSF_OK;
}

dsf_status_t dsf_read_bytes(dsf_reader_t *r,
                            uint8_t *out_l,
                            uint8_t *out_r,
                            size_t max_bytes,
                            size_t *out_read) {
    if (!r || !r->is_open || !out_l || !out_read) return DSF_ERR_INVALID_ARG;
    if (r->info.channels == 2u && !out_r) return DSF_ERR_INVALID_ARG;

    *out_read = 0;
    while (*out_read < max_bytes) {
        if (r->block_pos >= r->block_valid_len) {
            dsf_status_t st = load_next_block(r);
            if (st == DSF_ERR_EOF) {
                return (*out_read > 0) ? DSF_OK : DSF_ERR_EOF;
            }
            if (st != DSF_OK) return st;
        }

        size_t avail = r->block_valid_len - r->block_pos;
        size_t take  = max_bytes - *out_read;
        if (take > avail) take = avail;

        memcpy(out_l + *out_read, r->ch_buf[0] + r->block_pos, take);
        if (r->info.channels == 2u) {
            memcpy(out_r + *out_read, r->ch_buf[1] + r->block_pos, take);
        }

        r->block_pos        += (uint32_t)take;
        r->bytes_emitted_ch += (uint64_t)take;
        *out_read           += take;
    }
    return DSF_OK;
}

dsf_status_t dsf_seek_byte(dsf_reader_t *r, uint64_t byte_index_per_ch) {
    if (!r || !r->is_open) return DSF_ERR_INVALID_ARG;

    /* Logical EOF does not require physical cursor at EOF; reads return EOF from
     * state, and subsequent non-EOF seeks explicitly call io.seek(). */
    if (byte_index_per_ch >= r->valid_bytes_per_ch) {
        r->cur_block = r->info.total_blocks;
        r->bytes_emitted_ch = r->valid_bytes_per_ch;
        r->block_pos = 0;
        r->block_valid_len = 0;
        return DSF_OK;
    }

    uint64_t bsz    = r->info.block_size_bytes;
    uint64_t blk    = byte_index_per_ch / bsz;
    uint64_t off    = byte_index_per_ch % bsz;
    uint64_t stride = bsz * (uint64_t)r->info.channels;

    /* Only update reader state after io.seek() succeeds */
    if (r->io.seek(r->io.ctx, r->info.data_offset + blk * stride) != 0) return DSF_ERR_IO;
    r->cur_block = blk;
    r->bytes_emitted_ch = blk * bsz;
    r->block_pos = 0;
    r->block_valid_len = 0;

    dsf_status_t st = load_next_block(r);
    if (st != DSF_OK) return st;

    r->block_pos = (uint32_t)off;
    r->bytes_emitted_ch += off;
    return DSF_OK;
}

double dsf_duration_seconds(const dsf_info_t *info) {
    if (!info || info->sample_rate_hz == 0) return 0.0;
    return (double)info->sample_count / (double)info->sample_rate_hz;
}

const char *dsf_status_str(dsf_status_t st) {
    switch (st) {
        case DSF_OK:                       return "OK";
        case DSF_ERR_IO:                   return "I/O error";
        case DSF_ERR_BAD_MAGIC:            return "Bad chunk magic";
        case DSF_ERR_BAD_SIZE:             return "Invalid chunk size";
        case DSF_ERR_UNSUPPORTED_FMT:      return "Unsupported DSF format";
        case DSF_ERR_UNSUPPORTED_RATE:     return "Unsupported DSD sample rate (Stage 2 = DSD64)";
        case DSF_ERR_UNSUPPORTED_CHANNELS: return "Unsupported channel count";
        case DSF_ERR_BAD_BLOCK_SIZE:       return "Invalid block size";
        case DSF_ERR_BAD_METADATA_OFFSET:  return "Invalid metadata offset";
        case DSF_ERR_TRUNCATED:            return "Truncated file/chunk";
        case DSF_ERR_EOF:                  return "EOF";
        default:                           return "Invalid argument";
    }
}