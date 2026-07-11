#include "hx711.h"
#include "freertos/FreeRTOS.h"
#include "freertos/projdefs.h"
#include "freertos/task.h"
#include "esp_rom_sys.h"

void hx711_init(hx711_config_t *sensor) {
    gpio_reset_pin(sensor->dout_pin);
    gpio_set_direction(sensor->dout_pin, GPIO_MODE_INPUT);
    
    gpio_reset_pin(sensor->sck_pin);
    gpio_set_direction(sensor->sck_pin, GPIO_MODE_OUTPUT);
    gpio_set_level(sensor->sck_pin, 0);
}

bool hx711_is_ready(hx711_config_t *sensor) {
    return gpio_get_level(sensor->dout_pin) == 0;
}

static int32_t hx711_shift_raw(hx711_config_t *sensor) {
    int32_t count = 0;

    for (int i = 0; i < 24; i++) {
        gpio_set_level(sensor->sck_pin, 1);
        esp_rom_delay_us(1);
        count = count << 1;
        gpio_set_level(sensor->sck_pin, 0);
        esp_rom_delay_us(1);
        if (gpio_get_level(sensor->dout_pin)) count++;
    }

    // Xung thứ 25
    gpio_set_level(sensor->sck_pin, 1);
    esp_rom_delay_us(1);
    gpio_set_level(sensor->sck_pin, 0);
    esp_rom_delay_us(1);

    if (count & 0x800000) count |= 0xFF000000;
    return count;
}

int32_t hx711_read_raw(hx711_config_t *sensor) {
    while (!hx711_is_ready(sensor)) {
        vTaskDelay(1);
    }

    return hx711_shift_raw(sensor);
}

bool hx711_read_raw_timeout(hx711_config_t *sensor, int32_t *raw_value, uint32_t timeout_ms) {
    TickType_t start = xTaskGetTickCount();
    TickType_t timeout_ticks = pdMS_TO_TICKS(timeout_ms);

    while (!hx711_is_ready(sensor)) {
        if ((xTaskGetTickCount() - start) >= timeout_ticks) {
            return false;
        }
        vTaskDelay(1);
    }

    *raw_value = hx711_shift_raw(sensor);
    return true;
}

int32_t hx711_read_avg(hx711_config_t *sensor, uint8_t times){
    int32_t sum = 0;
    for(uint8_t i = 0; i < times; i++)
    {
        sum += hx711_read_raw(sensor);
        vTaskDelay(pdMS_TO_TICKS(10));
    }

    return (int32_t)(sum / times);
}

void hx711_tare(hx711_config_t *sensor, uint8_t times) {
    sensor->offset = hx711_read_avg(sensor, times);
}

float hx711_calibrate_raw(hx711_config_t *sensor, int32_t raw_value) {
    if (sensor->scale == 0.0f) {
        return 0.0f;
    }

    // One HX711 now represents one shelf total. Calibrate raw_total with that
    // shelf's offset_total and scale_total.
    float weight = (float)(raw_value - sensor->offset) / sensor->scale;
    if(weight >= -1.0f && weight <= 1.0f){
        weight = 0.0f;
    }
    return weight;
}

// Read averaged raw data from one HX711 and convert it to grams.
float hx711_get_weight(hx711_config_t *sensor) {
    int32_t raw_avg = hx711_read_avg(sensor, 10);
    return hx711_calibrate_raw(sensor, raw_avg);
}
