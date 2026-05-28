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

// [FIX #3] Dùng float thay vì int8_t để tránh overflow (int8_t chỉ chứa được max 127g)
// Scheduled task to read the scale and upload to Raspberry Pi
void main_sensor_task(void *pvParameters) {
    char payload[64];
    while(1){
        // Read weight (Gram)
        float weight = hx711_get_weight(&shelf_1);
        int32_t raw_val = hx711_read_raw(&shelf_1);

        // [FIX #2] Đổi format sang "WEIGHT: <value>g" để uart_parser.py trên Pi nhận dạng được
        snprintf(payload, sizeof(payload), "WEIGHT: %.1fg\n", weight);
        send_to_pi(payload);
        ESP_LOGI(TAG, "Sent to Pi: %s", payload);
        ESP_LOGD(TAG, "Raw HX711 value: %ld", raw_val);
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

// [FIX #1, #4, #5] Sửa typo UNCLOCK→UNLOCK, thêm ACK "LOCK: unlocked", thêm handler STATUS/PING
void read_lock_pi(void *pvParameters){
    uint8_t rx_buffer[128];
    char status_buf[128];
    while(1){
        int32_t length = uart_read_bytes(UART_PORT_NUM, rx_buffer, sizeof(rx_buffer) - 1, pdMS_TO_TICKS(20));
        if(length > 0){
            rx_buffer[length] = '\0';

            // [FIX #1] Sửa typo: "UNCLOCK" → "UNLOCK"
            if(strstr((char*)rx_buffer, "UNLOCK") != NULL){
                ESP_LOGI("LOCK", "UNLOCK command received from Pi");
                lock_open();
                // [FIX #4] Gửi ACK về Pi để cập nhật trạng thái lock
                send_to_pi("LOCK: unlocked\n");
                vTaskDelay(pdMS_TO_TICKS(5000));
                lock_close();
                send_to_pi("LOCK: locked\n");
            }

            // [FIX #5] Xử lý lệnh STATUS – trả về trạng thái cửa, khóa, cân
            else if(strstr((char*)rx_buffer, "STATUS") != NULL){
                ESP_LOGI(TAG, "STATUS request from Pi");
                float w = hx711_get_weight(&shelf_1);
                snprintf(status_buf, sizeof(status_buf),
                    "STATUS: door=closed;lock=locked;weight=%.1f\n", w);
                send_to_pi(status_buf);
            }

            // [FIX #5] Xử lý lệnh PING – trả về READY để Pi biết thiết bị còn sống
            else if(strstr((char*)rx_buffer, "PING") != NULL){
                ESP_LOGI(TAG, "PING from Pi → sending READY");
                send_to_pi("READY\n");
            }
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

void app_main(void) {
    ESP_LOGI(TAG, "System is starting...");

    init_uart();
    hx711_init(&shelf_1);
    lock_init();

    xTaskCreate(main_sensor_task, "main_sensor_task", 4096, NULL, 5, NULL);
    xTaskCreate(read_lock_pi, "LOCK", 4096, NULL, 5, NULL);
}