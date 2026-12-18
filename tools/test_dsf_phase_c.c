#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "dsf_parser.h"
#include "dsf_decimator.h"

typedef struct {
    FILE *fp;
    uint64_t size_bytes;
} file_ctx_t;

static int fio_read(void *ctx, void *dst, size_t len) {
    file_ctx_t *f = (file_ctx_t *)ctx;
    size_t n = fread(dst, 1, len, f->fp);
    if (n == 0) {
        return ferror(f->fp) ? -1 : 0;
    }
    return (int)n;
}

static int fio_seek(void *ctx, uint64_t offset) {
    file_ctx_t *f = (file_ctx_t *)ctx;
#if defined(_WIN32)
    return _fseeki64(f->fp, (__int64)offset, SEEK_SET) == 0 ? 0 : -1;
#else
    return fseeko(f->fp, (off_t)offset, SEEK_SET) == 0 ? 0 : -1;
#endif
}

static uint64_t fio_size(void *ctx) {
    return ((file_ctx_t *)ctx)->size_bytes;
}

static void write_le16(FILE *fp, uint16_t v) {
    uint8_t b[2] = { (uint8_t)(v & 0xFFu), (uint8_t)((v >> 8) & 0xFFu) };
    fwrite(b, 1, 2, fp);
}

static void write_le32(FILE *fp, uint32_t v) {
    uint8_t b[4] = {
        (uint8_t)(v & 0xFFu),
        (uint8_t)((v >> 8) & 0xFFu),
        (uint8_t)((v >> 16) & 0xFFu),
        (uint8_t)((v >> 24) & 0xFFu)
    };
    fwrite(b, 1, 4, fp);
}

static void write_wav_header(FILE *fp, uint32_t rate, uint32_t ch, uint64_t frames) {
    uint32_t bytes_per_sample = 3u;
    uint32_t block_align = ch * bytes_per_sample;
    uint32_t data_bytes = (uint32_t)(frames * block_align);
    uint32_t byte_rate = rate * block_align;

    fwrite("RIFF", 1, 4, fp);
    write_le32(fp, 36u + data_bytes);
    fwrite("WAVE", 1, 4, fp);
    fwrite("fmt ", 1, 4, fp);
    write_le32(fp, 16u);
    write_le16(fp, 1u); /* PCM */
    write_le16(fp, (uint16_t)ch);
    write_le32(fp, rate);
    write_le32(fp, byte_rate);
    write_le16(fp, (uint16_t)block_align);
    write_le16(fp, 24u);
    fwrite("data", 1, 4, fp);
    write_le32(fp, data_bytes);
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "Usage: %s <input.dsf> <output.wav>\n", argv[0]);
        return 1;
    }

    FILE *fin = fopen(argv[1], "rb");
    if (!fin) { perror("open input"); return 1; }
#if defined(_WIN32)
    _fseeki64(fin, 0, SEEK_END);
    uint64_t fsz = (uint64_t)_ftelli64(fin);
    _fseeki64(fin, 0, SEEK_SET);
#else
    fseeko(fin, 0, SEEK_END);
    uint64_t fsz = (uint64_t)ftello(fin);
    fseeko(fin, 0, SEEK_SET);
#endif

    file_ctx_t ctx = { fin, fsz };
    dsf_io_t io = { &ctx, fio_read, fio_seek, fio_size };
    dsf_reader_t reader;
    dsf_status_t st = dsf_open(&reader, io);
    if (st != DSF_OK) {
        fprintf(stderr, "dsf_open failed: %s\n", dsf_status_str(st));
        fclose(fin);
        return 1;
    }

    uint32_t ch = reader.info.channels;
    uint32_t out_rate = reader.info.sample_rate_hz / 16u;
    uint64_t target_frames = reader.info.sample_count / 16u;

    FILE *fout = fopen(argv[2], "wb");
    if (!fout) { perror("open output"); fclose(fin); return 1; }
    write_wav_header(fout, out_rate, ch, target_frames);

    dsf_decimator_t dec;
    dsf_decim_init(&dec, ch);

    enum { CHUNK_FRAMES = 1024 };
    uint8_t in_l[CHUNK_FRAMES * 2];
    uint8_t in_r[CHUNK_FRAMES * 2];
    int32_t pcm[CHUNK_FRAMES * 2];
    uint8_t out24[CHUNK_FRAMES * 2 * 3];

    uint64_t frames_done = 0;
    uint64_t clipped[2] = {0, 0};
    double sum[2] = {0.0, 0.0};
    double sum_sq[2] = {0.0, 0.0};
    double peak[2] = {0.0, 0.0};

    while (frames_done < target_frames) {
        size_t want_frames = CHUNK_FRAMES;
        if (want_frames > target_frames - frames_done) {
            want_frames = (size_t)(target_frames - frames_done);
        }
        size_t got_bytes = 0;
        st = dsf_read_bytes(&reader, in_l, (ch == 2u) ? in_r : NULL,
                            want_frames * 2u, &got_bytes);
        if (st != DSF_OK && st != DSF_ERR_EOF) {
            fprintf(stderr, "dsf_read_bytes failed: %s\n", dsf_status_str(st));
            fclose(fout);
            fclose(fin);
            return 1;
        }
        size_t got_frames = got_bytes / 2u;
        if (got_frames == 0) break;

        dsf_decim_process(&dec, in_l, (ch == 2u) ? in_r : NULL, pcm, got_frames);

        for (size_t i = 0; i < got_frames * ch; ++i) {
            int32_t s = pcm[i];
            uint32_t c = (uint32_t)(i % ch);
            if (s >= 8388607 || s <= -8388608) clipped[c]++;
            double v = (double)s / 8388608.0;
            sum[c] += v;
            sum_sq[c] += v * v;
            if (fabs(v) > peak[c]) peak[c] = fabs(v);

            out24[i * 3u + 0u] = (uint8_t)(s & 0xFF);
            out24[i * 3u + 1u] = (uint8_t)((s >> 8) & 0xFF);
            out24[i * 3u + 2u] = (uint8_t)((s >> 16) & 0xFF);
        }
        fwrite(out24, 1, got_frames * ch * 3u, fout);
        frames_done += got_frames;
    }

    fclose(fout);
    fclose(fin);

    printf("Decoded: %llu frames/ch @ %u Hz (%u ch)\n",
           (unsigned long long)frames_done, out_rate, ch);
    for (uint32_t c = 0; c < ch; ++c) {
        double dc = frames_done ? (sum[c] / (double)frames_done) : 0.0;
        double rms = frames_done ? sqrt(sum_sq[c] / (double)frames_done) : 0.0;
        printf("Ch %u -> RMS: %.6f | Peak: %.6f | DC: %.8f | Clipped: %llu\n",
               c, rms, peak[c], dc, (unsigned long long)clipped[c]);
    }
    return (frames_done == target_frames) ? 0 : 2;
}