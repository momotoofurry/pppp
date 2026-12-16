/* PREREG_R21 (+ Addendum): Class-Balanced Log-Euclidean Online Alignment (CB-LE) implementation. See cb_le.h. */
#include "cb_le.h"

#include <math.h>
#include <string.h>

#ifdef CBLE_TEST_HOOK
void CBLE_TEST_HOOK(int point);
#define HOOK(p) CBLE_TEST_HOOK(p)
#else
#define HOOK(p) ((void)0)
#endif

static const int U_I[10] = {0, 0, 0, 0, 1, 1, 1, 2, 2, 3};
static const int U_J[10] = {0, 1, 2, 3, 1, 2, 3, 2, 3, 3};
static uint32_t s_jacobi_max_hits = 0;

static void unpack_reg4(const float u[10], double M[4][4])
{
    for (int k = 0; k < 10; k++) {
        int i = U_I[k], j = U_J[k];
        M[i][j] = M[j][i] = (double)u[k];
    }
    double tr = M[0][0] + M[1][1] + M[2][2] + M[3][3];
    double ridge = 1e-4 * tr + 1e-15;
    M[0][0] += ridge;
    M[1][1] += ridge;
    M[2][2] += ridge;
    M[3][3] += ridge;
}

/* Scale-invariant 4x4 cyclic Jacobi in double precision: <= 32 sweeps, relative off-diag tolerance 1e-28 * tr^2. */
static void jacobi4(const double Ain[4][4], double w[4], double V[4][4])
{
    double A[4][4];
    memcpy(A, Ain, sizeof A);
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++)
            V[i][j] = (i == j) ? 1.0 : 0.0;

    double tr0 = fabs(A[0][0]) + fabs(A[1][1]) + fabs(A[2][2]) + fabs(A[3][3]);
    double scale = tr0 > 1e-30 ? tr0 : 1e-30;
    double tol_off = 1e-28 * scale * scale;
    double tol_apq = 1e-15 * scale;

    int converged = 0;
    for (int sweep = 0; sweep < 32; sweep++) {
        double off = 0.0;
        for (int p = 0; p < 4; p++)
            for (int q = p + 1; q < 4; q++)
                off += A[p][q] * A[p][q];
        if (off <= tol_off) {
            converged = 1;
            break;
        }
        for (int p = 0; p < 3; p++) {
            for (int q = p + 1; q < 4; q++) {
                double apq = A[p][q];
                if (fabs(apq) <= tol_apq)
                    continue;
                double tau = (A[q][q] - A[p][p]) / (2.0 * apq);
                double t = (tau >= 0.0) ? (1.0 / (tau + sqrt(1.0 + tau * tau)))
                                        : (-1.0 / (-tau + sqrt(1.0 + tau * tau)));
                double c = 1.0 / sqrt(1.0 + t * t);
                double s = t * c;
                double app = A[p][p], aqq = A[q][q];
                A[p][p] = app - t * apq;
                A[q][q] = aqq + t * apq;
                A[p][q] = A[q][p] = 0.0;
                for (int r = 0; r < 4; r++) {
                    if (r != p && r != q) {
                        double arp = A[r][p], arq = A[r][q];
                        A[r][p] = A[p][r] = c * arp - s * arq;
                        A[r][q] = A[q][r] = s * arp + c * arq;
                    }
                    double vrp = V[r][p], vrq = V[r][q];
                    V[r][p] = c * vrp - s * vrq;
                    V[r][q] = s * vrp + c * vrq;
                }
            }
        }
    }
    if (!converged)
        s_jacobi_max_hits++;
    for (int i = 0; i < 4; i++)
        w[i] = A[i][i];
}

static void sym_log4(const double A[4][4], double out[4][4])
{
    double w[4], V[4][4], fw[4];
    jacobi4(A, w, V);
    for (int k = 0; k < 4; k++) {
        /* Post-regularization safety floor 1e-30 (PREREG_R21 Addendum: preserves uV^2 Rest eigenvalues > 1e-15). */
        double v = w[k] > 1e-30 ? w[k] : 1e-30;
        fw[k] = log(v);
    }
    for (int i = 0; i < 4; i++)
        for (int j = i; j < 4; j++) {
            double s = 0.0;
            for (int k = 0; k < 4; k++)
                s += V[i][k] * fw[k] * V[j][k];
            out[i][j] = out[j][i] = s;
        }
}

