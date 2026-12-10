/* Preemption / Torn-Read & Session-Reset Test for PREREG_R21 CB-LE (cb_le.c).
 * Simulates rtl_rx / on_window preempting rtl_idle across ALL runtime publish paths:
 *   1) LOCK_W (cble_reset_protos + cble_lock_day1_whiten): hooks 5, 10..13, 99
 *   2) RTL_FORGET (cble_reset_identity_atomic) -> new 1-phase session: hooks 5, 6, 99
 *   3) 1-phase fit (keep_b0_identity=1 + cble_lock_day1_whiten + freeze_static): hooks 5, 10..13, 99, 99
 *   4) Online updates after 1-phase fit (verifies band-0 stays I_4 while bands 1..3 adapt!)
 *   5) RTL_FORGET -> new 2-phase session + 4 online updates (cls 2..5, verifies all 4 bands adapt!)
 * Asserts every reader snapshot before point 99 is bit-for-bit identical to the FULL OLD snapshot,
 * and every reader snapshot at point 99 is bit-for-bit identical to the FULL NEW snapshot (0 torn reads).
 *
 * Build & run:
 *   gcc -O2 -iquote src/c -DCBLE_TEST_HOOK=cble_hook -DCBLE_MAX_CLASSES=9 src/c/cb_le.c src/c/cble_preempt_test.c -lm -o /tmp/cble_preempt
 */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "cb_le.h"

static cble_state_t g_st;
static cble_active_t g_old, g_new;
static int g_armed = 0;
static int g_hooks = 0, g_bad_before = 0, g_seen_new = 0, g_bad_after = 0;

void cble_hook(int point)
{
    if (!g_armed)
        return;
    g_hooks++;
    const cble_active_t *cur = cble_acquire_active(&g_st);
    if (point < 99) {
        if (memcmp(cur, &g_old, sizeof g_old) != 0)
            g_bad_before++;
    } else {
        g_seen_new++;
        memcpy(&g_new, cur, sizeof g_new);
    }
}

static void make_cov(float scale, float corr, float cov4[CBLE_BANDS][10])
{
    for (int b = 0; b < CBLE_BANDS; b++) {
        float s = scale * (1.0f + 0.3f * b);
        float c = corr * s;
        float m[10] = {s, c, 0.5f * c, 0.25f * c, 1.2f * s, c, 0.5f * c, 0.9f * s, c, 1.1f * s};
        memcpy(cov4[b], m, sizeof m);
    }
}

static int is_identity4(const float M[16])
{
    for (int i = 0; i < 16; i++) {
        float exp_v = (i % 5 == 0) ? 1.0f : 0.0f;
        if (fabsf(M[i] - exp_v) > 1e-6f)
            return 0;
    }
    return 1;
}

static void populate_day1_protos(cble_state_t *st, float base_scale, int start_band)
{
    float cov4[CBLE_BANDS][10];
    for (int c = 0; c < 3; c++) {
        make_cov(base_scale * (float)(c + 1), 0.15f * (float)(c + 1), cov4);
        st->proto_n[c] = 10;
        for (int b = start_band; b < CBLE_BANDS; b++)
            cble_log_spd(cov4[b], st->proto_log[c][b]);
    }
}

