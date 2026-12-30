// The IT8951, the chip that drives the reTerminal E1003's 10.3 inch panel.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// Draws a whole picture (see picture.h). The panel must have power. False if the chip doesn't answer.
bool panel_show(const uint8_t *picture, bool flip);

// What it needs from the board. hardware.c has the real ones, tests/fake_panel.c the pretend ones.
void panel_select(bool on);
void panel_reset(bool on);
bool panel_ready(void);
void panel_speed(bool fast);
void panel_send(const uint8_t *data, size_t length);
void panel_receive(uint8_t *data, size_t length);
void panel_wait(int ms);
