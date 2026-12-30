#include "portal.h"

#include <stdlib.h>
#include <string.h>

#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "lwip/sockets.h"

static const char TAG[] = "portal";
#define HOME "http://192.168.4.1/"

extern const char page_start[] asm("_binary_setup_html_start");
static char networks[2048] = "[";
static struct settings current;
static SemaphoreHandle_t saved;

static void find_networks(void) {
    uint16_t count = 24;
    wifi_ap_record_t *found = calloc(count, sizeof *found);
    size_t used = 1;
    if (found && esp_wifi_scan_start(NULL, true) == ESP_OK && esp_wifi_scan_get_ap_records(&count, found) == ESP_OK)
        for (int i = 0; i < count; i++) {
            bool seen = !found[i].ssid[0];
            for (int j = 0; j < i; j++) seen |= !strcmp((char *)found[i].ssid, (char *)found[j].ssid);
            if (seen) continue;
            size_t start = used;
            if (used > 1) networks[used++] = ',';
            if (!json_string((char *)found[i].ssid, networks + used, sizeof networks - used - 2)) {
                used = start;
                break;
            }
            used += strlen(networks + used);
        }
    strcpy(networks + used, "]");
    free(found);
}

// Answers every name with this screen's address, which makes phones open the setup page by themselves.
static void name_server(void *arg) {
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in here = {.sin_family = AF_INET, .sin_port = htons(53), .sin_addr.s_addr = htonl(INADDR_ANY)};
    if (s < 0 || bind(s, (struct sockaddr *)&here, sizeof here)) vTaskDelete(NULL);
    for (;;) {
        uint8_t m[512];
        struct sockaddr_in from;
        socklen_t from_size = sizeof from;
        int n = recvfrom(s, m, sizeof m - 16, 0, (struct sockaddr *)&from, &from_size);
        if (n < 17 || m[2] & 0x80 || m[4] || m[5] != 1) continue;
        int end = 12;
        while (end < n && m[end]) end += m[end] + 1;
        end += 5;
        if (end > n) continue;
        bool wants_address = m[end - 4] == 0 && m[end - 3] == 1;
        m[2] = 0x84, m[3] = 0;
        m[6] = 0, m[7] = wants_address;
        memset(m + 8, 0, 4);
        if (wants_address) {
            static const uint8_t answer[16] = {0xc0, 12, 0, 1, 0, 1, 0, 0, 0, 10, 0, 4, 192, 168, 4, 1};
            memcpy(m + end, answer, 16);
            end += 16;
        }
        sendto(s, m, end, 0, (struct sockaddr *)&from, from_size);
    }
}

static esp_err_t get_page(httpd_req_t *r) {
    httpd_resp_set_type(r, "text/html; charset=utf-8");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_sendstr(r, page_start);
}

static esp_err_t get_state(httpd_req_t *r) {
    char ssid[220], rest[80];
    if (!json_string(current.ssid, ssid, sizeof ssid)) strcpy(ssid, "\"\"");
    snprintf(rest, sizeof rest, ",\"minutes\":%u,\"flip\":%s,\"networks\":", current.minutes, current.flip ? "true" : "false");
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    httpd_resp_sendstr_chunk(r, "{\"ssid\":");
    httpd_resp_sendstr_chunk(r, ssid);
    httpd_resp_sendstr_chunk(r, rest);
    httpd_resp_sendstr_chunk(r, networks);
    httpd_resp_sendstr_chunk(r, "}");
    return httpd_resp_sendstr_chunk(r, NULL);
}

static esp_err_t refuse(httpd_req_t *r, const char *why) {
    httpd_resp_set_status(r, "400 Bad Request");
    httpd_resp_set_type(r, "text/plain");
    return httpd_resp_sendstr(r, why);
}

static esp_err_t post_save(httpd_req_t *r) {
    static char body[2048], address[400];
    size_t got = 0;
    if (r->content_len >= sizeof body) return refuse(r, "That's too long.");
    while (got < r->content_len) {
        int n = httpd_req_recv(r, body + got, r->content_len - got);
        if (n <= 0) return ESP_FAIL;
        got += (size_t)n;
    }
    body[got] = 0;

    struct settings next = current;
    char text[8], password[65];
    if (!form_field(body, "ssid", next.ssid, sizeof next.ssid) || !next.ssid[0]) return refuse(r, "Pick your Wi-Fi network.");
    if (!form_field(body, "password", password, sizeof password)) return refuse(r, "That Wi-Fi password is too long.");
    // Left empty, the password stays as it was, unless this is another network.
    if (password[0] || strcmp(next.ssid, current.ssid)) strcpy(next.password, password);
    if (next.password[0] && strlen(next.password) < 8) return refuse(r, "Wi-Fi passwords have at least 8 characters.");
    if (!form_field(body, "address", address, sizeof address)) return refuse(r, "That address is too long.");
    if ((address[0] || !current.key[0]) && !parse_address(address, &next))
        return refuse(r, "That isn't the screen's address. It starts with https:// and has screen.png?key= in it.");
    next.minutes = form_field(body, "minutes", text, sizeof text) ? (uint16_t)atoi(text) : 0;
    if (next.minutes < 5 || next.minutes > 1440) return refuse(r, "Pick how often to check.");
    next.flip = form_field(body, "flip", text, sizeof text);

    httpd_resp_sendstr(r, "ok");
    current = next;
    xSemaphoreGive(saved);
    return ESP_OK;
}

static esp_err_t go_home(httpd_req_t *r, httpd_err_code_t error) {
    httpd_resp_set_status(r, "302 Found");
    httpd_resp_set_hdr(r, "Location", HOME);
    return httpd_resp_sendstr(r, "Carpe Inkem setup");  // iPhones want some text here
}

void portal_start(const char *password, const struct settings *now) {
    current = *now;
    if (!current.minutes) current.minutes = 30;
    saved = xSemaphoreCreateBinary();
    esp_netif_create_default_wifi_ap();
    wifi_config_t config = {.ap = {.ssid = SETUP_NAME, .channel = 1, .authmode = WIFI_AUTH_WPA2_PSK, .max_connection = 4}};
    strlcpy((char *)config.ap.password, password, sizeof config.ap.password);
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_APSTA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &config));
    ESP_ERROR_CHECK(esp_wifi_start());
    find_networks();
    xTaskCreate(name_server, "names", 4096, NULL, 5, NULL);

    httpd_handle_t server;
    httpd_config_t http = HTTPD_DEFAULT_CONFIG();
    http.stack_size = 8192;
    http.lru_purge_enable = true;
    ESP_ERROR_CHECK(httpd_start(&server, &http));
    const httpd_uri_t pages[] = {
        {.uri = "/", .method = HTTP_GET, .handler = get_page},
        {.uri = "/state", .method = HTTP_GET, .handler = get_state},
        {.uri = "/save", .method = HTTP_POST, .handler = post_save},
    };
    for (size_t i = 0; i < sizeof pages / sizeof *pages; i++) httpd_register_uri_handler(server, &pages[i]);
    httpd_register_err_handler(server, HTTPD_404_NOT_FOUND, go_home);
    ESP_LOGI(TAG, "Setup is open");
}

bool portal_wait(struct settings *settings, int minutes) {
    if (!xSemaphoreTake(saved, pdMS_TO_TICKS(minutes * 60 * 1000))) return false;
    vTaskDelay(pdMS_TO_TICKS(2000));  // let the answer reach the phone
    *settings = current;
    return true;
}
