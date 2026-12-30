#include "picture.h"

#include <stdlib.h>
#include <string.h>

#ifdef ESP_PLATFORM
#include "miniz.h"

static bool inflate_all(const uint8_t *in, size_t in_size, uint8_t *out, size_t out_size) {
    tinfl_decompressor *state = malloc(sizeof *state);  // too big for the stack
    if (!state) return false;
    tinfl_init(state);
    size_t made = out_size;
    tinfl_status status = tinfl_decompress(state, in, &in_size, out, out, &made,
        TINFL_FLAG_PARSE_ZLIB_HEADER | TINFL_FLAG_USING_NON_WRAPPING_OUTPUT_BUF | TINFL_FLAG_COMPUTE_ADLER32);
    free(state);
    return status == TINFL_STATUS_DONE && made == out_size;
}
#else  // the tests, on a computer
#include <zlib.h>

static bool inflate_all(const uint8_t *in, size_t in_size, uint8_t *out, size_t out_size) {
    uLongf made = out_size;
    return uncompress(out, &made, in, in_size) == Z_OK && made == out_size;
}
#endif

static uint32_t be32(const uint8_t *p) { return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3]; }

static uint8_t gray(int r, int g, int b) { return (uint8_t)(((r * 299 + g * 587 + b * 114) / 1000 + 8) / 17); }

static int paeth(int a, int b, int c) {
    int p = a + b - c, pa = abs(p - a), pb = abs(p - b), pc = abs(p - c);
    return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
}

struct unpacked {
    int w, h, depth;
    size_t stride;  // with the filter byte in front
    uint8_t shade[256];
};

// Afterwards `work` holds the rows, each value an index into `shade`.
static enum picture unpack(uint8_t *png, size_t length, uint8_t *work, size_t work_size, struct unpacked *u) {
    static const uint8_t signature[8] = {0x89, 'P', 'N', 'G', '\r', '\n', 0x1a, '\n'};
    if (length < 33 || memcmp(png, signature, 8) || be32(png + 8) != 13 || memcmp(png + 12, "IHDR", 4)) return PICTURE_BROKEN;
    uint32_t w = be32(png + 16), h = be32(png + 20);
    int depth = png[24], type = png[25];
    if (!w || !h || w > 4096 || h > 4096) return PICTURE_WRONG_SIZE;
    u->w = (int)w, u->h = (int)h, u->depth = depth;
    if ((depth != 1 && depth != 2 && depth != 4 && depth != 8) || (type != 0 && type != 3) || png[28]) return PICTURE_BROKEN;
    u->stride = 1 + (w * (size_t)depth + 7) / 8;
    if (u->stride * h > work_size) return PICTURE_WRONG_SIZE;

    int top = (1 << depth) - 1;
    for (int i = 0; i < 256; i++) u->shade[i] = type == 0 && i <= top ? (uint8_t)((i * 15 + top / 2) / top) : 0;

    // Gather the packed data at the front of the file's own memory.
    size_t packed = 0;
    bool ended = false, colors = type == 0;
    for (size_t at = 8; !ended; ) {
        if (length - at < 12) return PICTURE_BROKEN;
        size_t size = be32(png + at);
        uint8_t *kind = png + at + 4, *data = png + at + 8;
        if (size > length - at - 12) return PICTURE_BROKEN;
        at += size + 12;
        if (!memcmp(kind, "PLTE", 4) && type == 3) {
            if (size > 768 || size % 3) return PICTURE_BROKEN;
            for (size_t i = 0; i < size / 3; i++) u->shade[i] = gray(data[i * 3], data[i * 3 + 1], data[i * 3 + 2]);
            colors = true;
        } else if (!memcmp(kind, "IDAT", 4)) {
            memmove(png + packed, data, size);
            packed += size;
        } else if (!memcmp(kind, "IEND", 4)) {
            ended = true;
        }
    }
    if (!colors || !inflate_all(png, packed, work, u->stride * h)) return PICTURE_BROKEN;

    // Undo the filters. Every kind we take has at most one byte per pixel.
    for (int y = 0; y < u->h; y++) {
        uint8_t *row = work + u->stride * (size_t)y, *above = y ? row - u->stride : NULL;
        if (row[0] > 4) return PICTURE_BROKEN;
        for (size_t x = 1; x < u->stride; x++) {
            int a = x > 1 ? row[x - 1] : 0, b = above ? above[x] : 0, c = above && x > 1 ? above[x - 1] : 0;
            int add = row[0] == 1 ? a : row[0] == 2 ? b : row[0] == 3 ? (a + b) / 2 : row[0] == 4 ? paeth(a, b, c) : 0;
            row[x] = (uint8_t)(row[x] + add);
        }
    }
    return PICTURE_OK;
}

static uint8_t pixel(const struct unpacked *u, const uint8_t *work, int x, int y) {
    const uint8_t *row = work + u->stride * (size_t)y + 1;
    int bit = x * u->depth, value = row[bit / 8] >> (8 - u->depth - bit % 8);
    return u->shade[value & ((1 << u->depth) - 1)];
}

static enum picture decode(uint8_t *png, size_t length, uint8_t *work, size_t work_size, uint8_t *out, int w, int h, bool turn) {
    struct unpacked u;
    enum picture result = unpack(png, length, work, work_size, &u);
    if (result != PICTURE_OK) return result;
    bool tall = turn && u.w == h && u.h == w;
    if (!tall && (u.w != w || u.h != h)) return PICTURE_WRONG_SIZE;
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x += 2) {
            uint8_t left = tall ? pixel(&u, work, h - 1 - y, x) : pixel(&u, work, x, y);
            uint8_t right = tall ? pixel(&u, work, h - 1 - y, x + 1) : pixel(&u, work, x + 1, y);
            *out++ = (uint8_t)(left << 4 | right);
        }
    return PICTURE_OK;
}

enum picture picture_decode(uint8_t *png, size_t length, uint8_t *work, size_t work_size, uint8_t *out, int w, int h) {
    return decode(png, length, work, work_size, out, w, h, false);
}

enum picture picture_for_panel(uint8_t *png, size_t length, uint8_t *work, size_t work_size, uint8_t *out) {
    return decode(png, length, work, work_size, out, PANEL_W, PANEL_H, true);
}

void picture_copy(const uint8_t *from, int from_w, int x, int y, int w, int h, uint8_t *to, int to_w, int to_x, int to_y) {
    for (int i = 0; i < h; i++)
        memcpy(to + (to_y + i) * (to_w / 2) + to_x / 2, from + (y + i) * (from_w / 2) + x / 2, (size_t)w / 2);
}