static void sym_exp4_clamped(const double A[4][4], double out[4][4])
{
    double w[4], V[4][4], fw[4];
    jacobi4(A, w, V);
    for (int k = 0; k < 4; k++) {
        double v = w[k];
        if (v < -40.0) v = -40.0;
        if (v > 40.0) v = 40.0;
        fw[k] = exp(v);
    }
    for (int i = 0; i < 4; i++)
        for (int j = i; j < 4; j++) {
            double s = 0.0;
            for (int k = 0; k < 4; k++)
                s += V[i][k] * fw[k] * V[j][k];
            out[i][j] = out[j][i] = s;
        }
}

static void sandwich4(const double A[4][4], const double B[4][4], double out[4][4])
{
    double T[4][4];
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++) {
            double s = 0.0;
            for (int k = 0; k < 4; k++)
                s += A[i][k] * B[k][j];
            T[i][j] = s;
        }
    for (int i = 0; i < 4; i++)
        for (int j = i; j < 4; j++) {
            double s = 0.0;
            for (int k = 0; k < 4; k++)
                s += T[i][k] * A[k][j];
            out[i][j] = out[j][i] = s;
        }
}

static void init_snap_identity(cble_active_t *sn)
{
    memset(sn, 0, sizeof *sn);
    for (int b = 0; b < CBLE_BANDS; b++)
        for (int i = 0; i < 16; i++)
            sn->ref_inv_sqrt[b][i] = (i % 5 == 0) ? 1.0f : 0.0f;
    for (int j = 0; j < 40; j++)
        sn->inv_sd[j] = 1.0f;
    for (int b = 0; b < 3; b++)
        sn->inv_disp[b] = 1.0f;
}

static void publish_snapshot(cble_state_t *st, uint32_t next_idx)
{
    __atomic_thread_fence(__ATOMIC_RELEASE);
    __atomic_store_n(&st->active_idx, next_idx & 1u, __ATOMIC_RELEASE);
    HOOK(99);
}

void cble_log_spd(const float cov10[10], double log10[10])
{
    double C[4][4], L[4][4];
    unpack_reg4(cov10, C);
    sym_log4(C, L);
    for (int k = 0; k < 10; k++)
        log10[k] = L[U_I[k]][U_J[k]];
}

void cble_exp_neg_half(const double log10[10], float inv_sqrt16[16])
{
    double M[4][4], E[4][4];
    for (int k = 0; k < 10; k++) {
        int i = U_I[k], j = U_J[k];
        M[i][j] = M[j][i] = -0.5 * log10[k];
    }
    sym_exp4_clamped(M, E);
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++)
            inv_sqrt16[i * 4 + j] = (float)E[i][j];
}

void cble_tangent(const float cov10[10], const float ref_inv_sqrt[16], float ts[10])
{
    double C[4][4], Ri[4][4], W[4][4], L[4][4];
    unpack_reg4(cov10, C);
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++)
            Ri[i][j] = (double)ref_inv_sqrt[i * 4 + j];
    sandwich4(Ri, C, W);
    sym_log4(W, L);
    const double sq2 = 1.4142135623730950488;
    for (int k = 0; k < 10; k++) {
        int i = U_I[k], j = U_J[k];
        ts[k] = (float)(L[i][j] * (i == j ? 1.0 : sq2));
    }
}

void cble_init(cble_state_t *st, int n_classes)
{
    memset(st, 0, sizeof *st);
    st->n_classes = (n_classes > 0 && n_classes <= CBLE_MAX_CLASSES) ? n_classes : CBLE_MAX_CLASSES;
    init_snap_identity(&st->active[0]);
    init_snap_identity(&st->active[1]);
    init_snap_identity(&st->static_snap);
    st->active_idx = 0;
}

void cble_reset_protos(cble_state_t *st, int n_classes)
{
    st->n_classes = (n_classes > 0 && n_classes <= CBLE_MAX_CLASSES) ? n_classes : CBLE_MAX_CLASSES;
    st->seen_classes = 0;
    st->use_online = 0;
    st->keep_b0_identity = 0;
    st->day1_mask = 0;
    memset(st->proto_n, 0, sizeof st->proto_n);
    memset(st->proto_log, 0, sizeof st->proto_log);
    memset(st->proto_mu, 0, sizeof st->proto_mu);
    memset(st->proto_var, 0, sizeof st->proto_var);
    memset(st->proto_disp, 0, sizeof st->proto_disp);
    init_snap_identity(&st->static_snap);
    HOOK(5);
}

