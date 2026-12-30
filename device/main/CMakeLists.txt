file(GLOB pictures "img/*.png")
idf_component_register(
    SRCS main.c logic.c picture.c panel.c hardware.c net.c portal.c
    INCLUDE_DIRS .
    PRIV_REQUIRES driver esp_adc esp_driver_gpio esp_driver_spi esp_event esp_http_client esp_http_server
                  esp_netif esp_psram esp_rom esp_timer esp_wifi lwip mbedtls nvs_flash
    EMBED_FILES ${pictures}
    EMBED_TXTFILES setup.html)
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Werror -Wno-unused-parameter -Wno-missing-field-initializers)
