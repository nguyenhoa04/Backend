#ifndef SHELF_SERVICE_H
#define SHELF_SERVICE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    float scale;
    int32_t raw_average;
    int32_t raw_delta;
    int32_t raw_span;
} shelf_calibration_result_t;

typedef struct {
    int32_t offset;
    float scale;
    bool offset_valid;
    bool scale_valid;
    bool persisted;
} shelf_calibration_status_t;

void shelf_service_init(void);
void shelf_service_start(void);

float shelf_service_get_primary_total(void);
bool shelf_service_get_calibration_status(
    uint8_t shelf_id,
    shelf_calibration_status_t *status
);
bool shelf_service_tare(uint8_t shelf_id);
bool shelf_service_calibrate(
    uint8_t shelf_id,
    float known_weight_g,
    shelf_calibration_result_t *result
);
bool shelf_service_reset_calibration(uint8_t shelf_id);

/* Backward-compatible SHELF_1 APIs. */
void shelf_service_tare_primary(void);
void shelf_service_calibrate_primary(float known_weight_g);
void shelf_service_record_corner(uint8_t corner_number);
void shelf_service_report_corner_deviation(void);

#ifdef __cplusplus
}
#endif

#endif /* SHELF_SERVICE_H */
