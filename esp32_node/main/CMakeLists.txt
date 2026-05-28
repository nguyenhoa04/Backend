idf_component_register(SRCS "esp32_node.c"
                    INCLUDE_DIRS "."
                    REQUIRES nvs_flash hx711 pi_uart lock)