int main(void)
{
    cble_init(&g_st, 9);
    float mu0[40], isd0[40], idisp0[3] = {1.1f, 0.9f, 1.2f};
    for (int i = 0; i < 40; i++) {
        mu0[i] = -8.0f + 0.05f * i;
        isd0[i] = 0.8f + 0.01f * i;
    }

    /* Path 1: LOCK_W (2-phase Day-1) */
    memcpy(&g_old, cble_acquire_active(&g_st), sizeof g_old);
    g_armed = 1;
    cble_reset_protos(&g_st, 9);
    populate_day1_protos(&g_st, 2e-7f, 0);
    cble_lock_day1_whiten(&g_st);
    g_armed = 0;
    if (memcmp(cble_acquire_active(&g_st), &g_new, sizeof g_new) != 0)
        g_bad_after++;
    if (is_identity4(cble_acquire_active(&g_st)->ref_inv_sqrt[0])) {
        printf("FAIL: 2-phase LOCK_W left band 0 as identity\n");
        return 1;
    }

    /* Path 2: RTL_FORGET -> atomic reset to identity before new 1-phase session */
    memcpy(&g_old, cble_acquire_active(&g_st), sizeof g_old);
    g_armed = 1;
    cble_reset_identity_atomic(&g_st, 9);
    g_armed = 0;
    if (memcmp(cble_acquire_active(&g_st), &g_new, sizeof g_new) != 0)
        g_bad_after++;
    if (!is_identity4(cble_acquire_active(&g_st)->ref_inv_sqrt[0])) {
        printf("FAIL: FORGET did not restore band 0 to identity\n");
        return 1;
    }

    /* Path 3: 1-phase fit (keep_b0_identity=1) + online updates must keep band 0 == I_4 */
    memcpy(&g_old, cble_acquire_active(&g_st), sizeof g_old);
    g_armed = 1;
    cble_reset_protos(&g_st, 9);
    g_st.keep_b0_identity = 1;
    populate_day1_protos(&g_st, 4e-7f, 1);
    cble_lock_day1_whiten(&g_st);
    g_armed = 0;
    if (memcmp(cble_acquire_active(&g_st), &g_new, sizeof g_new) != 0)
        g_bad_after++;

    memcpy(&g_old, cble_acquire_active(&g_st), sizeof g_old);
    g_armed = 1;
    cble_freeze_static_and_reset_target(&g_st, mu0, isd0, idisp0);
    g_armed = 0;
    if (memcmp(cble_acquire_active(&g_st), &g_new, sizeof g_new) != 0)
        g_bad_after++;

    float cov4[CBLE_BANDS][10], bmu[40], bvar[40], bdisp[3];
    for (int i = 0; i < 40; i++) { bmu[i] = -7.5f; bvar[i] = 0.5f; }
    for (int b = 0; b < 3; b++) bdisp[b] = 1.3f;
    for (int c = 0; c < 3; c++) {
        make_cov(3e-7f * (float)(c + 1), 0.2f, cov4);
        cble_update_proto(&g_st, c, cov4, bmu, bvar, bdisp);
    }
    if (!g_st.use_online || !is_identity4(cble_acquire_active(&g_st)->ref_inv_sqrt[0]) ||
        is_identity4(cble_acquire_active(&g_st)->ref_inv_sqrt[1])) {
        printf("FAIL: 1-phase online did not preserve band-0 I_4 while adapting bands 1..3\n");
        return 1;
    }

    /* Path 4: RTL_FORGET -> new 2-phase session + 4 online updates (cls 2..5) */
    memcpy(&g_old, cble_acquire_active(&g_st), sizeof g_old);
    g_armed = 1;
    cble_reset_identity_atomic(&g_st, 9);
    g_armed = 0;
    if (memcmp(cble_acquire_active(&g_st), &g_new, sizeof g_new) != 0)
        g_bad_after++;
    cble_freeze_static_and_reset_target(&g_st, mu0, isd0, idisp0);
    make_cov(1e-7f, 0.2f, cov4); cble_update_proto(&g_st, 0, cov4, bmu, bvar, bdisp);
    make_cov(5e-7f, 0.3f, cov4); cble_update_proto(&g_st, 1, cov4, bmu, bvar, bdisp);
    if (g_st.use_online != 0) {
        printf("FAIL: switched online before CBLE_MIN_SEEN=3\n");
        return 1;
    }

    for (int cls = 2; cls <= 5; cls++) {
        memcpy(&g_old, cble_acquire_active(&g_st), sizeof g_old);
        make_cov(1e-6f * (float)(cls * cls), 0.1f * cls, cov4);
        for (int i = 0; i < 40; i++) { bmu[i] = -6.0f + 0.1f * cls; bvar[i] = 0.2f * cls; }
        for (int b = 0; b < 3; b++) bdisp[b] = 0.7f + 0.2f * cls;

        g_armed = 1;
        cble_update_proto(&g_st, cls, cov4, bmu, bvar, bdisp);
        g_armed = 0;

        const cble_active_t *after = cble_acquire_active(&g_st);
        if (memcmp(after, &g_new, sizeof g_new) != 0)
            g_bad_after++;
        if (memcmp(after, &g_old, sizeof g_old) == 0 || is_identity4(after->ref_inv_sqrt[0])) {
            printf("FAIL: 2-phase online snapshot did not adapt band 0 for cls=%d\n", cls);
            return 1;
        }
    }

    printf("CB-LE preemption test: %d hook points across LOCK_W + 2x FORGET + 1-phase fit/online + 4x 2-phase online updates\n", g_hooks);
    printf("  before publish: %d torn/changed reads (expected 0)\n", g_bad_before);
    printf("  after publish : %d mismatches (expected 0), seen_new=%d\n", g_bad_after, g_seen_new);
    printf("  jacobi max_sweeps_hit: %u (expected 0)\n", cble_jacobi_max_sweeps_hits());
    if (g_hooks < 50 || g_bad_before != 0 || g_bad_after != 0 || g_seen_new != 9 || cble_jacobi_max_sweeps_hits() != 0) {
        printf("SOME FAILED\n");
        return 1;
    }
    printf("ALL OK (0 TORN READS, FORGET + 1-PHASE SAFE)\n");
    return 0;
}
