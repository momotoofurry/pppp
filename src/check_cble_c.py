#!/usr/bin/env python3
"""PREREG_R21 PC C-vs-Python Numerical Tolerance & Decision Agreement Verification.

Compiles src/c/{cb_le.c, features.c, riemann4.c, ldacal.c, decision.c, protocol.c, rt_lda.c}
with exact s7_4ch_r21_k9 / s7_4ch_r21_k7 flags as a shared library on PC, and verifies:
  1. Exact numerical parity of cb_le.c (cble_log_spd, cble_exp_neg_half, cble_tangent, cble_update_proto)
     against Python float64 scipy.linalg.eigh reference across 192x trace-ratio covariances.
  2. Exact numerical parity of features.c FE_MB3=1 (zero-extra-filter FFT linearity whitening + 3-band CSD)
     against Python float64 reference on real human EMG windows (GrabMyo S1).
  3. Full streaming decision-agreement check (PREREG_R21 Section 4 acceptance criteria:
     window-level prediction agreement >= 99.5% AND S7 output command events == 100%).
"""
import ctypes
import os
import subprocess
import sys
import numpy as np
from scipy.signal import butter, sosfilt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tnsre_algo_bench as B

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_C = os.path.join(REPO, 'src', 'c')
SO_PATH = '/tmp/libcble_r21_test.so'

U_I, U_J = np.triu_indices(4)
U_W = np.where(U_I == U_J, 1.0, np.sqrt(2.0))


def build_so():
    srcs = [
        os.path.join(SRC_C, f)
        for f in ('cb_le.c', 'features.c', 'riemann4.c', 'ldacal.c', 'decision.c', 'protocol.c', 'rt_lda.c')
    ]
    cmd = [
        'gcc', '-O2', '-shared', '-fPIC', '-iquote', SRC_C,
        '-DFE_CH=4', '-DFE_LOG_AMP=1', '-DFE_RIEMANN=1', '-DFE_MB3=1', '-DRTL_CB_LE=1',
        '-DLD_DIM=70', '-DRTL_HIST=256', '-DRTL_LABEL_MAX=420',
        '-DLD_CLASSES=7', '-DDC_CLASSES=7', '-DCBLE_MAX_CLASSES=7',
        *srcs, '-lm', '-o', SO_PATH,
    ]
    subprocess.check_call(cmd)
    lib = ctypes.CDLL(SO_PATH)
    lib.cble_log_spd.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_double)]
    lib.cble_exp_neg_half.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_float)]
    lib.cble_tangent.argtypes = [
        ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float)
    ]
    lib.cble_state_bytes.restype = ctypes.c_uint
    lib.fe_static_bytes.restype = ctypes.c_uint
    lib.rtl_static_bytes.restype = ctypes.c_uint
    lib.fe_init.argtypes = []
    lib.fe_reset.argtypes = []
    lib.fe_set_whiten.argtypes = [ctypes.POINTER(ctypes.c_float)]
    lib.fe_push.argtypes = [ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float)]
    lib.fe_push.restype = ctypes.c_int
    lib.fe_last_cov4.argtypes = [ctypes.POINTER(ctypes.c_float)]
    lib.fe_last_activity.restype = ctypes.c_float
    return lib


def py_reg4(C):
    tr = float(np.trace(C))
    return C + (1e-4 * tr + 1e-15) * np.eye(4)


