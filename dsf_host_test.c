#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "codec/dsf_parser.h"
#include "codec/dsf_decimator.h"

static int fio_read(void *ctx, void *dst, size_t len) {
    FILE *f = (FILE *)ctx;
    size_t n = fread(dst, 1, len, f);
    if (n == 0 && ferror(f)) return -1;
    return (int)n;
}

static int fio_seek(void *ctx, uint64_t off) {
    return _fseeki64((FILE *)ctx, (__int64)off, SEEK_SET) == 0 ? 0 : -1;
}

static uint64_t fio_size(void *ctx) {
    FILE *f = (FILE *)ctx;
    __int64 cur = _ftelli64(f);
    _fseeki64(f, 0, SEEK_END);
    __int64 sz = _ftelli64(f);
    _fseeki64(f, cur, SEEK_SET);
    return (sz > 0) ? (uint64_t)sz : 0;
}

static void write_le32(FILE *f, uint32_t v) {
    uint8_t b[4] = { v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF, (v >> 24) & 0xFF };
    fwrite(b, 1, 4, f);
}

static void write_le16(FILE *f, uint16_t v) {
    uint8_t b[2] = { v & 0xFF, (v >> 8) & 0xFF };
    fwrite(b, 1, 2, f);
}

static void write_wav_header(FILE *f, uint32_t rate, uint16_t ch, uint32_t frames) {
    uint32_t data_bytes = frames * ch * 3u;
    fwrite("RIFF", 1, 4, f); write_le32(f, 36u + data_bytes);
    fwrite("WAVE", 1, 4, f);
    fwrite("fmt ", 1, 4, f); write_le32(f, 16u);
    write_le16(f, 1u);       /* PCM */
    write_le16(f, ch);
    write_le32(f, rate);
    write_le32(f, rate * ch * 3u);
    write_le16(f, (uint16_t)(ch * 3u));
    write_le16(f, 24u);
    fwrite("data", 1, 4, f); write_le32(f, data_bytes);
}

int main(int argc, char **argv) {
    const char *in_path = (argc > 1) ? argv[1] : "D:\\Sample\\sample-dsd64-5s.dsf";
    const char *out_path = (argc > 2) ? argv[2] : "dsf_out.wav";

    FILE *fin = fopen(in_path, "rb");
    if (!fin) { perror("open input"); return 1; }

    dsf_io_t io = { .ctx = fin, .read = fio_read, .seek = fio_seek, .size = fio_size };
    static dsf_reader_t r;
    if (dsf_open(&r, io) != DSF_OK) { printf("dsf_open failed\n"); return 1; }

    uint32_t ch = r.info.channels;
    uint32_t out_rate = r.info.sample_rate_hz / 32u;
    uint32_t total_frames = (uint32_t)(r.info.sample_count / 32u);

    static dsf_decimator_t dec;
    dsf_decim_init(&dec, ch);

    FILE *fout = fopen(out_path, "wb");
    if (!fout) { perror("open output"); return 1; }
    write_wav_header(fout, out_rate, (uint16_t)ch, total_frames);

    uint8_t in_l[256 * 4], in_r[256 * 4];
    int32_t pcm[256 * 2];
    uint32_t done = 0, clips = 0;
    int32_t min_s = 0x7FFFFFFF, max_s = -0x7FFFFFFF;
    int64_t sum = 0;

    while (done < total_frames) {
        uint32_t want = (total_frames - done > 256u) ? 256u : (total_frames - done);
        size_t got_bytes = 0;
        dsf_status_t st = dsf_read_bytes(&r, in_l, (ch == 2u) ? in_r : NULL, want * 4u, &got_bytes);
        if (st != DSF_OK && st != DSF_ERR_EOF) { printf("read err %d\n", st); break; }
        uint32_t got_frames = (uint32_t)(got_bytes / 4u);
        if (got_frames == 0) break;

        dsf_decim_process(&dec, in_l, (ch == 2u) ? in_r : NULL, pcm, got_frames);

        for (uint32_t i = 0; i < got_frames * ch; ++i) {
            int32_t s = pcm[i];
            if (s < min_s) min_s = s;
            if (s > max_s) max_s = s;
            if (s >= 8388607 || s <= -8388608) clips++;
            sum += s;
            uint8_t b[3] = { s & 0xFF, (s >> 8) & 0xFF, (s >> 16) & 0xFF };
            fwrite(b, 1, 3, fout);
        }
        done += got_frames;
    }

    fclose(fin);
    fclose(fout);
    printf("Rate     : %u Hz, %u ch\n", out_rate, ch);
    printf("Frames   : %u / %u (%.3f s)\n", done, total_frames, (double)done / out_rate);
    printf("Min/Max  : %d / %d\n", min_s, max_s);
    printf("Clips    : %u\n", clips);
    printf("DC avg   : %.2f\n", done ? (double)sum / (done * ch) : 0.0);
    printf("Wrote    : %s\n", out_path);
    return 0;
}
