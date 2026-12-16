/* PREREG_R21 (+ Addendum): Class-Balanced Log-Euclidean Online Alignment (CB-LE) for 4-ch MCU sEMG.
 *
 * Strictly O(1) static memory, exact closed-form (zero Karcher iterations), double-precision 4x4 Jacobi,
 * and LOCK-FREE DOUBLE-BUFFERED ATOMIC PUBLISH (zero torn reads between rtl_rx/on_window and rtl_idle).
 */
#pragma once
#include <stdint.h>

#ifndef CBLE_MAX_CLASSES
#define CBLE_MAX_CLASSES 9
#endif
#define CBLE_BANDS 4
#define CBLE_ETA_MIN 0.15
#define CBLE_MIN_SEEN 3   /* only when no Day-1 class set is known (day1_mask == 0) */

/* Immutable active inference snapshot published atomically via double buffer active[active_idx]. */
typedef struct {
    float ref_inv_sqrt[CBLE_BANDS][16];  /* [0]=W_bb whitening, [1..3]=3-band CSD R_bal^{-1/2} */
    float mu[40];                        /* class-balanced Log-40D mean */
    float inv_sd[40];                    /* class-balanced Log-40D inv std */
    float inv_disp[3];                   /* per-band isotropic Riemannian inv dispersion */
} cble_active_t;

typedef struct {
    int n_classes;
    uint8_t seen_classes;
    uint8_t use_online;
    uint8_t keep_b0_identity;            /* 1-phase Day-1 fallback: keep band-0 W_bb = I online */
    uint32_t jacobi_max_sweeps_hit;      /* diagnostic counter: sweeps reaching 32 limit (expected 0) */
    uint32_t day1_mask;                  /* CORRECTION 2026-12-17: classes with a Day-1 prototype; the online
                                          * reference is used only once every one of them has an online one */
    uint32_t proto_n[CBLE_MAX_CLASSES];
    double proto_log[CBLE_MAX_CLASSES][CBLE_BANDS][10]; /* per-class Log-SPD upper-tri prototypes */
    float proto_mu[CBLE_MAX_CLASSES][40];               /* per-class Log-40D mean */
    float proto_var[CBLE_MAX_CLASSES][40];              /* per-class Log-40D variance */
    float proto_disp[CBLE_MAX_CLASSES][3];              /* per-class per-band tangent dispersion */

    /* Double-buffered atomic inference snapshot: rtl_idle writes active[active_idx ^ 1], DMB, flips active_idx */
    cble_active_t active[2];
    volatile uint32_t active_idx;

    /* Frozen Day-1 Static fallback snapshot (used until the online class set covers day1_mask) */
    cble_active_t static_snap;
} cble_state_t;

void cble_init(cble_state_t *st, int n_classes);

/* Lock-free prototype reset for runtime rtl_idle() paths (LOCK_W / 1-phase fit):
 * resets only prototype accumulators & static_snap, NEVER touching active[] or active_idx. */
void cble_reset_protos(cble_state_t *st, int n_classes);

/* Lock-free full session reset for RTL_FORGET in rtl_idle(): resets prototypes & atomically publishes identity. */
void cble_reset_identity_atomic(cble_state_t *st, int n_classes);

/* Lock-free reader snapshot for real-time context (rtl_rx / on_window). */
static inline const cble_active_t *cble_acquire_active(const cble_state_t *st)
{
    uint32_t idx = __atomic_load_n(&st->active_idx, __ATOMIC_ACQUIRE) & 1u;
    return &st->active[idx];
}

/* Compute exact Log-SPD upper triangle (10 doubles) of one 4x4 covariance matrix with PREREG_R21 safeguards. */
void cble_log_spd(const float cov10[10], double log10[10]);

/* Compute exp(-0.5 * L) -> 4x4 row-major float32 inverse square root matrix. */
void cble_exp_neg_half(const double log10[10], float inv_sqrt16[16]);

/* Compute 10D tangent vector at ref_inv_sqrt with PREREG_R21 safeguards (rel floor 1e-4*tr + 1e-15). */
void cble_tangent(const float cov10[10], const float ref_inv_sqrt[16], float ts[10]);

/* Publish Day-1 whitening/reference snapshot atomically (used by RTL_CBLE_LOCK_W in 2-phase Day-1 calibration). */
void cble_lock_day1_whiten(cble_state_t *st);

/* Freeze Day-1 balanced reference & normalization as Static fallback, reset target online counters, publish atomically. */
void cble_freeze_static_and_reset_target(cble_state_t *st,
                                         const float static_mu[40],
                                         const float static_inv_sd[40],
                                         const float static_inv_disp[3]);

/* Update class `cls` prototype and atomically publish updated balanced snapshot when seen_classes >= CBLE_MIN_SEEN. */
void cble_update_proto(cble_state_t *st,
                       int cls,
                       const float cov4[CBLE_BANDS][10],
                       const float block_mu[40],
                       const float block_var[40],
                       const float block_disp[3]);

unsigned cble_state_bytes(void);
uint32_t cble_jacobi_max_sweeps_hits(void);
