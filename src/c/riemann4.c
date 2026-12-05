/* 4x4 SPD Riemannian geometry for MCU. See riemann4.h. */
#include "riemann4.h"

#include <math.h>
#include <string.h>

static const int U_I[10] = {0, 0, 0, 0, 1, 1, 1, 2, 2, 3};
static const int U_J[10] = {0, 1, 2, 3, 1, 2, 3, 2, 3, 3};

static void unpack4(const float u[10], double M[4][4])
{
    for (int k = 0; k < 10; k++) {
        int i = U_I[k], j = U_J[k];
        M[i][j] = M[j][i] = (double)u[k];
    }
}

/* Cyclic Jacobi eigendecomposition of symmetric 4x4 matrix A -> eigenvalues w[4], columns of V[4][4]. */
static void jacobi4(const double Ain[4][4], double w[4], double V[4][4])
{
    double A[4][4];
    memcpy(A, Ain, sizeof A);
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++)
            V[i][j] = (i == j) ? 1.0 : 0.0;

    for (int sweep = 0; sweep < 32; sweep++) {
        double off = 0.0;
        for (int p = 0; p < 4; p++)
            for (int q = p + 1; q < 4; q++)
                off += A[p][q] * A[p][q];
        if (off < 1e-28)
            break;
        for (int p = 0; p < 3; p++) {
            for (int q = p + 1; q < 4; q++) {
                double apq = A[p][q];
                if (fabs(apq) < 1e-16)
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
    for (int i = 0; i < 4; i++)
        w[i] = A[i][i];
}

/* Reconstruct V * diag(f(w)) * V^T */
static void sym_func(const double A[4][4], int mode, double out[4][4])
{
    double w[4], V[4][4], fw[4];
    jacobi4(A, w, V);
    for (int k = 0; k < 4; k++) {
        double v = w[k] > 1e-12 ? w[k] : 1e-12;
        if (mode == 0)      fw[k] = 1.0 / sqrt(v);   /* inv_sqrt */
        else if (mode == 1) fw[k] = sqrt(v);         /* sqrt */
        else if (mode == 2) fw[k] = log(v);          /* log */
        else                fw[k] = exp(w[k]);       /* exp (unclamped) */
    }
    for (int i = 0; i < 4; i++)
        for (int j = i; j < 4; j++) {
            double s = 0.0;
            for (int k = 0; k < 4; k++)
                s += V[i][k] * fw[k] * V[j][k];
            out[i][j] = out[j][i] = s;
        }
}

/* out = A * B * A (all 4x4 symmetric -> result symmetric) */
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

void r4_mean(const float (*covs)[10], int n, float ref_inv_sqrt[16])
{
    double R[4][4] = {{0}};
    if (n <= 0) {
        for (int i = 0; i < 16; i++)
            ref_inv_sqrt[i] = (i % 5 == 0) ? 1.0f : 0.0f;
        return;
    }
    for (int m = 0; m < n; m++) {
        double C[4][4];
        unpack4(covs[m], C);
        for (int i = 0; i < 4; i++)
            for (int j = 0; j < 4; j++)
                R[i][j] += C[i][j];
    }
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++)
            R[i][j] /= (double)n;

    for (int it = 0; it < 25; it++) {
        double Ri[4][4], Rh[4][4], S[4][4] = {{0}};
        sym_func(R, 0, Ri);
        sym_func(R, 1, Rh);
        for (int m = 0; m < n; m++) {
            double C[4][4], W[4][4], L[4][4];
            unpack4(covs[m], C);
            sandwich4(Ri, C, W);
            sym_func(W, 2, L);
            for (int i = 0; i < 4; i++)
                for (int j = 0; j < 4; j++)
                    S[i][j] += L[i][j];
        }
        double fro2 = 0.0;
        for (int i = 0; i < 4; i++)
            for (int j = 0; j < 4; j++) {
                S[i][j] /= (double)n;
                fro2 += S[i][j] * S[i][j];
            }
        double E[4][4], Rnew[4][4];
        sym_func(S, 3, E);
        sandwich4(Rh, E, Rnew);
        memcpy(R, Rnew, sizeof R);
        if (sqrt(fro2) < 1e-6)
            break;
    }
    double Ri[4][4];
    sym_func(R, 0, Ri);
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++)
            ref_inv_sqrt[i * 4 + j] = (float)Ri[i][j];
}

void r4_tangent(const float cov10[10], const float ref_inv_sqrt[16], float ts[10])
{
    double C[4][4], Ri[4][4], W[4][4], L[4][4];
    unpack4(cov10, C);
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++)
            Ri[i][j] = (double)ref_inv_sqrt[i * 4 + j];
    sandwich4(Ri, C, W);
    sym_func(W, 2, L);
    const double sq2 = 1.4142135623730950488;
    for (int k = 0; k < 10; k++) {
        int i = U_I[k], j = U_J[k];
        ts[k] = (float)(L[i][j] * (i == j ? 1.0 : sq2));
    }
}

void r4_online_reset(r4_online_t *st, const float prior_log10[10], float prior_n)
{
    if (prior_log10 && prior_n > 0.0f) {
        st->n = (double)prior_n;
        for (int k = 0; k < 10; k++)
            st->l_sum[k] = (double)prior_log10[k] * (double)prior_n;
    } else {
        st->n = 0.0;
        for (int k = 0; k < 10; k++)
            st->l_sum[k] = 0.0;
    }
}

void r4_online_update(r4_online_t *st, const float cov10[10], float ref_inv_sqrt[16])
{
    double C[4][4], L[4][4], M[4][4], Ri[4][4];
    unpack4(cov10, C);
    sym_func(C, 2, L);  /* log(C) */
    for (int k = 0; k < 10; k++)
        st->l_sum[k] += L[U_I[k]][U_J[k]];
    st->n += 1.0;
    /* R_cur = exp(L_sum / n), so R_cur^{-1/2} = exp(-0.5 * L_sum / n) in one sym_func(exp)! */
    const double scale = -0.5 / st->n;
    for (int k = 0; k < 10; k++) {
        int i = U_I[k], j = U_J[k];
        M[i][j] = M[j][i] = st->l_sum[k] * scale;
    }
    sym_func(M, 3, Ri);  /* exp(-0.5 * L_mean) == R^{-1/2} */
    for (int i = 0; i < 4; i++)
        for (int j = 0; j < 4; j++)
            ref_inv_sqrt[i * 4 + j] = (float)Ri[i][j];
}

void r4_online_get_log10(const r4_online_t *st, float log10_out[10])
{
    const double inv = (st->n > 0.0) ? (1.0 / st->n) : 0.0;
    for (int k = 0; k < 10; k++)
        log10_out[k] = (float)(st->l_sum[k] * inv);
}
