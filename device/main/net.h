#pragma once
#include "logic.h"

void wifi_start(void);
bool wifi_join(const struct settings *settings, uint8_t *channel);
void wifi_stop(void);

// Asks the site for the picture. `etag` is that of the one on the screen, or empty, and gets the new one's.
enum outcome fetch_picture(const struct settings *settings, char *etag, size_t etag_size,
                           uint8_t *to, size_t size, size_t *length);
