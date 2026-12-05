/* Hardware-safe real-time EMG fault guard for physical robotic arm control (2026-12).
 * Detects electrode lead-off / ADC rail saturation, flatline (disconnected channel),
 * and stream watchdog timeouts, forcing REST/STOP until `recover_wins` clean windows pass.
 */
#pragma once
#include <stdint.h>

#define SG_FAULT_NONE     0x00u
#define SG_FAULT_SAT      0x01u  /* ADC rail saturation / lead-off */
#define SG_FAULT_FLAT     0x02u  /* Flatline / dead channel */
#define SG_FAULT_TIMEOUT  0x04u  /* Packet stream timeout */

typedef struct {
    int16_t rail_thresh;      /* e.g. 32000 LSB */
    uint16_t max_rail_count;  /* e.g. 80 of 400 samples (20%) */
    int16_t min_ptp;          /* e.g. 2 LSB minimum peak-to-peak */
    uint32_t timeout_ms;      /* e.g. 200 ms */
    uint8_t recover_wins;     /* e.g. 3 clean windows to clear fault */
    /* runtime state */
    uint32_t last_rx_ms;
    uint8_t fault_mask;
    uint8_t clean_streak;
    uint8_t tripped;
} sg_guard_t;

void sg_init(sg_guard_t *g, uint32_t now_ms);
/* Evaluate one window of n_ch interleaved int16 samples (n_smp frames). Returns 1 if safe, 0 if tripped (force REST). */
int sg_check_window(sg_guard_t *g, const int16_t *win, int n_smp, int n_ch, uint32_t now_ms);
/* Periodic watchdog check (call in main/timer loop). Returns 1 if safe, 0 if timed out (force REST). */
int sg_check_timeout(sg_guard_t *g, uint32_t now_ms);
