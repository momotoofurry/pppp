/* Streaming EMG feature extraction, float32, static memory only. See features.h. */
#include "features.h"

#include <math.h>
#include <string.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

/* scipy.signal.butter(4, (10 * 2 / 2000, 500 * 2 / 2000), btype='bandpass', output='sos'): b0 b1 b2 a0 a1 a2 */
static const float SOS[4][6] = {
    {0.08820249967393601f, 0.17640499934787202f, 0.08820249967393601f, 1.0f, -0.02843462790167564f, 0.04224752573740011f},
    {1.0f, 2.0f, 1.0f, 1.0f, -0.006379783291503074f, 0.45728100305990194f},
    {1.0f, -2.0f, 1.0f, 1.0f, -1.9413512087108937f, 0.9423633968801141f},
    {1.0f, -2.0f, 1.0f, 1.0f, -1.9757901498887869f, 0.9767741445262733f},
};

static float s_z[FE_CH][4][2];              /* biquad states */
static float s_ring[FE_CH][FE_WIN];         /* filtered samples, ring */
static uint32_t s_count;                    /* samples since reset */
static float s_hamm[FE_WIN];
static float s_cos[FE_NFFT / 2], s_sin[FE_NFFT / 2];
static float s_re[FE_NFFT], s_im[FE_NFFT];  /* FFT work, also holds the linearised window */
static float s_last_act;                    /* sum of raw MAV across FE_CH for activity gate */
#if FE_RIEMANN
static float s_last_cov[10];                /* 4x4 demeaned sample covariance upper triangle */
#endif
#if FE_MB3
static float s_last_mb3[3][10];             /* 3-band Cross-Spectral Density real 4x4 covariances */
static float s_whiten[16];                  /* 4x4 row-major whitening matrix W_bb */
static float s_fft_re[4][FE_NFFT / 2 + 1];  /* raw FFT real bins (reused for CSD + whitened PSD -> 0 extra FFTs!) */
static float s_fft_im[4][FE_NFFT / 2 + 1];  /* raw FFT imag bins */
#endif

unsigned fe_static_bytes(void)
{
    return (unsigned)(sizeof s_z + sizeof s_ring + sizeof s_count + sizeof s_hamm + sizeof s_cos + sizeof s_sin +
                      sizeof s_re + sizeof s_im + sizeof s_last_act
#if FE_RIEMANN
                      + sizeof s_last_cov
#endif
#if FE_MB3
                      + sizeof s_last_mb3 + sizeof s_whiten + sizeof s_fft_re + sizeof s_fft_im
#endif
                      );
}

void fe_init(void)
{
    for (int n = 0; n < FE_WIN; n++)        /* periodic Hamming (scipy get_window('hamming', 400)) */
        s_hamm[n] = (float)(0.54 - 0.46 * cos(2.0 * M_PI * n / FE_WIN));
    for (int k = 0; k < FE_NFFT / 2; k++) {
        s_cos[k] = (float)cos(2.0 * M_PI * k / FE_NFFT);
        s_sin[k] = (float)sin(2.0 * M_PI * k / FE_NFFT);
    }
    fe_reset();
}

void fe_reset(void)
{
    memset(s_z, 0, sizeof s_z);
    memset(s_ring, 0, sizeof s_ring);
    s_count = 0;
#if FE_MB3
    for (int i = 0; i < 16; i++)
        s_whiten[i] = (i % 5 == 0) ? 1.0f : 0.0f;
#endif
}

static void fft(float *re, float *im)
{
    for (int i = 1, j = 0; i < FE_NFFT; i++) {     /* bit reversal */
        int bit = FE_NFFT >> 1;
        for (; j & bit; bit >>= 1)
            j ^= bit;
        j ^= bit;
        if (i < j) {
            float t = re[i]; re[i] = re[j]; re[j] = t;
            t = im[i]; im[i] = im[j]; im[j] = t;
        }
    }
    for (int len = 2; len <= FE_NFFT; len <<= 1) {
        int step = FE_NFFT / len;
        for (int i = 0; i < FE_NFFT; i += len)
            for (int k = 0; k < len / 2; k++) {
                float wr = s_cos[k * step], wi = -s_sin[k * step];
                float *ar = re + i + k, *ai = im + i + k, *br = re + i + k + len / 2, *bi = im + i + k + len / 2;
                float tr = *br * wr - *bi * wi, ti = *br * wi + *bi * wr;
                *br = *ar - tr;
                *bi = *ai - ti;
                *ar += tr;
                *ai += ti;
            }
    }
}

