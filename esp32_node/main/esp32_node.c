#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#include "hx711.h"
#include "lock.h"
#include "pi_uart.h"

static const char *TAG = "MAIN_APP";

// This firmware now treats one shelf as one HX711 channel. Four physical
// loadcells are wired together into the HX711 bridge, so ESP32 receives one
// raw_total value per shelf instead of LC1/LC2/LC3/LC4 readings.
#define SHELF_COUNT 3
#define ACTIVE_SHELF_COUNT 1
#define MOVING_AVERAGE_WINDOW 8
#define TARE_SAMPLE_COUNT 20
#define HX711_READY_TIMEOUT_MS 80
#define UART_SEND_INTERVAL_MS 500

typedef struct {
    uint8_t id;
    hx711_config_t hx711;
    int32_t raw_value;
    float samples[MOVING_AVERAGE_WINDOW];
    uint8_t sample_count;
    uint8_t sample_index;
    float total_weight;
} shelf_runtime_t;

// Shelf map is already shaped for future expansion:
// SHELF_1: DOUT=21, SCK=22
// SHELF_2: DOUT=19, SCK=18
// SHELF_3: DOUT=5,  SCK=17
//
// Only ACTIVE_SHELF_COUNT shelves are read/published today. Set it to 3 later
// when wiring 3 trays. Each shelf has one total offset and one total scale.
static shelf_runtime_t shelves[SHELF_COUNT] = {
    {
        .id = 1,
        .hx711 = {
            .id = 1,
            .dout_pin = GPIO_NUM_21,
            .sck_pin = GPIO_NUM_22,
            .offset = -453750,
            .scale = 157.40f,
        },
    },
    {
        .id = 2,
        .hx711 = {
            .id = 2,
            .dout_pin = GPIO_NUM_19,
            .sck_pin = GPIO_NUM_18,
            .offset = 0,
            .scale = 1.0f,
        },
    },
    {
        .id = 3,
        .hx711 = {
            .id = 3,
            .dout_pin = GPIO_NUM_5,
            .sck_pin = GPIO_NUM_17,
            .offset = 0,
            .scale = 1.0f,
        },
    },
};

static SemaphoreHandle_t shelf_mutex;

static void init_shelves(void);
static void reset_shelf_filter(shelf_runtime_t *shelf);
static void tare_shelf(shelf_runtime_t *shelf);
static bool read_shelf_weight(shelf_runtime_t *shelf);
static float update_shelf_moving_average(shelf_runtime_t *shelf, float sample_g);
static void send_shelf_uart_snapshot(const shelf_runtime_t *shelf);
static float get_shelf_total_for_status(void);

static void init_shelves(void) {
    shelf_mutex = xSemaphoreCreateMutex();
    if (shelf_mutex == NULL) {
        ESP_LOGE(TAG, "Failed to create shelf mutex.");
    }

    for (uint8_t i = 0; i < SHELF_COUNT; i++) {
        hx711_init(&shelves[i].hx711);
        reset_shelf_filter(&shelves[i]);
    }
}

static void reset_shelf_filter(shelf_runtime_t *shelf) {
    shelf->raw_value = 0;
    shelf->sample_count = 0;
    shelf->sample_index = 0;
    shelf->total_weight = 0.0f;
    memset(shelf->samples, 0, sizeof(shelf->samples));
}

// Tare one complete shelf. Run only when the tray is empty. This updates
// offset_total for the HX711 that represents the whole tray.
static void tare_shelf(shelf_runtime_t *shelf) {
    int64_t raw_sum = 0;
    uint8_t valid_samples = 0;

    for (uint8_t i = 0; i < TARE_SAMPLE_COUNT; i++) {
        int32_t raw_value = 0;
        if (!hx711_read_raw_timeout(&shelf->hx711, &raw_value, HX711_READY_TIMEOUT_MS)) {
            ESP_LOGW(TAG, "SHELF_%d HX711 not ready during tare sample %d.", shelf->id, i + 1);
            continue;
        }

        raw_sum += raw_value;
        valid_samples++;
        vTaskDelay(pdMS_TO_TICKS(10));
    }

    if (valid_samples == 0) {
        ESP_LOGW(TAG, "SHELF_%d tare skipped because HX711 returned no samples.", shelf->id);
        return;
    }

    shelf->hx711.offset = (int32_t)(raw_sum / valid_samples);
    reset_shelf_filter(shelf);

    ESP_LOGI(
        TAG,
        "SHELF_%d tare complete | samples=%d | offset_total=%ld | scale_total=%.3f",
        shelf->id,
        valid_samples,
        (long)shelf->hx711.offset,
        shelf->hx711.scale
    );
}

