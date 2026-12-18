#ifndef ECHOPOD_DSF_PARSER_H
#define ECHOPOD_DSF_PARSER_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define DSF_DSD_CHUNK_SIZE   28u
#define DSF_FMT_CHUNK_SIZE   52u
#define DSF_DATA_HDR_SIZE    12u
#define DSF_HEADER_TOTAL     (DSF_DSD_CHUNK_SIZE + DSF_FMT_CHUNK_SIZE + DSF_DATA_HDR_SIZE) /* 92 */
#define DSF_MAX_CHANNELS     2u
#define DSF_DSD64_RATE_HZ    2822400u
#define DSF_MAX_BLOCK_BYTES  4096u

typedef enum {
    DSF_OK = 0,
    DSF_ERR_IO = -1,
    DSF_ERR_BAD_MAGIC = -2,
    DSF_ERR_BAD_SIZE = -3,
    DSF_ERR_UNSUPPORTED_FMT = -4,
    DSF_ERR_UNSUPPORTED_RATE = -5,
    DSF_ERR_UNSUPPORTED_CHANNELS = -6,
    DSF_ERR_BAD_BLOCK_SIZE = -7,
    DSF_ERR_BAD_METADATA_OFFSET = -8,
    DSF_ERR_TRUNCATED = -9,
    DSF_ERR_EOF = -10,
    DSF_ERR_INVALID_ARG = -11
} dsf_status_t;

/*
 * Minimal I/O abstraction so Phase D can plug straight into AudioSource I/O.
 *
 * read() (blocking semantics expected):
 *   > 0 : bytes read
 *   = 0 : EOF
 *   < 0 : I/O error
 * Must not return more bytes than requested (len).
 */
typedef struct {
    void *ctx;
    int (*read)(void *ctx, void *dst, size_t len);
    int (*seek)(void *ctx, uint64_t offset);   /* 0 on success, <0 on error */
    uint64_t (*size)(void *ctx);               /* total file size in bytes */
} dsf_io_t;

typedef struct {
    uint64_t file_size_bytes;
    uint64_t metadata_offset;     /* 0 = no ID3v2 tag */
    uint64_t data_offset;         /* 92 for standard DSF */
    uint64_t data_payload_bytes;  /* data_chunk_size - 12 */
    uint64_t sample_count;        /* 1-bit DSD samples per channel */
    uint64_t total_blocks;        /* blocks per channel */
    uint32_t format_version;      /* must be 1 */
    uint32_t format_id;           /* must be 0 (DSD raw) */
    uint32_t channel_type;        /* 1 = mono, 2 = stereo */
    uint32_t channels;            /* 1 or 2 */
    uint32_t sample_rate_hz;      /* 2822400 for DSD64 */
    uint32_t bits_per_sample;     /* 1 (LSB-first) */
    uint32_t block_size_bytes;    /* 4096 standard */
} dsf_info_t;

typedef struct {
    dsf_io_t io;
    dsf_info_t info;
    uint64_t cur_block;           /* next block index to read from file */
    uint64_t valid_bytes_per_ch;  /* ceil(sample_count / 8) */
    uint64_t bytes_emitted_ch;    /* valid DSD bytes already returned per channel */
    uint32_t block_pos;           /* cursor inside current demuxed block */
    uint32_t block_valid_len;     /* valid bytes in current block (<= block_size_bytes) */
    bool     is_open;             /* true only after dsf_open() succeeds */
    uint8_t  ch_buf[DSF_MAX_CHANNELS][DSF_MAX_BLOCK_BYTES]; /* static, zero-malloc */
} dsf_reader_t;

dsf_status_t dsf_open(dsf_reader_t *r, dsf_io_t io);
dsf_status_t dsf_read_bytes(dsf_reader_t *r,
                            uint8_t *out_l,
                            uint8_t *out_r,
                            size_t max_bytes,
                            size_t *out_read);
/*
 * Seeks to byte_index_per_ch.
 * Logical EOF does not require repositioning the physical file cursor; subsequent
 * non-EOF seeks explicitly call io.seek(). On io.seek() failure, reader state is
 * left unchanged.
 */
dsf_status_t dsf_seek_byte(dsf_reader_t *r, uint64_t byte_index_per_ch);
double       dsf_duration_seconds(const dsf_info_t *info);
const char  *dsf_status_str(dsf_status_t st);

#ifdef __cplusplus
}
#endif

#endif