#if !FE_MB3
static void channel_features(int ch, float *feat)
{
    float *x = s_re;                            /* window in time order */
    int start = (int)(s_count % FE_WIN);        /* oldest sample */
    for (int n = 0; n < FE_WIN; n++)
        x[n] = s_ring[ch][(start + n) % FE_WIN];
    float s2 = 0, sa = 0, wl = 0, mean = 0;
    int zc = 0, ssc = 0;
    for (int n = 0; n < FE_WIN; n++) {
        s2 += x[n] * x[n];
        sa += fabsf(x[n]);
        mean += x[n];
    }
    for (int n = 0; n + 1 < FE_WIN; n++) {
        float d = x[n + 1] - x[n];
        wl += fabsf(d);
        if (signbit(x[n]) != signbit(x[n + 1]) && fabsf(d) > 0.0f)
            zc++;
        if (n + 2 < FE_WIN) {
            float d2 = x[n + 2] - x[n + 1];
            if (signbit(d) != signbit(d2) && fmaxf(fabsf(d), fabsf(d2)) > 0.0f)
                ssc++;
        }
    }
    mean /= FE_WIN;
    float m2 = 0, m3 = 0;
    for (int n = 0; n < FE_WIN; n++) {
        float c = x[n] - mean;
        m2 += c * c;
        m3 += c * c * c;
    }
    m2 /= FE_WIN;
    m3 /= FE_WIN;
    /* PSD of the Hamming-windowed segment, zero-padded to FE_NFFT */
    for (int n = 0; n < FE_WIN; n++)
        x[n] *= s_hamm[n];
    for (int n = FE_WIN; n < FE_NFFT; n++)
        x[n] = 0.0f;
    memset(s_im, 0, sizeof s_im);
    fft(s_re, s_im);
    const int nb = FE_NFFT / 2 + 1;
    const float df = FE_FS / FE_NFFT;
    float sm0 = 0, sm1 = 0, sm2 = 0, pmax = -1.0f;
    int kmax = 0;
    for (int k = 0; k < nb; k++) {              /* power, one-sided: x2 except DC and Nyquist */
        float p = s_re[k] * s_re[k] + s_im[k] * s_im[k];
        if (k > 0 && k < nb - 1)
            p *= 2.0f;
        s_im[k] = p;                            /* keep the PSD for the median */
        float f = k * df;
        sm0 += p;
        sm1 += p * f;
        sm2 += p * f * f;
        if (p > pmax) {
            pmax = p;
            kmax = k;
        }
    }
    float half = 0.5f * sm0, cum = 0, best = INFINITY;
    int kmed = 0;
    for (int k = 0; k < nb; k++) {
        cum += s_im[k];
        float e = fabsf(cum - half);
        if (e < best) {
            best = e;
            kmed = k;
        }
    }
    float skw = (m2 > 0.0f) ? (m3 / (m2 * sqrtf(m2))) : 0.0f;
    float mnf = (sm0 > 0.0f) ? (sm1 / sm0) : 0.0f;
    float vcf = (sm0 > 0.0f) ? (sm2 / sm0 - mnf * mnf) : 0.0f;
    if (!isfinite(skw)) skw = 0.0f;
    if (!isfinite(mnf)) mnf = 0.0f;
    if (!isfinite(vcf)) vcf = 0.0f;
    float rms = sqrtf(s2 / FE_WIN);
    float mav = sa / FE_WIN;
    s_last_act += mav;
#if FE_LOG_AMP
    feat[0 * FE_CH + ch] = logf(rms > 1e-12f ? rms : 1e-12f);
    feat[1 * FE_CH + ch] = logf(wl > 1e-12f ? wl : 1e-12f);
    feat[4 * FE_CH + ch] = logf(mav > 1e-12f ? mav : 1e-12f);
#else
    feat[0 * FE_CH + ch] = rms;
    feat[1 * FE_CH + ch] = wl;
    feat[4 * FE_CH + ch] = mav;
#endif
    feat[2 * FE_CH + ch] = (float)ssc;
    feat[3 * FE_CH + ch] = (float)zc;
    feat[5 * FE_CH + ch] = skw;
    feat[6 * FE_CH + ch] = vcf;
    feat[7 * FE_CH + ch] = kmed * df;
    feat[8 * FE_CH + ch] = mnf;
    feat[9 * FE_CH + ch] = kmax * df;
}
#endif

