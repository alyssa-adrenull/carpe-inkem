#include "net.h"

#include <string.h>
#include <strings.h>

#include "esp_crt_bundle.h"
#include "esp_event.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"

static const char TAG[] = "net";
static EventGroupHandle_t events;
enum { ONLINE = 1, GAVE_UP = 2 };

static void on_event(void *arg, esp_event_base_t base, int32_t id, void *data) {
    static int tries;
    if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        xEventGroupSetBits(events, ONLINE);
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        ESP_LOGW(TAG, "Wi-Fi said no, reason %d", ((wifi_event_sta_disconnected_t *)data)->reason);
        if (++tries < 4) esp_wifi_connect();
        else xEventGroupSetBits(events, GAVE_UP);
    }
}

void wifi_start(void) {
    events = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();
    wifi_init_config_t config = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&config));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));  // our own settings hold the password
}

bool wifi_join(const struct settings *s, uint8_t *channel) {
    esp_event_handler_register(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, on_event, NULL);
    esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_event, NULL);
    wifi_config_t config = {.sta = {
        .channel = *channel,  // where it was last time, which is quicker
        .threshold.authmode = s->password[0] ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN,
        .sae_pwe_h2e = WPA3_SAE_PWE_BOTH,
    }};
    memcpy(config.sta.ssid, s->ssid, strnlen(s->ssid, sizeof config.sta.ssid));
    memcpy(config.sta.password, s->password, strnlen(s->password, sizeof config.sta.password));
    if (esp_wifi_set_mode(WIFI_MODE_STA) != ESP_OK || esp_wifi_set_config(WIFI_IF_STA, &config) != ESP_OK
        || esp_wifi_start() != ESP_OK || esp_wifi_connect() != ESP_OK) return false;
    EventBits_t got = xEventGroupWaitBits(events, ONLINE | GAVE_UP, false, false, pdMS_TO_TICKS(25000));
    wifi_ap_record_t ap;
    bool online = got & ONLINE;
    *channel = online && esp_wifi_sta_get_ap_info(&ap) == ESP_OK ? ap.primary : 0;
    return online;
}

void wifi_stop(void) {
    esp_event_handler_unregister(WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, on_event);
    esp_wifi_stop();
}

struct reply { char etag[80]; };

static esp_err_t on_http(esp_http_client_event_t *event) {
    struct reply *reply = event->user_data;
    if (event->event_id == HTTP_EVENT_ON_HEADER && !strcasecmp(event->header_key, "ETag")
        && strlen(event->header_value) < sizeof reply->etag) strcpy(reply->etag, event->header_value);
    return ESP_OK;
}

enum outcome fetch_picture(const struct settings *s, char *etag, size_t etag_size, uint8_t *to, size_t size, size_t *length) {
    struct reply reply = {0};
    esp_http_client_config_t config = {
        .url = s->url, .event_handler = on_http, .user_data = &reply, .timeout_ms = 20000,
        .crt_bundle_attach = esp_crt_bundle_attach, .user_agent = "carpe-inkem-screen",
        .disable_auto_redirect = true,  // the key is only for the site it was made on
    };
    esp_http_client_handle_t http = esp_http_client_init(&config);
    if (!http) return FAILED_SITE;
    esp_http_client_set_header(http, "X-Screen-Key", s->key);
    if (etag[0]) esp_http_client_set_header(http, "If-None-Match", etag);

    enum outcome outcome = FAILED_SITE;
    if (esp_http_client_open(http, 0) == ESP_OK && esp_http_client_fetch_headers(http) >= 0) {
        int status = esp_http_client_get_status_code(http);
        ESP_LOGI(TAG, "The site answered %d", status);
        if (status == 304 && etag[0]) {
            outcome = SAME_PICTURE;
        } else if (status == 403) {
            outcome = FAILED_KEY;
        } else if (status == 200) {
            int got = 0;
            *length = 0;
            while (*length < size && (got = esp_http_client_read(http, (char *)to + *length, (int)(size - *length))) > 0)
                *length += (size_t)got;
            if (got >= 0 && *length < size && esp_http_client_is_complete_data_received(http)) {
                strlcpy(etag, reply.etag, etag_size);
                outcome = GOT_PICTURE;
            }
        }
    }
    esp_http_client_cleanup(http);
    return outcome;
}