void cble_reset_identity_atomic(cble_state_t *st, int n_classes)
{
    cble_reset_protos(st, n_classes);
    const uint32_t next_idx = (st->active_idx ^ 1u) & 1u;
    init_snap_identity(&st->active[next_idx]);
    HOOK(6);
    publish_snapshot(st, next_idx);
}

static void compute_balanced_refs_into(const cble_state_t *st, float out_inv[CBLE_BANDS][16], int seen)
{
    const double inv_s = 1.0 / (double)seen;
    for (int b = 0; b < CBLE_BANDS; b++) {
        double l_bal[10] = {0};
        for (int c = 0; c < st->n_classes; c++) {
            if (st->proto_n[c] == 0)
                continue;
            for (int k = 0; k < 10; k++)
                l_bal[k] += st->proto_log[c][b][k];
        }
        if (b == 0 && st->keep_b0_identity) {
            for (int i = 0; i < 16; i++)
                out_inv[0][i] = (i % 5 == 0) ? 1.0f : 0.0f;
        } else {
            for (int k = 0; k < 10; k++)
                l_bal[k] *= inv_s;
            cble_exp_neg_half(l_bal, out_inv[b]);
        }
        HOOK(10 + b);
    }
}

static void recompute_balanced_ref(cble_state_t *st)
{
    int seen = 0;
    uint32_t mask = 0;
    for (int c = 0; c < st->n_classes; c++)
        if (st->proto_n[c] > 0) {
            seen++;
            mask |= 1u << c;
        }
    st->seen_classes = (uint8_t)seen;
    const uint32_t next_idx = (st->active_idx ^ 1u) & 1u;
    cble_active_t *dst = &st->active[next_idx];

    /* CORRECTION 2026-12-17: a balanced reference over a subset of the Day-1 classes is not comparable with the
     * Day-1 reference (all classes) and, in the S3 closed loop on 4 real channels, collapsed the decoder after 3
     * classes. Stay on Static until every Day-1 class has an online prototype. */
    const int incomplete = st->day1_mask ? ((mask & st->day1_mask) != st->day1_mask) : (seen < CBLE_MIN_SEEN);
    if (incomplete) {
        st->use_online = 0;
        memcpy(dst, &st->static_snap, sizeof *dst);
        publish_snapshot(st, next_idx);
        return;
    }

    st->use_online = 1;
    compute_balanced_refs_into(st, dst->ref_inv_sqrt, seen);

    const double inv_s = 1.0 / (double)seen;
    for (int j = 0; j < 40; j++) {
        double m = 0.0, vw = 0.0, vb = 0.0;
        for (int c = 0; c < st->n_classes; c++) {
            if (st->proto_n[c] == 0)
                continue;
            m += (double)st->proto_mu[c][j];
            vw += (double)st->proto_var[c][j];
        }
        m *= inv_s;
        vw *= inv_s;
        for (int c = 0; c < st->n_classes; c++) {
            if (st->proto_n[c] == 0)
                continue;
            double d = (double)st->proto_mu[c][j] - m;
            vb += d * d;
        }
        vb *= inv_s;
        double sd = sqrt((vw + vb) > 1e-10 ? (vw + vb) : 1e-10);
        dst->mu[j] = (float)m;
        dst->inv_sd[j] = (float)(1.0 / sd);
    }
    HOOK(20);

    for (int b = 0; b < 3; b++) {
        double d_sum = 0.0;
        for (int c = 0; c < st->n_classes; c++) {
            if (st->proto_n[c] == 0)
                continue;
            d_sum += (double)st->proto_disp[c][b];
        }
        double d_mean = d_sum * inv_s;
        dst->inv_disp[b] = (float)(1.0 / (d_mean > 1e-12 ? d_mean : 1e-12));
    }
    HOOK(30);

    st->jacobi_max_sweeps_hit = s_jacobi_max_hits;
    publish_snapshot(st, next_idx);
}

