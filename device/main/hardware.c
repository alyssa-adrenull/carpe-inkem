#include "hardware.h"

#include "driver/gpio.h"
#include "driver/rtc_io.h"
#include "driver/spi_master.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "esp_sleep.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "panel.h"
#include "picture.h"

static const char TAG[] = "hardware";

enum {
    PIN_BATTERY = GPIO_NUM_1,
    PIN_GREEN = GPIO_NUM_3, PIN_WHITE_1 = GPIO_NUM_4, PIN_WHITE_2 = GPIO_NUM_5,
    PIN_CLOCK = GPIO_NUM_7, PIN_FROM_PANEL = GPIO_NUM_8, PIN_TO_PANEL = GPIO_NUM_9, PIN_SELECT = GPIO_NUM_10,
    PIN_GLASS_POWER = GPIO_NUM_11, PIN_RESET = GPIO_NUM_12, PIN_READY = GPIO_NUM_13,
    PIN_LIGHT = GPIO_NUM_16,  // on when low
    PIN_CHIP_POWER = GPIO_NUM_21,
    PIN_MICROPHONE_POWER = GPIO_NUM_38, PIN_CARD_POWER = GPIO_NUM_39, PIN_BATTERY_POWER = GPIO_NUM_40,
    PIN_TOUCH_RESET = GPIO_NUM_48,
};
static const gpio_num_t buttons[] = {PIN_GREEN, PIN_WHITE_1, PIN_WHITE_2};

// Parts that keep drawing power through the night unless they're held off:
// https://github.com/usetrmnl/trmnl-firmware/issues/572
static const gpio_num_t off_while_asleep[] = {
    PIN_GLASS_POWER, PIN_CHIP_POWER, PIN_MICROPHONE_POWER, PIN_CARD_POWER, PIN_BATTERY_POWER, PIN_TOUCH_RESET,
};
#define COUNT(list) (sizeof list / sizeof *list)

static spi_device_handle_t slow, fast, bus;

static void output(gpio_num_t pin, int level) {
    gpio_reset_pin(pin);
    gpio_set_pull_mode(pin, GPIO_FLOATING);
    gpio_set_level(pin, level);
    gpio_set_direction(pin, GPIO_MODE_OUTPUT);
}

void hardware_start(void) {
    // Until the holds from the last sleep are released, these pins ignore us.
    gpio_deep_sleep_hold_dis();
    for (size_t i = 0; i < COUNT(off_while_asleep); i++) {
        output(off_while_asleep[i], 0);
        gpio_hold_dis(off_while_asleep[i]);
    }
    output(PIN_LIGHT, 1);
    for (size_t i = 0; i < COUNT(buttons); i++) {
        rtc_gpio_deinit(buttons[i]);
        gpio_reset_pin(buttons[i]);
        gpio_set_direction(buttons[i], GPIO_MODE_INPUT);
        gpio_set_pull_mode(buttons[i], GPIO_PULLUP_ONLY);
    }
}

void panel_power(bool on) {
    static bool ready;
    if (!on) {
        gpio_set_level(PIN_GLASS_POWER, 0);
        gpio_set_level(PIN_SELECT, 0);  // or these feed the chip through the back door
        gpio_set_level(PIN_RESET, 0);
        gpio_set_level(PIN_CHIP_POWER, 0);
        return;
    }
    if (!ready) {
        ready = true;
        output(PIN_SELECT, 0);
        output(PIN_RESET, 0);
        gpio_reset_pin(PIN_READY);
        gpio_set_direction(PIN_READY, GPIO_MODE_INPUT);
        gpio_set_pull_mode(PIN_READY, GPIO_FLOATING);
        spi_bus_config_t pins = {
            .sclk_io_num = PIN_CLOCK, .miso_io_num = PIN_FROM_PANEL, .mosi_io_num = PIN_TO_PANEL,
            .quadwp_io_num = -1, .quadhd_io_num = -1, .max_transfer_sz = PANEL_W / 2,
        };
        ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &pins, SPI_DMA_CH_AUTO));
        spi_device_interface_config_t device = {.clock_speed_hz = 1000 * 1000, .spics_io_num = -1, .queue_size = 1};
        ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &device, &slow));
        device.clock_speed_hz = 20 * 1000 * 1000;
        ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST, &device, &fast));
        bus = slow;
    }
    gpio_set_level(PIN_CHIP_POWER, 1);
    gpio_set_level(PIN_GLASS_POWER, 1);
    panel_wait(100);
}

