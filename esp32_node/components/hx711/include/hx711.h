#ifndef HX711_H
#define HX711_H

#include <stdbool.h>
#include <stdint.h>

#include "driver/gpio.h"

// Structure that represents a shelf
typedef struct {
    uint8_t id;
    gpio_num_t dout_pin;
    gpio_num_t sck_pin;
    int32_t offset;
    float scale;
} hx711_config_t;

// GPIO pin initialization for a sensor
void hx711_init(hx711_config_t *sensor);

// HX711 DOUT goes low when a conversion is ready.
bool hx711_is_ready(hx711_config_t *sensor);

// Read raw data from sensor
int32_t hx711_read_raw(hx711_config_t *sensor);

// Read raw data with timeout. Returns false when HX711 is not ready in time.
bool hx711_read_raw_timeout(hx711_config_t *sensor, int32_t *raw_value, uint32_t timeout_ms);

int32_t hx711_read_avg(hx711_config_t *sensor, uint8_t times);

// Update this loadcell offset by averaging raw readings while the tray is empty.
void hx711_tare(hx711_config_t *sensor, uint8_t times);

// Derive calibrated weight in grams using:
// calibrated_weight = (raw_value - offset_total) / scale_total
float hx711_get_weight(hx711_config_t *sensor);

// Same calibration formula, but uses a caller-provided raw_total value. This is
// useful when a higher-level shelf module owns moving-average filtering.
float hx711_calibrate_raw(hx711_config_t *sensor, int32_t raw_value);

#endif // HX711_SENSOR_
