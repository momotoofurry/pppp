/* Hardware-safe real-time EMG fault guard. See safety_guard.h. */
#include "safety_guard.h"
#include <string.h>

void sg_init(sg_guard_t *g, uint32_t now_ms)
{
    memset(g, 0, sizeof *g);
    g->rail_thresh = 32000;
    g->max_rail_count = 80u;
    g->min_ptp = 2;
    g->timeout_ms = 200u;
    g->recover_wins = 3u;
    g->last_rx_ms = now_ms;
}

int sg_check_window(sg_guard_t *g, const int16_t *win, int n_smp, int n_ch, uint32_t now_ms)
{
    g->last_rx_ms = now_ms;
    uint8_t f = SG_FAULT_NONE;
    for (int ch = 0; ch < n_ch; ch++) {
        int16_t vmin = 32767, vmax = -32768;
        uint16_t sat = 0u;
        for (int i = 0; i < n_smp; i++) {
            int16_t v = win[i * n_ch + ch];
            if (v < vmin) vmin = v;
            if (v > vmax) vmax = v;
            if (v >= g->rail_thresh || v <= -g->rail_thresh)
                sat++;
        }
        if (sat >= g->max_rail_count)
            f |= SG_FAULT_SAT;
        if ((int32_t)vmax - (int32_t)vmin <= (int32_t)g->min_ptp)
            f |= SG_FAULT_FLAT;
    }
    if (f != SG_FAULT_NONE) {
        g->fault_mask = f;
        g->tripped = 1u;
        g->clean_streak = 0u;
        return 0;
    }
    if (g->tripped) {
        g->clean_streak++;
        if (g->clean_streak >= g->recover_wins) {
            g->tripped = 0u;
            g->fault_mask = SG_FAULT_NONE;
        }
    }
    return g->tripped ? 0 : 1;
}

int sg_check_timeout(sg_guard_t *g, uint32_t now_ms)
{
    if ((uint32_t)(now_ms - g->last_rx_ms) > g->timeout_ms) {
        g->fault_mask |= SG_FAULT_TIMEOUT;
        g->tripped = 1u;
        g->clean_streak = 0u;
        return 0;
    }
    return g->tripped ? 0 : 1;
}