// Read one shelf total:
// raw_total comes from the one HX711 connected to the whole tray.
// TOTAL = (raw_total - offset_total) / scale_total
static bool read_shelf_weight(shelf_runtime_t *shelf) {
    int32_t raw_total = 0;
    if (!hx711_read_raw_timeout(&shelf->hx711, &raw_total, HX711_READY_TIMEOUT_MS)) {
        ESP_LOGW(TAG, "SHELF_%d HX711 not ready; skipping sample.", shelf->id);
        return false;
    }

    shelf->raw_value = raw_total;
    float calibrated_total = hx711_calibrate_raw(&shelf->hx711, raw_total);
    shelf->total_weight = update_shelf_moving_average(shelf, calibrated_total);
    return true;
}

static float update_shelf_moving_average(shelf_runtime_t *shelf, float sample_g) {
    shelf->samples[shelf->sample_index] = sample_g;
    shelf->sample_index = (shelf->sample_index + 1) % MOVING_AVERAGE_WINDOW;
    if (shelf->sample_count < MOVING_AVERAGE_WINDOW) {
        shelf->sample_count++;
    }

    float sum = 0.0f;
    for (uint8_t i = 0; i < shelf->sample_count; i++) {
        sum += shelf->samples[i];
    }

    float average = sum / (float)shelf->sample_count;
    if (average >= -1.0f && average <= 1.0f) {
        average = 0.0f;
    }
    return average;
}

static void send_shelf_uart_snapshot(const shelf_runtime_t *shelf) {
    char payload[64];

    snprintf(payload, sizeof(payload), "SHELF_%d: TOTAL=%.1f\n", shelf->id, shelf->total_weight);
    send_to_pi(payload);
    ESP_LOGI(TAG, "Sent to Pi: %s", payload);
}

static float get_shelf_total_for_status(void) {
    return shelves[0].total_weight;
}

// Read each active shelf every 500ms and publish its calibrated TOTAL to Pi.
void main_sensor_task(void *pvParameters) {
    while (1) {
        if (shelf_mutex == NULL || xSemaphoreTake(shelf_mutex, portMAX_DELAY) == pdTRUE) {
            for (uint8_t i = 0; i < ACTIVE_SHELF_COUNT; i++) {
                if (read_shelf_weight(&shelves[i])) {
                    send_shelf_uart_snapshot(&shelves[i]);
                }
            }

            if (shelf_mutex != NULL) {
                xSemaphoreGive(shelf_mutex);
            }
        }

        vTaskDelay(pdMS_TO_TICKS(UART_SEND_INTERVAL_MS));
    }
}

// Handle commands from Raspberry Pi. TARE calibrates the whole tray offset when
// the shelf is empty. STATUS returns the last known shelf total.
void read_lock_pi(void *pvParameters) {
    uint8_t rx_buffer[128];
    char status_buf[128];

    while (1) {
        int32_t length = uart_read_bytes(UART_PORT_NUM, rx_buffer, sizeof(rx_buffer) - 1, pdMS_TO_TICKS(20));
        if (length > 0) {
            rx_buffer[length] = '\0';

            if (strstr((char *)rx_buffer, "UNLOCK") != NULL) {
                ESP_LOGI("LOCK", "UNLOCK command received from Pi");
                lock_open();
                send_to_pi("LOCK: unlocked\n");
                vTaskDelay(pdMS_TO_TICKS(5000));
                lock_close();
                send_to_pi("LOCK: locked\n");
            } else if (strstr((char *)rx_buffer, "STATUS") != NULL) {
                ESP_LOGI(TAG, "STATUS request from Pi");
                snprintf(
                    status_buf,
                    sizeof(status_buf),
                    "STATUS: door=closed;lock=locked;weight=%.1f\n",
                    get_shelf_total_for_status()
                );
                send_to_pi(status_buf);
            } else if (strstr((char *)rx_buffer, "TARE") != NULL) {
                if (shelf_mutex == NULL || xSemaphoreTake(shelf_mutex, portMAX_DELAY) == pdTRUE) {
                    tare_shelf(&shelves[0]);
                    if (shelf_mutex != NULL) {
                        xSemaphoreGive(shelf_mutex);
                    }
                }
                send_to_pi("TARE: SHELF_1 OK\n");
            } else if (strstr((char *)rx_buffer, "PING") != NULL) {
                ESP_LOGI(TAG, "PING from Pi -> sending READY");
                send_to_pi("READY\n");
            }
        }

        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

void app_main(void) {
    ESP_LOGI(TAG, "System is starting...");

    init_uart();
    init_shelves();
    lock_init();

    xTaskCreate(main_sensor_task, "main_sensor_task", 4096, NULL, 5, NULL);
    xTaskCreate(read_lock_pi, "LOCK", 4096, NULL, 5, NULL);
}
