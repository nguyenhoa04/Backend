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

int32_t hx711_read_raw(hx711_config_t *sensor) {
    int32_t count = 0;
    
    while (gpio_get_level(sensor->dout_pin) == 1) {
        vTaskDelay(1); 
    }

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

int32_t hx711_read_avg(hx711_config_t *sensor, uint8_t times){
    int32_t sum = 0;
    for(uint8_t i = 0; i < times; i++)
    {
        sum += hx711_read_raw(sensor);
        vTaskDelay(pdMS_TO_TICKS(10));
    }

    return (int32_t)(sum / times);
}

// [FIX #3] Đổi biến nội bộ từ int8_t sang float để tránh overflow (int8_t max = 127g)
float hx711_get_weight(hx711_config_t *sensor) {
    int32_t raw_avg = hx711_read_avg(sensor, 10);
    float weight = (float)(raw_avg - sensor->offset) / sensor->scale;
    if(weight >= -1.0f && weight <= 1.0f){
        weight = 0.0f;
    }
    return weight;
}