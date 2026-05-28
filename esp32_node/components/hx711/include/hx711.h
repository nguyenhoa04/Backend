#ifndef HX711_H
#define HX711_H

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

// Read raw data from sensor
int32_t hx711_read_raw(hx711_config_t *sensor);

int32_t hx711_read_avg(hx711_config_t *sensor, uint8_t times);

// Derive weight in grams (based on offset and scale)
float hx711_get_weight(hx711_config_t *sensor);

#endif // HX711_SENSOR_