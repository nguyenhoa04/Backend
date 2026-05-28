#include "lock.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "hal/gpio_types.h"
#include "include/lock.h"
#include "soc/gpio_num.h"
#include <stdint.h>

#define RELAY_PIN  GPIO_NUM_4
static const char *TAG = "LOCK_TAG";


void lock_init(void){
    gpio_reset_pin(RELAY_PIN);
    gpio_set_direction(RELAY_PIN, GPIO_MODE_OUTPUT);
    gpio_set_level(RELAY_PIN, 0);
}

void lock_open(void){
    gpio_set_level(RELAY_PIN, 1);
    ESP_LOGI(TAG, "OPEN DOOR");
}

void lock_close(void){
    gpio_set_level(RELAY_PIN, 0);
    ESP_LOGI(TAG, "CLOSE DOOR");
}