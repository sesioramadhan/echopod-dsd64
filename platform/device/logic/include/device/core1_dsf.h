#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "codec/dsf_decimator.h"
#include "codec/dsf_parser.h"
#include "device/core1_stream.h"

enum {
    DSF_BLOCK_FRAMES = 2048
};

typedef struct DsfDecoder {
    dsf_reader_t reader;
    dsf_decimator_t decimator;
    FlacInput input;
    uint64_t byte_pos;
    uint32_t frame_position;
    uint32_t target_frames;
    uint8_t in_l[DSF_BLOCK_FRAMES * 4];
    uint8_t in_r[DSF_BLOCK_FRAMES * 4];
    int32_t out_l[DSF_BLOCK_FRAMES];
    int32_t out_r[DSF_BLOCK_FRAMES];
} DsfDecoder;

typedef struct Core1Dsf {
    DsfDecoder *decoder;
    const bool *starved;
} Core1Dsf;

Core1Decoder core1_dsf_decoder(Core1Dsf *dsf, DsfDecoder *decoder);