#if FE_MB3
void fe_set_whiten(const float W16[16])
{
    memcpy(s_whiten, W16, sizeof s_whiten);
}

void fe_last_cov4(float cov4[4][10])
{
    memcpy(cov4[0], s_last_cov, sizeof s_last_cov);
    memcpy(cov4[1], s_last_mb3[0], sizeof s_last_mb3[0]);
    memcpy(cov4[2], s_last_mb3[1], sizeof s_last_mb3[1]);
    memcpy(cov4[3], s_last_mb3[2], sizeof s_last_mb3[2]);
}

static void extract_mb3_window(const float W16[16], float *feat)
{
    const int start = (int)(s_count % FE_WIN);
    const int nb = FE_NFFT / 2 + 1;
    const float df = FE_FS / FE_NFFT;

    /* 1. Raw unwhitened MAV sum (for activity gate), broadband 4x4 covariance, and 4 raw FFTs */
    s_last_act = 0.0f;
    double mu[4] = {0};
    for (int ch = 0; ch < 4; ch++) {
        float sa = 0.0f;
        for (int n = 0; n < FE_WIN; n++) {
            float v = s_ring[ch][(start + n) % FE_WIN];
            sa += fabsf(v);
            mu[ch] += (double)v;
            s_re[n] = v * s_hamm[n];
        }
        s_last_act += sa / FE_WIN;
        mu[ch] /= (double)FE_WIN;
        for (int n = FE_WIN; n < FE_NFFT; n++)
            s_re[n] = 0.0f;
        memset(s_im, 0, sizeof s_im);
        fft(s_re, s_im);
        memcpy(s_fft_re[ch], s_re, (size_t)nb * sizeof(float));
        memcpy(s_fft_im[ch], s_im, (size_t)nb * sizeof(float));
    }

    int idx = 0;
    for (int i = 0; i < 4; i++)
        for (int j = i; j < 4; j++) {
            double s = 0.0;
            for (int n = 0; n < FE_WIN; n++) {
                int p = (start + n) % FE_WIN;
                s += ((double)s_ring[i][p] - mu[i]) * ((double)s_ring[j][p] - mu[j]);
            }
            s_last_cov[idx++] = (float)(s / (double)FE_WIN);
        }

    /* 2. Zero-extra-filter 3-band real CSD covariances from raw FFT bins:
     *    Low [10, 90) Hz = bins 3..23 (21), Mid [90, 200) Hz = 24..51 (28), High [200, 450] Hz = 52..115 (64). */
    static const int B_LO[3] = {3, 24, 52};
    static const int B_HI[3] = {23, 51, 115};
    for (int b = 0; b < 3; b++) {
        const int k0 = B_LO[b], k1 = B_HI[b];
        const double inv_nb = 1.0 / (double)(k1 - k0 + 1);
        int ci = 0;
        for (int i = 0; i < 4; i++)
            for (int j = i; j < 4; j++) {
                double acc = 0.0;
                for (int k = k0; k <= k1; k++)
                    acc += (double)s_fft_re[i][k] * (double)s_fft_re[j][k]
                         + (double)s_fft_im[i][k] * (double)s_fft_im[j][k];
                s_last_mb3[b][ci++] = (float)(acc * inv_nb);
            }
    }

    /* 3. Whitened 4-ch Log-40D features (reusing linear FFT property: FFT(W x) = W FFT(x), ZERO extra FFTs!) */
    for (int ch = 0; ch < 4; ch++) {
        const float *wrow = W16 + ch * 4;
        float *x = s_re;
        float s2 = 0.0f, sa = 0.0f, wl = 0.0f, mean = 0.0f;
        int zc = 0, ssc = 0;
        for (int n = 0; n < FE_WIN; n++) {
            int p = (start + n) % FE_WIN;
            float v = wrow[0] * s_ring[0][p] + wrow[1] * s_ring[1][p]
                    + wrow[2] * s_ring[2][p] + wrow[3] * s_ring[3][p];
            x[n] = v;
            s2 += v * v;
            sa += fabsf(v);
            mean += v;
        }
        for (int n = 0; n + 1 < FE_WIN; n++) {
            float d = x[n + 1] - x[n];
            wl += fabsf(d);
            if (signbit(x[n]) != signbit(x[n + 1]) && fabsf(d) > 0.0f)
                zc++;
            if (n + 2 < FE_WIN) {
                float d2 = x[n + 2] - x[n + 1];
                if (signbit(d) != signbit(d2) && fmaxf(fabsf(d), fabsf(d2)) > 0.0f)
                    ssc++;
            }
        }
        mean /= FE_WIN;
        float m2 = 0.0f, m3 = 0.0f;
        for (int n = 0; n < FE_WIN; n++) {
            float c = x[n] - mean;
            m2 += c * c;
            m3 += c * c * c;
        }
        m2 /= FE_WIN;
        m3 /= FE_WIN;

        float sm0 = 0.0f, sm1 = 0.0f, sm2 = 0.0f, pmax = -1.0f;
        int kmax = 0;
        for (int k = 0; k < nb; k++) {
            float wr = wrow[0] * s_fft_re[0][k] + wrow[1] * s_fft_re[1][k]
                     + wrow[2] * s_fft_re[2][k] + wrow[3] * s_fft_re[3][k];
            float wi = wrow[0] * s_fft_im[0][k] + wrow[1] * s_fft_im[1][k]
                     + wrow[2] * s_fft_im[2][k] + wrow[3] * s_fft_im[3][k];
            float p = wr * wr + wi * wi;
            if (k > 0 && k < nb - 1)
                p *= 2.0f;
            s_im[k] = p;
            float f = k * df;
            sm0 += p;
            sm1 += p * f;
            sm2 += p * f * f;
            if (p > pmax) {
                pmax = p;
                kmax = k;
            }
        }
        float half = 0.5f * sm0, cum = 0.0f, best = INFINITY;
        int kmed = 0;
        for (int k = 0; k < nb; k++) {
            cum += s_im[k];
            float e = fabsf(cum - half);
            if (e < best) {
                best = e;
                kmed = k;
            }
        }
        float skw = (m2 > 0.0f) ? (m3 / (m2 * sqrtf(m2))) : 0.0f;
        float mnf = (sm0 > 0.0f) ? (sm1 / sm0) : 0.0f;
        float vcf = (sm0 > 0.0f) ? (sm2 / sm0 - mnf * mnf) : 0.0f;
        if (!isfinite(skw)) skw = 0.0f;
        if (!isfinite(mnf)) mnf = 0.0f;
        if (!isfinite(vcf)) vcf = 0.0f;
        float rms = sqrtf(s2 / FE_WIN);
        float mav = sa / FE_WIN;
        feat[0 * 4 + ch] = logf(rms > 1e-12f ? rms : 1e-12f);
        feat[1 * 4 + ch] = logf(wl > 1e-12f ? wl : 1e-12f);
        feat[2 * 4 + ch] = (float)ssc;
        feat[3 * 4 + ch] = (float)zc;
        feat[4 * 4 + ch] = logf(mav > 1e-12f ? mav : 1e-12f);
        feat[5 * 4 + ch] = skw;
        feat[6 * 4 + ch] = vcf;
        feat[7 * 4 + ch] = kmed * df;
        feat[8 * 4 + ch] = mnf;
        feat[9 * 4 + ch] = kmax * df;
    }
}
int fe_push_w(const float *x, const float W16[16], float *feat)
{
    int pos = (int)(s_count % FE_WIN);
    for (int ch = 0; ch < FE_CH; ch++) {
        float v = x[ch];
        for (int s = 0; s < 4; s++) {
            const float *c = SOS[s];
            float y = c[0] * v + s_z[ch][s][0];
            s_z[ch][s][0] = c[1] * v - c[4] * y + s_z[ch][s][1];
            s_z[ch][s][1] = c[2] * v - c[5] * y;
            v = y;
        }
        s_ring[ch][pos] = v;
    }
    s_count++;
    if (s_count < FE_WIN || (s_count - FE_WIN) % FE_STEP != 0)
        return 0;
    extract_mb3_window(W16, feat);
    return 1;
}
#endif

