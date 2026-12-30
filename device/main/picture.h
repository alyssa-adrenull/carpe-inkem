// Turns the PNG from the site into the panel's own format: 4 bits per pixel, 0 black to 15 white,
// the left pixel in the high half of each byte.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum { PANEL_W = 1872, PANEL_H = 1404, PANEL_BYTES = PANEL_W / 2 * PANEL_H };
enum { PICTURE_WORK = (PANEL_W + 1) * (PANEL_H + 1) + PANEL_H };  // enough for either way up

enum picture { PICTURE_OK, PICTURE_BROKEN, PICTURE_WRONG_SIZE };

// `png` gets overwritten. `work` holds the unpacked file, and `out` w/2*h bytes.
enum picture picture_decode(uint8_t *png, size_t length, uint8_t *work, size_t work_size, uint8_t *out, int w, int h);

// The calendar: a wide picture as it is, or a tall one turned onto its side.
enum picture picture_for_panel(uint8_t *png, size_t length, uint8_t *work, size_t work_size, uint8_t *out);

// Copies part of one picture into another. Every x and w is even.
void picture_copy(const uint8_t *from, int from_w, int x, int y, int w, int h, uint8_t *to, int to_w, int to_x, int to_y);