void panel_select(bool on) { gpio_set_level(PIN_SELECT, !on); }
void panel_reset(bool on) { gpio_set_level(PIN_RESET, !on); }
bool panel_ready(void) { return gpio_get_level(PIN_READY); }
void panel_speed(bool is_fast) { bus = is_fast ? fast : slow; }

void panel_wait(int ms) {
    if (ms >= portTICK_PERIOD_MS) vTaskDelay(pdMS_TO_TICKS(ms));
    else esp_rom_delay_us((uint32_t)ms * 1000);
}

void panel_send(const uint8_t *data, size_t length) {
    spi_transaction_t t = {.length = length * 8};
    if (length <= 4) {
        t.flags = SPI_TRANS_USE_TXDATA;
        for (size_t i = 0; i < length; i++) t.tx_data[i] = data[i];
    } else {
        t.tx_buffer = data;
    }
    ESP_ERROR_CHECK(spi_device_polling_transmit(bus, &t));
}

void panel_receive(uint8_t *data, size_t length) {
    spi_transaction_t t = {.length = length * 8, .rxlength = length * 8, .flags = SPI_TRANS_USE_RXDATA | SPI_TRANS_USE_TXDATA};
    ESP_ERROR_CHECK(spi_device_polling_transmit(bus, &t));
    for (size_t i = 0; i < length; i++) data[i] = t.rx_data[i];
}

void light(bool on) { gpio_set_level(PIN_LIGHT, !on); }

bool button_down(void) {
    for (size_t i = 0; i < COUNT(buttons); i++)
        if (!gpio_get_level(buttons[i])) return true;
    return false;
}

int battery_millivolts(void) {
    adc_oneshot_unit_handle_t adc;
    adc_cali_handle_t scale;
    adc_oneshot_unit_init_cfg_t unit = {.unit_id = ADC_UNIT_1};
    adc_oneshot_chan_cfg_t channel = {.atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT};
    adc_cali_curve_fitting_config_t curve = {.unit_id = ADC_UNIT_1, .atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_DEFAULT};
    if (adc_oneshot_new_unit(&unit, &adc) != ESP_OK) return 0;
    int total = 0;
    if (adc_oneshot_config_channel(adc, ADC_CHANNEL_0, &channel) == ESP_OK  // pin 1
        && adc_cali_create_scheme_curve_fitting(&curve, &scale) == ESP_OK) {
        gpio_set_level(PIN_BATTERY_POWER, 1);
        panel_wait(20);
        for (int i = 0; i < 16; i++) {
            int one = 0;
            adc_oneshot_get_calibrated_result(adc, scale, ADC_CHANNEL_0, &one);
            total += one;
        }
        gpio_set_level(PIN_BATTERY_POWER, 0);
        adc_cali_delete_scheme_curve_fitting(scale);
    }
    adc_oneshot_del_unit(adc);
    return total / 16 * 2;  // two equal resistors halve it
}

void sleep_now(uint32_t minutes) {
    panel_power(false);
    light(false);
    // A button that's still down would wake it again at once.
    for (int waited = 0; button_down() && waited < 10000; waited += 50) panel_wait(50);
    uint64_t wake = 0;
    for (size_t i = 0; i < COUNT(buttons); i++) {
        if (!gpio_get_level(buttons[i])) continue;  // stuck
        wake |= 1ULL << buttons[i];
        rtc_gpio_init(buttons[i]);
        rtc_gpio_set_direction(buttons[i], RTC_GPIO_MODE_INPUT_ONLY);
        rtc_gpio_pullup_en(buttons[i]);
        rtc_gpio_pulldown_dis(buttons[i]);
    }
    if (wake) esp_sleep_enable_ext1_wakeup_io(wake, ESP_EXT1_WAKEUP_ANY_LOW);
    esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON);  // keeps the buttons' pull-ups working
    if (minutes) esp_sleep_enable_timer_wakeup((uint64_t)minutes * 60 * 1000000);
    for (size_t i = 0; i < COUNT(off_while_asleep); i++) {
        gpio_set_level(off_while_asleep[i], 0);
        gpio_set_pull_mode(off_while_asleep[i], GPIO_FLOATING);  // holding a pull-up leaks too
        gpio_hold_en(off_while_asleep[i]);
    }
    gpio_deep_sleep_hold_en();
    ESP_LOGI(TAG, "Sleeping for %lu minutes", (unsigned long)minutes);
    esp_deep_sleep_start();
}