int fe_push(const float *x, float *feat)
{
#if FE_MB3
    return fe_push_w(x, s_whiten, feat);
#else
    int pos = (int)(s_count % FE_WIN);
    for (int ch = 0; ch < FE_CH; ch++) {
        float v = x[ch];
        for (int s = 0; s < 4; s++) {           /* direct form II transposed */
            const float *c = SOS[s];
            float y = c[0] * v + s_z[ch][s][0];
            s_z[ch][s][0] = c[1] * v - c[4] * y + s_z[ch][s][1];
            s_z[ch][s][1] = c[2] * v - c[5] * y;
            v = y;
        }
        s_ring[ch][pos] = v;
    }
    s_count++;
    if (s_count < FE_WIN || (s_count - FE_WIN) % FE_STEP != 0)
        return 0;
    s_last_act = 0.0f;
    for (int ch = 0; ch < FE_CH; ch++)
        channel_features(ch, feat);
#if FE_RIEMANN
    {
        int start = (int)(s_count % FE_WIN);
        double mu[4] = {0};
        for (int ch = 0; ch < 4; ch++) {
            for (int n = 0; n < FE_WIN; n++)
                mu[ch] += (double)s_ring[ch][(start + n) % FE_WIN];
            mu[ch] /= (double)FE_WIN;
        }
        double C[10] = {0};
        int idx = 0;
        for (int i = 0; i < 4; i++)
            for (int j = i; j < 4; j++) {
                double s = 0.0;
                for (int n = 0; n < FE_WIN; n++) {
                    int p = (start + n) % FE_WIN;
                    s += ((double)s_ring[i][p] - mu[i]) * ((double)s_ring[j][p] - mu[j]);
                }
                C[idx++] = s / (double)FE_WIN;
            }
        double tr = C[0] + C[4] + C[7] + C[9];
        double ridge = 1e-6 * tr + 1e-15;
        C[0] += ridge; C[4] += ridge; C[7] += ridge; C[9] += ridge;
        for (int k = 0; k < 10; k++)
            s_last_cov[k] = (float)C[k];
    }
#endif
    return 1;
#endif
}

float fe_last_activity(void)
{
    return s_last_act;
}

#if FE_RIEMANN
void fe_last_cov(float cov10[10])
{
    memcpy(cov10, s_last_cov, sizeof s_last_cov);
}
#endif

void fe_normalize_q16(const float *feat, const float *mu, const float *inv_sd, int16_t *out)
{
    for (int i = 0; i < FE_DIM; i++) {
        float q = rintf((feat[i] - mu[i]) * inv_sd[i] * 1024.0f);
        if (q > 32767.0f) q = 32767.0f;
        if (q < -32768.0f) q = -32768.0f;
        out[i] = (int16_t)q;
    }
}

/* PC check helper: one recording, channel-major (FE_CH x n); writes every feature vector (nwin x FE_DIM).
 * Returns the number of windows. Not used on the MCU (removed by --gc-sections). */
int fe_recording(const float *x, int n, float *out, int max_win)
{
    float smp[FE_CH];
    int w = 0;
    fe_reset();
    for (int i = 0; i < n; i++) {
        for (int ch = 0; ch < FE_CH; ch++)
            smp[ch] = x[ch * n + i];
        if (fe_push(smp, out + w * FE_DIM) && ++w == max_win)
            break;
    }
    return w;
}
