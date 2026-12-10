/* Streaming EMG feature extraction for the MCU (8 channels, 2 kHz), float32, static memory only.
 *
 * Mirrors upstream main_feature_extract_arm_position.py + emg_functions.get_*:
 *   - 4th-order Butterworth band-pass 10-500 Hz per channel, as 4 biquads (scipy butter(..., output='sos'),
 *     direct form II transposed, float32), starting from a zero state like upstream lfilter(b, a, zi=None)
 *   - windows of 400 samples every 200 samples (0.2 s / 0.1 s)
 *   - per channel: RMS, WL, SSC, ZC (thresholds 0), MAV, skewness (biased), and from a Welch PSD with one
 *     400-point periodic Hamming segment zero-padded to a 512-point FFT: VCF, MDF, MNF, PKF
 *   - output: 80 values, feature-major (rms ch0..7, wl, ssc, zc, mav, skw, vcf, mdf, mnf, pkf) as pipeline.py
 * The PSD scale (1 / (fs * sum w^2), x2 for the one-sided bins) cancels in all four spectral features and
 * is not applied. The FFT is a plain radix-2 complex FFT (on the MCU it can be swapped for CMSIS-DSP).
 */
#pragma once
#include <stdint.h>

#ifndef FE_CH
#define FE_CH 8
#endif
#define FE_WIN 400
#define FE_STEP 200
#define FE_NFFT 512
#ifndef FE_LOG_AMP
#define FE_LOG_AMP 0            /* R16: 1 = log(max(v, 1e-12)) on RMS / WL / MAV */
#endif
#ifndef FE_RIEMANN
#define FE_RIEMANN 0            /* R20: 1 = append 10-D 4x4 Riemannian tangent space (requires FE_CH == 4) */
#endif
#ifndef FE_MB3
#define FE_MB3 0                /* R21: 1 = AIRM-W Log-40D + zero-filter 3-band CSD 30-D (70-D total, FE_CH == 4) */
#endif
#define FE_NFEAT 10
#define FE_BASE_DIM (FE_CH * FE_NFEAT)
#define FE_DIM (FE_BASE_DIM + (FE_MB3 ? 30 : (FE_RIEMANN ? 10 : 0)))
#define FE_FS 2000.0f

void fe_init(void);                         /* tables (window, twiddles) */
void fe_reset(void);                        /* zero filter state, empty window (start of a recording) */
/* one sample of the FE_CH channels; returns 1 when a new feature vector was written to feat */
int fe_push(const float *x, float *feat);
/* z-score with the calibration statistics, then Q5.10 int16 (round half to even, saturating) */
void fe_normalize_q16(const float *feat, const float *mu, const float *inv_sd, int16_t *out);
/* raw MAV sum across FE_CH of the latest window (before FE_LOG_AMP; used by the activity gate) */
float fe_last_activity(void);
#if FE_RIEMANN
/* regularized 4x4 sample covariance upper triangle (10 floats) of the latest window */
void fe_last_cov(float cov10[10]);
#endif
#if FE_MB3
/* R21: set 4x4 row-major broadband whitening matrix W_bb (applied before Log-40D; identity by default) */
void fe_set_whiten(const float W16[16]);
/* R21: lock-free sample push using caller-owned immutable whitening matrix W16 (eliminates torn reads) */
int fe_push_w(const float *x, const float W16[16], float *feat);
/* R21: copy 4x10 covariances [0]=Broadband, [1]=Low [10,90), [2]=Mid [90,200), [3]=High [200,450] Hz */
void fe_last_cov4(float cov4[4][10]);
#endif
unsigned fe_static_bytes(void);
int fe_recording(const float *x, int n, float *out, int max_win);   /* PC check helper */
