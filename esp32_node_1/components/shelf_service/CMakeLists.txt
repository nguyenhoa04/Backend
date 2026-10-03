idf_component_register(
    SRCS "shelf_service.c"
    INCLUDE_DIRS "include"
    PRIV_REQUIRES calibration_store hx711 pi_uart
)
