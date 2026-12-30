// The reTerminal E1003's pins, power, light, buttons and battery.
#pragma once
#include <stdbool.h>
#include <stdint.h>

void hardware_start(void);
void panel_power(bool on);
void light(bool on);
bool button_down(void);
int battery_millivolts(void);

// Sleeps until a button is pressed, or for `minutes` if that isn't 0. Waking up starts the program again.
void sleep_now(uint32_t minutes) __attribute__((noreturn));
