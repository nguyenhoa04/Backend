#pragma once

/**
 * @file lock_task.h
 * @brief High-priority FreeRTOS task that manages lock lifecycle:
 *        receives OPEN/CLOSE commands via a Queue and enforces the
 *        auto-close watchdog timer.
 *
 * ═══════════════════════════════════════════════════════════════════════════
 * WHY A SEPARATE LOCK TASK (not just calling relay_open/close from UART task):
 *
 *   The auto-close watchdog MUST fire even if the UART task is blocked
 *   waiting for incoming bytes. By running lock management in its own task
 *   at higher priority, we guarantee the watchdog fires within one tick
 *   (1 ms) of the deadline regardless of what other tasks are doing.
 *
 * PRIORITY DESIGN:
 *   lock_task  : priority 10 (highest application task)
 *   uart_task  : priority  7
 *   weight_task: priority  5
 *   FreeRTOS idle: priority 0
 *
 *   Lock task blocks on xQueueReceive(timeout = watchdog deadline) so it
 *   uses zero CPU when idle. It only runs when:
 *     a) A command arrives in g_lock_cmd_queue, OR
 *     b) The watchdog timeout expires.
 *
 * STACK SIZE (2 KB):
 *   Lock task only calls relay_open/close and ESP_LOG*.
 *   No float math, no large local arrays.
 *   2 KB = FreeRTOS overhead (~500B) + log buffer (~256B) + margin.
 *
 * MEMORY LAYOUT of lock_command_t:
 *   Offset  Size  Field
 *   ------  ----  -----
 *    0        1   action  (lock_action_t = uint8_t enum)
 *    1        3   [padding to 4-byte boundary]
 *   Total = 4 bytes — one cache word, Queue copy is a single store.
 * ═══════════════════════════════════════════════════════════════════════════
 */

#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "esp_err.h"
#include <stdint.h>

/* ─── Command types ──────────────────────────────────────────────────────── */
typedef enum {
    LOCK_ACTION_OPEN  = 0x01,   /**< Sent by UART task when Pi says OPEN  */
    LOCK_ACTION_CLOSE = 0x02,   /**< Sent by UART task when Pi says CLOSE */
    LOCK_ACTION_TARE  = 0x03,   /**< Admin: re-zero all load cells         */
} lock_action_t;

typedef struct {
    lock_action_t action;
} lock_command_t;

/* ─── Command queue (published by UART task, consumed by lock task) ─────── */
extern QueueHandle_t g_lock_cmd_queue;

/**
 * @brief Initialize relay, create lock task and command queue.
 * @return ESP_OK or first error.
 */
esp_err_t lock_task_init(void);

/**
 * @brief FreeRTOS task entry point. Do NOT call directly.
 */
void lock_task_run(void *pvParameters);