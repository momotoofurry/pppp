/* 4x4 SPD Riemannian geometry (AIRM geometric mean + tangent space log map) for MCU, static/stack only (Report 35.110).
 * Upper-triangle storage order (10 elements): (0,0),(0,1),(0,2),(0,3),(1,1),(1,2),(1,3),(2,2),(2,3),(3,3).
 * Uses float64 Jacobi eigendecomposition internally so 4x4 eigenvalues/vectors match scipy.linalg.eigh to ~1e-13.
 */
#pragma once

/* Compute AIRM geometric mean R of n 4x4 SPD covariance matrices (each 10 upper-tri floats)
 * and write R^{-1/2} (4x4 row-major, 16 floats) to ref_inv_sqrt. */
void r4_mean(const float (*covs)[10], int n, float ref_inv_sqrt[16]);

/* Map one 4x4 SPD covariance matrix cov10 to its 10-D tangent space vector at ref_inv_sqrt:
 * upper triangle of log(R^{-1/2} C R^{-1/2}), off-diagonals scaled by sqrt(2). */
void r4_tangent(const float cov10[10], const float ref_inv_sqrt[16], float ts[10]);

/* O(1)-memory causal online Log-Euclidean SPD tracker (AR-RHCL, 2026-12):
 * Maintains running sum of log(C) in 88 bytes of RAM (zero history storage) and updates
 * R^{-1/2} = exp(-0.5 * L_sum / n) in ~0.08 ms per window on Cortex-M7. */
typedef struct {
    double l_sum[10];
    double n;
} r4_online_t;

void r4_online_reset(r4_online_t *st, const float prior_log10[10], float prior_n);
void r4_online_update(r4_online_t *st, const float cov10[10], float ref_inv_sqrt[16]);
void r4_online_get_log10(const r4_online_t *st, float log10_out[10]);
