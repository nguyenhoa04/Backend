#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include <string.h>
#include "lock.h"
#include "pi_uart.h"
#include "hx711.h"

static const char *TAG = "MAIN_APP";

// Declare sensor for Shelf 1
hx711_config_t shelf_1 = {
    .id = 1, .dout_pin = GPIO_NUM_21, .sck_pin = GPIO_NUM_22, .offset = -453750, .scale = 157.40
};

// Scheduled task to read the scale and upload to Raspberry Pi
void main_sensor_task(void *pvParameters) {
    char payload[64];
    while(1){
        // Read weight (Gram)
        int8_t weight = hx711_get_weight(&shelf_1);
        int32_t raw_val = hx711_read_raw(&shelf_1);
        // Package and transmit
        snprintf(payload, sizeof(payload), "SHELF_%d: %d \n", shelf_1.id, weight);
        send_to_pi(payload);
        ESP_LOGI(TAG, "Delivered: %s", payload );
        //vTaskDelay(pdMS_TO_TICKS(500)); 
       printf("so raw %ld:", raw_val);
    }
}

void read_lock_pi(void *pvParameters){
    uint8_t rx_buffer[128];
    while(1){
        int32_t length = uart_read_bytes(UART_PORT_NUM, rx_buffer, sizeof(rx_buffer) - 1, pdMS_TO_TICKS(20));
        if(length > 0){
            rx_buffer[length] = '\0';
            if(strstr((char*)rx_buffer, "UNCLOCK") != NULL){
                ESP_LOGI("LOCK", "Unclocked from Pi");
                lock_open();
                vTaskDelay(pdMS_TO_TICKS(5000));
                lock_close();

            }
        }
    }
    vTaskDelay(pdMS_TO_TICKS(100));
}

void app_main(void) {
    ESP_LOGI(TAG, "System is starting...");

    
    init_uart();
    hx711_init(&shelf_1);
    lock_init();

    
    xTaskCreate(main_sensor_task, "main_sensor_task", 4096, NULL, 5, NULL);
    xTaskCreate(read_lock_pi,"LOCK", 4096, NULL, 5, NULL);
}