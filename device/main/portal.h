#pragma once
#include "logic.h"

#define SETUP_NAME "Carpe Inkem"

// Opens the screen's own Wi-Fi with the setup page on it. `password` is 8 digits.
void portal_start(const char *password, const struct settings *now);

// Waits until settings are sent. False if nobody does for `minutes`.
bool portal_wait(struct settings *settings, int minutes);
