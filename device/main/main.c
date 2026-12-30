// Wake up, ask the site if the calendar changed, draw it if so, and go back to sleep.
#include <string.h>

#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_sleep.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "hardware.h"
#include "logic.h"
#include "net.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "panel.h"
#include "picture.h"
#include "portal.h"

static const char TAG[] = "screen";
enum { LARGEST_FILE = 1536 * 1024, SETUP_MINUTES = 10, HOLD_MS = 5000 };

static RTC_DATA_ATTR struct memory memory;

#define EMBEDDED(name) \
    extern const uint8_t name##_start[] asm("_binary_" #name "_png_start"); \
    extern const uint8_t name##_end[] asm("_binary_" #name "_png_end")
EMBEDDED(setup); EMBEDDED(digits); EMBEDDED(no_wifi); EMBEDDED(no_site);
EMBEDDED(key_refused); EMBEDDED(wrong_size); EMBEDDED(low_battery);

// Where tools/draw_messages.py leaves room for the setup password.
enum { DIGIT_W = 96, DIGIT_H = 140, PASSWORD_X = 552, PASSWORD_Y = 800 };

static void *big(size_t size) {
    void *block = heap_caps_malloc(size, MALLOC_CAP_SPIRAM);
    if (!block) {
        ESP_LOGE(TAG, "Out of memory");
        sleep_now(60);
    }
    return block;
}

static bool show(const uint8_t *picture, bool flip) {
    panel_power(true);
    bool ok = panel_show(picture, flip);
    panel_power(false);
    return ok;
}

static bool decode_embedded(const uint8_t *start, const uint8_t *end, uint8_t *out, int w, int h) {
    size_t length = (size_t)(end - start);
    uint8_t *copy = big(length), *work = big(PICTURE_WORK);
    memcpy(copy, start, length);
    bool ok = picture_decode(copy, length, work, PICTURE_WORK, out, w, h) == PICTURE_OK;
    free(copy);
    free(work);
    return ok;
}

static void show_message(enum shown message, bool flip, const char *password) {
    const uint8_t *start = NULL, *end = NULL;
    switch (message) {
        case SETUP: start = setup_start, end = setup_end; break;
        case NO_WIFI: start = no_wifi_start, end = no_wifi_end; break;
        case NO_SITE: start = no_site_start, end = no_site_end; break;
        case KEY_REFUSED: start = key_refused_start, end = key_refused_end; break;
        case WRONG_SIZE: start = wrong_size_start, end = wrong_size_end; break;
        case LOW_BATTERY: start = low_battery_start, end = low_battery_end; break;
        default: return;
    }
    uint8_t *picture = big(PANEL_BYTES);
    bool ok = decode_embedded(start, end, picture, PANEL_W, PANEL_H);
    if (ok && password) {
        uint8_t *digits = big(DIGIT_W * 10 / 2 * DIGIT_H);
        ok = decode_embedded(digits_start, digits_end, digits, DIGIT_W * 10, DIGIT_H);
        for (int i = 0; ok && password[i]; i++)
            picture_copy(digits, DIGIT_W * 10, (password[i] - '0') * DIGIT_W, 0, DIGIT_W, DIGIT_H,
                         picture, PANEL_W, PASSWORD_X + i * DIGIT_W, PASSWORD_Y);
        free(digits);
    }
    if (ok && show(picture, flip)) {
        memory.shown = message;
        memory.etag[0] = 0;
    }
    free(picture);
}

static bool load_settings(struct settings *s) {
    nvs_handle_t nvs;
    size_t size = sizeof *s;
    memset(s, 0, sizeof *s);
    if (nvs_open("screen", NVS_READONLY, &nvs) != ESP_OK) return false;
    bool ok = nvs_get_blob(nvs, "settings", s, &size) == ESP_OK && size == sizeof *s && s->minutes;
    nvs_close(nvs);
    if (!ok) memset(s, 0, sizeof *s);
    return ok;
}

static void save_settings(const struct settings *s) {
    nvs_handle_t nvs;
    ESP_ERROR_CHECK(nvs_open("screen", NVS_READWRITE, &nvs));
    ESP_ERROR_CHECK(nvs_set_blob(nvs, "settings", s, sizeof *s));
    ESP_ERROR_CHECK(nvs_commit(nvs));
    nvs_close(nvs);
}

