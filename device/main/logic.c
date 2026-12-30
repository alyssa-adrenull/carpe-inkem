#include "logic.h"

#include <ctype.h>
#include <stdio.h>
#include <string.h>

#define LONGEST_RETRY 120           // minutes
#define TOO_OLD (24 * 60)           // minutes until an old calendar is replaced by a message
#define BATTERY_EMPTY 3450          // millivolts
#define BATTERY_ENOUGH 3650

struct plan plan_next(struct memory *m, enum outcome outcome, uint16_t minutes) {
    struct plan plan = {NOTHING, minutes};
    if (outcome == GOT_PICTURE || outcome == SAME_PICTURE) {
        m->failures = 0;
        m->stale_minutes = 0;
        return plan;
    }
    // Wait longer after each failure in a row, so a router that's off for a week doesn't empty the battery.
    uint32_t longest = minutes > LONGEST_RETRY ? minutes : LONGEST_RETRY;
    plan.sleep_minutes = (uint32_t)minutes << (m->failures < 4 ? m->failures : 4);
    if (plan.sleep_minutes > longest) plan.sleep_minutes = longest;
    if (m->failures < 255) m->failures++;

    enum shown message = outcome == FAILED_WIFI ? NO_WIFI
                       : outcome == FAILED_KEY  ? KEY_REFUSED
                       : outcome == FAILED_SIZE ? WRONG_SIZE
                                                : NO_SITE;
    // The last two need someone to change something. The others often fix themselves,
    // so the calendar stays up for a day first.
    bool now = message == KEY_REFUSED || message == WRONG_SIZE;
    if (m->shown != message && (now || m->shown != CALENDAR || m->stale_minutes >= TOO_OLD)) plan.message = message;
    m->stale_minutes += plan.sleep_minutes;
    return plan;
}

bool battery_low(int millivolts, bool was_low) {
    if (millivolts < 2500) return false;  // no battery in there, so it's running from USB
    return millivolts < (was_low ? BATTERY_ENOUGH : BATTERY_EMPTY);
}

bool parse_address(const char *address, struct settings *to) {
    static const char path[] = "/screen.png?key=";
    while (isspace((unsigned char)*address)) address++;
    size_t scheme = !strncmp(address, "https://", 8) ? 8 : !strncmp(address, "http://", 7) ? 7 : 0;
    const char *at = strstr(address, path);
    if (!scheme || !at || at <= address + scheme) return false;
    size_t url = (size_t)(at - address) + strlen("/screen.png");
    const char *key = at + strlen(path);
    size_t length = 0;
    while (isalnum((unsigned char)key[length]) || key[length] == '-' || key[length] == '_') length++;
    const char *rest = key + length;
    while (isspace((unsigned char)*rest)) rest++;
    if (*rest || !length || length >= sizeof to->key || url >= sizeof to->url) return false;
    for (size_t i = 0; i < url; i++)
        if (address[i] <= ' ' || address[i] == 127) return false;
    memcpy(to->url, address, url);
    to->url[url] = 0;
    memcpy(to->key, key, length);
    to->key[length] = 0;
    return true;
}

static int hex(char c) {
    return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
}

bool form_field(const char *body, const char *name, char *to, size_t size) {
    size_t length = strlen(name);
    for (const char *p = body; p; p = strchr(p, '&') ? strchr(p, '&') + 1 : NULL) {
        if (strncmp(p, name, length) || p[length] != '=') continue;
        size_t used = 0;
        for (p += length + 1; *p && *p != '&'; p++) {
            char c = *p;
            if (c == '+') {
                c = ' ';
            } else if (c == '%') {
                if (hex(p[1]) < 0 || hex(p[2]) < 0) return false;
                c = (char)(hex(p[1]) << 4 | hex(p[2]));
                p += 2;
            }
            if (!c || used + 1 >= size) return false;
            to[used++] = c;
        }
        to[used] = 0;
        return true;
    }
    return false;
}

bool json_string(const char *text, char *to, size_t size) {
    size_t used = 0;
    if (size < 3) return false;
    to[used++] = '"';
    for (; *text; text++) {
        unsigned char c = (unsigned char)*text;
        bool escape = c < 0x20 || c == '"' || c == '\\' || c == '<';
        if (used + (escape ? 6 : 1) + 2 > size) return false;
        if (escape) used += (size_t)sprintf(to + used, "\\u%04x", c);
        else to[used++] = (char)c;
    }
    to[used++] = '"';
    to[used] = 0;
    return true;
}