void cble_lock_day1_whiten(cble_state_t *st)
{
    int seen = 0;
    for (int c = 0; c < st->n_classes; c++)
        if (st->proto_n[c] > 0)
            seen++;
    if (seen <= 0)
        return;
    const uint32_t next_idx = (st->active_idx ^ 1u) & 1u;
    cble_active_t *dst = &st->active[next_idx];
    init_snap_identity(dst);
    compute_balanced_refs_into(st, dst->ref_inv_sqrt, seen);
    memcpy(st->static_snap.ref_inv_sqrt, dst->ref_inv_sqrt, sizeof dst->ref_inv_sqrt);
    publish_snapshot(st, next_idx);
}

void cble_freeze_static_and_reset_target(cble_state_t *st,
                                         const float static_mu[40],
                                         const float static_inv_sd[40],
                                         const float static_inv_disp[3])
{
    int seen = 0;
    for (int c = 0; c < st->n_classes; c++)
        if (st->proto_n[c] > 0)
            seen++;
    if (seen > 0)
        compute_balanced_refs_into(st, st->static_snap.ref_inv_sqrt, seen);
    st->day1_mask = 0;
    for (int c = 0; c < st->n_classes; c++)
        if (st->proto_n[c] > 0)
            st->day1_mask |= 1u << c;
    memcpy(st->static_snap.mu, static_mu, sizeof st->static_snap.mu);
    memcpy(st->static_snap.inv_sd, static_inv_sd, sizeof st->static_snap.inv_sd);
    memcpy(st->static_snap.inv_disp, static_inv_disp, sizeof st->static_snap.inv_disp);

    memset(st->proto_n, 0, sizeof st->proto_n);
    memset(st->proto_log, 0, sizeof st->proto_log);
    memset(st->proto_mu, 0, sizeof st->proto_mu);
    memset(st->proto_var, 0, sizeof st->proto_var);
    memset(st->proto_disp, 0, sizeof st->proto_disp);
    st->seen_classes = 0;
    st->use_online = 0;

    const uint32_t next_idx = (st->active_idx ^ 1u) & 1u;
    memcpy(&st->active[next_idx], &st->static_snap, sizeof st->static_snap);
    st->jacobi_max_sweeps_hit = s_jacobi_max_hits;
    publish_snapshot(st, next_idx);
}

void cble_update_proto(cble_state_t *st,
                       int cls,
                       const float cov4[CBLE_BANDS][10],
                       const float block_mu[40],
                       const float block_var[40],
                       const float block_disp[3])
{
    if (cls < 0 || cls >= st->n_classes)
        return;
    st->proto_n[cls]++;
    double eta = 1.0 / (double)st->proto_n[cls];
    if (eta < CBLE_ETA_MIN)
        eta = CBLE_ETA_MIN;
    const double om = 1.0 - eta;
    for (int b = 0; b < CBLE_BANDS; b++) {
        double lg[10];
        cble_log_spd(cov4[b], lg);
        if (st->proto_n[cls] == 1) {
            memcpy(st->proto_log[cls][b], lg, sizeof lg);
        } else {
            for (int k = 0; k < 10; k++)
                st->proto_log[cls][b][k] = om * st->proto_log[cls][b][k] + eta * lg[k];
        }
    }
    if (st->proto_n[cls] == 1) {
        memcpy(st->proto_mu[cls], block_mu, sizeof st->proto_mu[cls]);
        memcpy(st->proto_var[cls], block_var, sizeof st->proto_var[cls]);
        memcpy(st->proto_disp[cls], block_disp, sizeof st->proto_disp[cls]);
    } else {
        for (int j = 0; j < 40; j++) {
            st->proto_mu[cls][j] = (float)(om * st->proto_mu[cls][j] + eta * block_mu[j]);
            st->proto_var[cls][j] = (float)(om * st->proto_var[cls][j] + eta * block_var[j]);
        }
        for (int b = 0; b < 3; b++)
            st->proto_disp[cls][b] = (float)(om * st->proto_disp[cls][b] + eta * block_disp[b]);
    }
    recompute_balanced_ref(st);
}

unsigned cble_state_bytes(void)
{
    return (unsigned)sizeof(cble_state_t);
}

uint32_t cble_jacobi_max_sweeps_hits(void)
{
    return s_jacobi_max_hits;
}