// Made up once per screen, so a setup picture that's still up keeps working.
static void setup_password(char password[9]) {
    nvs_handle_t nvs;
    size_t size = 9;
    ESP_ERROR_CHECK(nvs_open("screen", NVS_READWRITE, &nvs));
    if (nvs_get_str(nvs, "password", password, &size) != ESP_OK) {
        for (int i = 0; i < 8; i++) password[i] = (char)('0' + esp_random() % 10);
        password[8] = 0;
        nvs_set_str(nvs, "password", password);
        nvs_commit(nvs);
    }
    nvs_close(nvs);
}

static void set_up(struct settings *settings, bool configured) {
    char password[9];
    wifi_start();
    setup_password(password);  // after the radio's on, which is where good random numbers come from
    portal_start(password, settings);
    if (memory.shown != SETUP) show_message(SETUP, settings->flip, password);
    if (portal_wait(settings, SETUP_MINUTES)) {
        save_settings(settings);
    } else if (!configured) {
        sleep_now(0);  // the picture says to press a button
    }
    esp_restart();  // which also forgets `memory`, so the calendar gets drawn
}

static bool held_button(void) {
    for (int waited = 0; waited < HOLD_MS; waited += 20) {
        if (!button_down()) return false;
        panel_wait(20);
    }
    light(true);  // time to let go
    return true;
}

static void blink(int times) {
    for (int i = 0; i < times * 2; i++) {
        light(i % 2 == 0);
        panel_wait(150);
    }
}

static void took_too_long(void *arg) {
    ESP_LOGE(TAG, "This is taking too long");
    sleep_now(60);
}

static enum outcome update(const struct settings *settings) {
    wifi_start();
    if (!wifi_join(settings, &memory.wifi_channel)) {
        wifi_stop();
        return FAILED_WIFI;
    }
    char etag[sizeof memory.etag] = "";
    if (memory.shown == CALENDAR) strcpy(etag, memory.etag);
    size_t length = 0;
    uint8_t *file = big(LARGEST_FILE);
    enum outcome outcome = fetch_picture(settings, etag, sizeof etag, file, LARGEST_FILE, &length);
    wifi_stop();  // drawing doesn't need it
    if (outcome == GOT_PICTURE) {
        uint8_t *work = big(PICTURE_WORK), *picture = big(PANEL_BYTES);
        enum picture made = picture_for_panel(file, length, work, PICTURE_WORK, picture);
        if (made != PICTURE_OK) {
            outcome = made == PICTURE_WRONG_SIZE ? FAILED_SIZE : FAILED_SITE;
        } else {
            memory.etag[0] = 0;  // so a drawing that goes wrong is tried again next time
            if (show(picture, settings->flip)) {
                memory.shown = CALENDAR;
                strcpy(memory.etag, etag);
            }
        }
        free(work);
        free(picture);
    }
    free(file);
    return outcome;
}

void app_main(void) {
    hardware_start();
    bool pressed = esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_EXT1;
    esp_err_t error = nvs_flash_init();
    if (error == ESP_ERR_NVS_NO_FREE_PAGES || error == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        error = nvs_flash_init();
    }
    ESP_ERROR_CHECK(error);

    int battery = battery_millivolts();
    ESP_LOGI(TAG, "Battery %d mV", battery);
    if (battery_low(battery, memory.shown == LOW_BATTERY)) {
        struct settings settings;
        load_settings(&settings);
        if (memory.shown != LOW_BATTERY) show_message(LOW_BATTERY, settings.flip, NULL);
        sleep_now(6 * 60);
    }

    struct settings settings;
    bool configured = load_settings(&settings);
    if (!configured || held_button()) set_up(&settings, configured);

    esp_timer_handle_t limit;
    const esp_timer_create_args_t too_long = {.callback = took_too_long, .name = "limit"};
    ESP_ERROR_CHECK(esp_timer_create(&too_long, &limit));
    ESP_ERROR_CHECK(esp_timer_start_once(limit, 150 * 1000000));

    if (pressed) blink(1);
    enum outcome outcome = update(&settings);
    struct plan plan = plan_next(&memory, outcome, settings.minutes);
    if (plan.message != NOTHING) show_message(plan.message, settings.flip, NULL);
    else if (pressed && outcome != GOT_PICTURE && outcome != SAME_PICTURE) blink(3);
    sleep_now(plan.sleep_minutes);
}