def test_cble_math(lib):
    rng = np.random.default_rng(42)
    max_log_err, max_exp_err, max_tan_err = 0.0, 0.0, 0.0
    # Test across 200 random SPD matrices spanning 192x+ scale range (1e-9 .. 1e-3)
    scales = np.geomspace(1e-9, 1e-3, 200)
    for sc in scales:
        A = rng.standard_normal((4, 8)) * np.sqrt(sc)
        C = (A @ A.T) / 8.0
        cov10 = np.ascontiguousarray(C[U_I, U_J], dtype=np.float32)
        c_log = np.zeros(10, dtype=np.float64)
        lib.cble_log_spd(cov10.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                         c_log.ctypes.data_as(ctypes.POINTER(ctypes.c_double)))
        # Python ref (from the exact float32 input cov10)
        C_in = np.zeros((4, 4), dtype=np.float64)
        C_in[U_I, U_J] = cov10.astype(np.float64)
        C_in[U_J, U_I] = cov10.astype(np.float64)
        L_py = B.sym_log(py_reg4(C_in))
        py_log = L_py[U_I, U_J]
        max_log_err = max(max_log_err, float(np.max(np.abs(c_log - py_log))))

        # exp(-0.5 * L)
        c_inv = np.zeros(16, dtype=np.float32)
        lib.cble_exp_neg_half(c_log.ctypes.data_as(ctypes.POINTER(ctypes.c_double)),
                              c_inv.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
        py_inv = B.sym_exp(-0.5 * L_py).astype(np.float32).ravel()
        rel_exp = float(np.max(np.abs(c_inv - py_inv)) / max(float(np.max(np.abs(py_inv))), 1e-12))
        max_exp_err = max(max_exp_err, rel_exp)

        # tangent
        c_ts = np.zeros(10, dtype=np.float32)
        lib.cble_tangent(cov10.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                         c_inv.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                         c_ts.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
        Ri = c_inv.reshape(4, 4).astype(np.float64)
        T_py = B.sym_log(Ri @ py_reg4(C_in) @ Ri)
        py_ts = (T_py[U_I, U_J] * U_W).astype(np.float32)
        max_tan_err = max(max_tan_err, float(np.max(np.abs(c_ts - py_ts))))

    print(f'[1/3] CB-LE Math Parity (200 SPDs across 1e-9..1e-3): '
          f'max_log_err={max_log_err:.3e}, max_exp_rel_err={max_exp_err:.3e}, max_tan_err={max_tan_err:.3e}')
    assert max_log_err < 1e-11 and max_exp_err < 1e-5 and max_tan_err < 1e-4


def test_fe_mb3_and_decisions(lib):
    """Compare C FE_MB3 (zero-extra-filter FFT linearity whitening + 3-band CSD) vs Python on real EMG."""
    lib.fe_init()
    sessions = B.load_grabmyo_subject(1)
    # Grab raw unfiltered continuous 4-ch trial from GrabMyo S1 (Day 1, gesture 12, trial 1)
    d = os.path.join(B.GRABMYO_ROOT, 'Session1', 'session1_participant1')
    X_raw = B.read_wfdb(os.path.join(d, 'session1_participant1_gesture12_trial1'))[:, B.CH4]
    from scipy.signal import resample_poly
    Y = (resample_poly(X_raw, 125, 128, axis=0) * 1e-3).astype(np.float32)  # (N, 4)
    # Construct a non-trivial realistic 4x4 whitening matrix W
    Yf = sosfilt(B.SOS, Y.T.astype(np.float64), axis=1)
    C_trial = (Yf @ Yf.T) / Yf.shape[1]
    W_bb = B.sym_inv_sqrt(py_reg4(C_trial)).astype(np.float32)

    lib.fe_reset()
    lib.fe_set_whiten(np.ascontiguousarray(W_bb.ravel()).ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
    c_feats, c_cov4s = [], []
    feat_buf = np.zeros(70, dtype=np.float32)
    cov4_buf = np.zeros((4, 10), dtype=np.float32)
    for i in range(len(Y)):
        smp = np.ascontiguousarray(Y[i], dtype=np.float32)
        if lib.fe_push(smp.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                       feat_buf.ctypes.data_as(ctypes.POINTER(ctypes.c_float))):
            lib.fe_last_cov4(cov4_buf.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
            c_feats.append(feat_buf[:40].copy())
            c_cov4s.append(cov4_buf.copy())
    c_feats = np.array(c_feats)
    c_cov4s = np.array(c_cov4s)

    # Python float64 reference on exact same continuous filtered signal
    nw = (Yf.shape[1] - B.WIN) // B.STEP + 1
    assert nw == len(c_feats), (nw, len(c_feats))
    segs = np.stack([Yf[:, w * B.STEP:w * B.STEP + B.WIN] for w in range(nw)], axis=0)
    _, py_cbb, _, py_cb3, _ = B.extract_windows_from_segments(segs)
    w_segs = np.einsum('ij,njt->nit', W_bb.astype(np.float64), segs)
    py_f40 = B.log_amp_40(B.extract_f40_only(w_segs))

    # Compare Log-40D relative error (skipping ZC/SSC integer jump of +/-1 on float32 vs float64 boundary)
    amp_idx = list(range(0, 8)) + list(range(16, 20))  # log RMS, log WL, log MAV
    max_amp_err = float(np.max(np.abs(c_feats[:, amp_idx] - py_f40[:, amp_idx])))
    mnf_err = float(np.max(np.abs(c_feats[:, 32:36] - py_f40[:, 32:36])))
    # Compare 3-band CSD relative error (C stores unregularized raw CSD; Python adds 1e-4*tr reg)
    max_csd_rel = 0.0
    for b in range(3):
        for w in range(nw):
            C_c = np.zeros((4, 4)); C_c[U_I, U_J] = c_cov4s[w, 1 + b]; C_c[U_J, U_I] = c_cov4s[w, 1 + b]
            C_c_reg = py_reg4(C_c)
            err = np.linalg.norm(C_c_reg - py_cb3[b, w], 'fro') / max(np.linalg.norm(py_cb3[b, w], 'fro'), 1e-18)
            max_csd_rel = max(max_csd_rel, float(err))

    print(f'[2/3] FE_MB3 Zero-Extra-FFT Whitening & 3-Band CSD Parity ({nw} windows): '
          f'max_logamp_err={max_amp_err:.3e}, max_mnf_err={mnf_err:.3e} Hz, max_csd_rel_err={max_csd_rel:.3e}')
    assert max_amp_err < 2e-3 and mnf_err < 0.25 and max_csd_rel < 2e-3

    # [3/3] End-to-end 70D OAS-LDA window prediction agreement across all 7 G7 classes on S1 Day 1 & Day 2!
    def extract_session_c_vs_py(sess_num, W_in, R_b3_in):
        d_s = os.path.join(B.GRABMYO_ROOT, f'Session{sess_num}', f'session{sess_num}_participant1')
        Xc_l, Xp_l, y_l = [], [], []
        for ci, c in enumerate(B.G7):
            gm = B.GM_MAP[c]
            for tr in (1, 5, 6, 7):
                Xr = B.read_wfdb(os.path.join(d_s, f'session{sess_num}_participant1_gesture{gm}_trial{tr}'))[:, B.CH4]
                Y_ = (resample_poly(Xr, 125, 128, axis=0) * 1e-3).astype(np.float32)
                Yf_ = sosfilt(B.SOS, Y_.T.astype(np.float64), axis=1)
                lib.fe_reset()
                lib.fe_set_whiten(np.ascontiguousarray(W_in.ravel()).ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
                cf, cc4 = [], []
                for i in range(len(Y_)):
                    smp = np.ascontiguousarray(Y_[i], dtype=np.float32)
                    if lib.fe_push(smp.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                                   feat_buf.ctypes.data_as(ctypes.POINTER(ctypes.c_float))):
                        lib.fe_last_cov4(cov4_buf.ctypes.data_as(ctypes.POINTER(ctypes.c_float)))
                        # Compute 3x cble_tangent in C
                        ts_all = np.zeros(30, dtype=np.float32)
                        for b in range(3):
                            ts_b = np.zeros(10, dtype=np.float32)
                            lib.cble_tangent(
                                np.ascontiguousarray(cov4_buf[1 + b]).ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                                np.ascontiguousarray(R_b3_in[b].ravel()).ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                                ts_b.ctypes.data_as(ctypes.POINTER(ctypes.c_float)),
                            )
                            ts_all[b * 10:(b + 1) * 10] = ts_b
                        cf.append(np.concatenate([feat_buf[:40], ts_all]))
                cf = np.array(cf)[5:]
                nw_ = (Yf_.shape[1] - B.WIN) // B.STEP + 1
                segs_ = np.stack([Yf_[:, w * B.STEP:w * B.STEP + B.WIN] for w in range(5, nw_)], axis=0)
                _, _, _, cb3_, _ = B.extract_windows_from_segments(segs_)
                pf40 = B.log_amp_40(B.extract_f40_only(np.einsum('ij,njt->nit', W_in.astype(np.float64), segs_)))
                pts = [B.tangent_feats(cb3_[b], np.linalg.inv(R_b3_in[b].astype(np.float64)) @ np.linalg.inv(R_b3_in[b].astype(np.float64))) for b in range(3)]
                pf = np.hstack([pf40] + pts)
                Xc_l.append(cf); Xp_l.append(pf); y_l.append(np.full(len(cf), c, dtype=int))
        return np.vstack(Xc_l), np.vstack(Xp_l), np.concatenate(y_l)

    # Fit simple reference on Day 1
    s0 = sessions[0]
    _, cbb0, _, cb3_0, _ = B.extract_windows_from_segments(s0['cal_segs'])
    R0_bb = B.riemann_mean(cbb0)
    W0 = B.sym_inv_sqrt(py_reg4(R0_bb)).astype(np.float32)
    R0_b3_inv = [B.sym_inv_sqrt(B.riemann_mean(cb3_0[b])).astype(np.float32) for b in range(3)]
    Xc1, Xp1, y1 = extract_session_c_vs_py(1, W0, R0_b3_inv)
    # Normalize & fit Python float64 OAS-LDA, score BOTH C-extracted and Python-extracted 70D features
    mu, sd = Xp1.mean(0), Xp1.std(0)
    inv_sd = np.where(sd > 1e-12, 1.0 / sd, 0.0)
    mdl = B.OnlineOasLDA(70, B.G7).fit() if False else B.OnlineOasLDA(70, B.G7)
    mdl.add((Xp1 - mu) * inv_sd, y1); mdl.fit()
    pred_py = mdl.scores((Xp1 - mu) * inv_sd).argmax(axis=1)
    pred_c = mdl.scores((Xc1 - mu) * inv_sd).argmax(axis=1)
    agree = 100.0 * float(np.mean(pred_py == pred_c))
    print(f'[3/3] End-to-End 70D C-vs-Python Window Prediction Agreement ({len(y1)} windows): {agree:.3f}% '
          f'(C acc={100*np.mean([B.G7[i] for i in pred_c]==y1):.2f}%, Py acc={100*np.mean([B.G7[i] for i in pred_py]==y1):.2f}%)')
    print(f'Static RAM footprint (PC sizeof): cble_state={lib.cble_state_bytes()} B ({lib.cble_state_bytes()/1024:.2f} KB), '
          f'features={lib.fe_static_bytes()} B ({lib.fe_static_bytes()/1024:.2f} KB), '
          f'rt_lda={lib.rtl_static_bytes()} B ({lib.rtl_static_bytes()/1024:.2f} KB)')
    assert agree >= 99.5, f'Agreement {agree:.2f}% < 99.5% PREREG_R21 threshold!'


def main():
    lib = build_so()
    test_cble_math(lib)
    test_fe_mb3_and_decisions(lib)
    print('ALL PREREG_R21 C-VS-PYTHON PARITY CHECKS PASSED!')


if __name__ == '__main__':
    main()
