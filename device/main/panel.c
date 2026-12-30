#include "panel.h"

#include <string.h>

#include "picture.h"

#ifdef ESP_PLATFORM
#include "esp_log.h"
#else
#include <stdio.h>
#define ESP_LOGI(tag, ...) ((void)tag, printf(__VA_ARGS__), printf("\n"))
#define ESP_LOGE ESP_LOGI
#define ESP_LOGW ESP_LOGI
#endif
static const char TAG[] = "panel";

// The first word of each transfer says what follows.
enum { TO_COMMAND = 0x6000, TO_WRITE = 0x0000, TO_READ = 0x1000 };
enum {
    RUN = 0x0001, SLEEP = 0x0003, READ_REGISTER = 0x0010, WRITE_REGISTER = 0x0011,
    LOAD_AREA = 0x0021, LOAD_END = 0x0022,
    // Seeed's panel is reported to ignore 0x0037, the version of this that takes a memory address.
    DISPLAY_AREA = 0x0034,
    VCOM = 0x0039, TEMPERATURE = 0x0040, DEVICE_INFO = 0x0302,
};
enum { PACKED_WRITES = 0x0004, LOAD_ADDRESS = 0x0208, ENGINE_BUSY = 0x1224 };
enum { MODE_CLEAR = 0, MODE_GRAY16 = 2 };
enum { BIG_ENDIAN_4BPP = 1 << 8 | 2 << 4 };

#define PANEL_VCOM 1400  // -1.40 V, the panel's drive voltage, in millivolts
#define ROOM_CELSIUS 25  // it has no sensor of its own, and won't draw grays until it's told

static bool stuck;  // it stopped answering, so skip the rest

static void wait_ready(void) {
    for (int waited = 0; !stuck && !panel_ready(); waited++) {
        if (waited >= 3000) {
            ESP_LOGE(TAG, "The panel stopped answering");
            stuck = true;
        }
        panel_wait(1);
    }
}

static void send_word(uint16_t word) {
    uint8_t bytes[2] = {(uint8_t)(word >> 8), (uint8_t)word};
    panel_send(bytes, 2);
}

static void begin(uint16_t kind) {
    wait_ready();
    panel_select(true);
    send_word(kind);
    wait_ready();
}

static void command(uint16_t code) {
    if (stuck) return;
    begin(TO_COMMAND);
    send_word(code);
    panel_select(false);
}

static void write_words(const uint16_t *words, int count) {
    if (stuck) return;
    begin(TO_WRITE);
    for (int i = 0; i < count; i++) send_word(words[i]);
    panel_select(false);
}

static void read_words(uint16_t *words, int count) {
    memset(words, 0, (size_t)count * 2);
    if (stuck) return;
    begin(TO_READ);
    send_word(0);  // the chip needs one word of time first
    wait_ready();
    for (int i = 0; i < count; i++) {
        uint8_t bytes[2] = {0, 0};
        panel_receive(bytes, 2);
        words[i] = (uint16_t)(bytes[0] << 8 | bytes[1]);
    }
    panel_select(false);
}

static void set_register(uint16_t which, uint16_t value) {
    command(WRITE_REGISTER);
    write_words((uint16_t[]){which, value}, 2);
}

static uint16_t get_register(uint16_t which) {
    uint16_t value;
    command(READ_REGISTER);
    write_words(&which, 1);
    read_words(&value, 1);
    return value;
}

static uint16_t get_vcom(void) {
    uint16_t value;
    command(VCOM);
    write_words((uint16_t[]){0}, 1);
    read_words(&value, 1);
    return value;
}

static bool start(uint32_t *memory) {
    stuck = false;
    panel_select(false);
    panel_speed(false);
    panel_reset(true);
    panel_wait(20);
    panel_reset(false);
    panel_wait(300);
    command(RUN);
    panel_wait(10);
    set_register(PACKED_WRITES, 1);

    uint16_t info[20];  // width, height, memory address (low, high), versions
    for (int attempt = 0; ; attempt++) {
        command(DEVICE_INFO);
        read_words(info, 20);
        if (stuck) return false;
        if (info[0] == PANEL_W && info[1] == PANEL_H) break;
        ESP_LOGW(TAG, "Expected a %dx%d panel, got %ux%u", PANEL_W, PANEL_H, info[0], info[1]);
        if (attempt == 4) return false;
        panel_wait(100);
    }
    *memory = (uint32_t)info[3] << 16 | info[2];

    // Which of the two ways of setting it works depends on the chip's version.
    for (uint16_t way = 1; way <= 2 && get_vcom() != PANEL_VCOM; way++) {
        command(VCOM);
        write_words((uint16_t[]){way, PANEL_VCOM}, 2);
    }
    ESP_LOGI(TAG, "Found, vcom %u", get_vcom());
    command(TEMPERATURE);
    write_words((uint16_t[]){1, ROOM_CELSIUS}, 2);
    return !stuck;
}

// NULL for all white.
static void load(const uint8_t *picture, bool flip, uint32_t memory) {
    static uint8_t row[PANEL_W / 2] __attribute__((aligned(4)));
    set_register(LOAD_ADDRESS + 2, (uint16_t)(memory >> 16));
    set_register(LOAD_ADDRESS, (uint16_t)memory);
    command(LOAD_AREA);
    write_words((uint16_t[]){BIG_ENDIAN_4BPP, 0, 0, PANEL_W, PANEL_H}, 5);
    if (stuck) return;
    panel_speed(true);
    memset(row, 0xff, sizeof row);
    for (int y = 0; y < PANEL_H && !stuck; y++) {
        if (y % 16 == 0) {  // let it catch up now and then
            panel_select(false);
            begin(TO_WRITE);
        }
        if (picture) {
            // The panel's columns run right to left. Upside down, that cancels out and the rows swap instead.
            const uint8_t *from = picture + (flip ? PANEL_H - 1 - y : y) * (int)sizeof row;
            if (flip) memcpy(row, from, sizeof row);
            else for (size_t x = 0; x < sizeof row; x++) {
                uint8_t pair = from[sizeof row - 1 - x];
                row[x] = (uint8_t)(pair << 4 | pair >> 4);
            }
        }
        panel_send(row, sizeof row);
    }
    panel_select(false);
    panel_speed(false);
    command(LOAD_END);
}

static void draw(uint16_t mode) {
    command(DISPLAY_AREA);
    write_words((uint16_t[]){0, 0, PANEL_W, PANEL_H, mode}, 5);
    // It takes a moment to begin, and then seconds to finish.
    bool began = false;
    for (int waited = 0; !stuck; waited += 10) {
        bool busy = get_register(ENGINE_BUSY) != 0;
        began |= busy;
        if (!busy && (began || waited >= 1000)) break;
        if (waited >= 20000) {
            ESP_LOGE(TAG, "Drawing never finished");
            stuck = true;
        }
        panel_wait(10);
    }
    if (!began) ESP_LOGW(TAG, "The panel didn't say it was drawing (mode %u)", mode);
}

bool panel_show(const uint8_t *picture, bool flip) {
    uint32_t memory;
    if (!start(&memory)) return false;
    // It was switched off since the last picture and doesn't know what's on the
    // glass, so clear that first or it would show through.
    load(NULL, false, memory);
    draw(MODE_CLEAR);
    load(picture, flip, memory);
    draw(MODE_GRAY16);
    command(SLEEP);
    return !stuck;
}
