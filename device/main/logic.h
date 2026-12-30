// The decisions: reading the setup form, and what to show and when to wake up next.
// Nothing here touches the hardware, so tests/test_device.py can run it on any computer.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

struct settings {
    char ssid[33];
    char password[65];
    char url[200];  // without the key, which is sent separately
    char key[100];
    uint16_t minutes;  // between checks
    bool flip;         // upside down
};

enum shown { NOTHING, CALENDAR, SETUP, NO_WIFI, NO_SITE, KEY_REFUSED, WRONG_SIZE, LOW_BATTERY };

enum outcome { GOT_PICTURE, SAME_PICTURE, FAILED_WIFI, FAILED_SITE, FAILED_KEY, FAILED_SIZE };

// Kept while the screen sleeps, and lost when it's switched off.
struct memory {
    char etag[80];  // of the picture on the screen
    uint8_t shown;
    uint8_t failures;        // in a row
    uint32_t stale_minutes;  // since the last answer from the site
    uint8_t wifi_channel;
};

struct plan {
    enum shown message;  // to draw now, or NOTHING to leave the screen as it is
    uint32_t sleep_minutes;
};

struct plan plan_next(struct memory *memory, enum outcome outcome, uint16_t minutes);

// Is the battery too low to go on? It has to charge a bit before the answer changes back.
bool battery_low(int millivolts, bool was_low);

// Splits the address the Screen page shows into the part before the key, and the key.
bool parse_address(const char *address, struct settings *to);

// One field of a submitted form. False if it's missing or doesn't fit.
bool form_field(const char *body, const char *name, char *to, size_t size);

// Text as a JSON string, with its quotes. False if it doesn't fit.
bool json_string(const char *text, char *to, size_t size);
