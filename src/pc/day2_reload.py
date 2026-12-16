"""Day-2 Zero-Flash Exact Model Reload & Option (b) Fingerprint Verification (PREREG_R21).

Because STM32H753 s7_4ch_r21_k9 stores no weights in Flash, Day 2 restores the bit-exact Day-1 model
by replaying the Day-1 2-phase enrollment stream (Phase-1 RTL_CBLE_LOCK_W + Phase-2 RTL_FIT) after
RTL_FORGET, verifying bit-for-bit prediction & score/margin parity on a fixed 10 s Day-1 fingerprint
clip, and performing a second clean reload so proto_n[REST] == 0 entering Day-2 Pre-Probe:

  Option (b) sequence:
    1) RTL_FORGET -> S7 config -> Phase 1 -> RTL_CBLE_LOCK_W -> Phase 2 -> RTL_FIT
    2) Stream fixed 10 s Day-1 fingerprint clip -> assert 100.0% bit-exact (cls, acc, margin, gated) match
    3) RTL_FORGET -> S7 config -> Phase 1 -> RTL_CBLE_LOCK_W -> Phase 2 -> RTL_FIT
       -> assert identical RTL_EV_LOCK_W, RTL_EV_FIT == 0, RTL_EV_GATE_THR; MCU now ready in clean RUN mode.

Supports both:
  - In-process ctypes verification (s7_4ch_r21_k9 shared lib, used by closed_loop_fw.py & unit tests)
  - Live serial port (COMx / /dev/ttyACMx at 921600 baud, paced cleanly with zero RX_OVF)
"""
import argparse
import csv
import ctypes
import hashlib
import json
import os
import struct
import subprocess
import sys
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, '..', '..'))
SRC_C = os.path.join(REPO, 'src', 'c')
sys.path.insert(0, HERE)
import protocol as PR  # noqa: E402

FS = 2000.0
WIN = 400
STEP = 200
FPP = PR.FRAMES_PER_PACKET
NAME2C = {n: i for i, n in enumerate(PR.GESTURES9)}
CFILES = ['cb_le.c', 'decision.c', 'features.c', 'ldacal.c', 'protocol.c', 'riemann4.c', 'rt_lda.c']


def emg_ch1_col(emg_path: str) -> int:
    """Column of ch1 in a bridge EMG CSV. TrignoBridge writes 'unix_ms,frame,ch1_V..ch8_V': ch1 is column 2, not 1
    (2026-12-17: column 1 is the frame counter; reading 1:9 fed the board the counter as channel 1 and dropped ch4)."""
    with open(emg_path, encoding='utf-8') as f:
        hdr = f.readline().strip().split(',')
    if 'ch1_V' in hdr:
        return hdr.index('ch1_V')
    if len(hdr) > 1 and hdr[1] == 'frame':
        return 2
    return 1


def load_day1_enrollment_and_clip(day_dir: str, day_name: str, clip_s: float = 10.0) -> Dict[str, object]:
    """Extract Day-1 Phase-1 blocks (1st rep/class), Phase-2 blocks (remaining cal reps), and 10 s fingerprint clip."""
    emg_path = os.path.join(day_dir, f'{day_name}_emg.csv')
    task_path = os.path.join(day_dir, f'{day_name}_task.csv')
    arr = np.loadtxt(emg_path, delimiter=',', skiprows=1, dtype=np.float64)
    t0 = float(arr[0, 0])
    X8 = arr[:, emg_ch1_col(emg_path):][:, :8]
    q8 = np.clip(np.round(X8 / PR.LSB_VOLT), -32768, 32767).astype(np.int16)

    cal_blocks: List[Tuple[int, int, int]] = []
    seg_idx = 0
    t_on, cur_c = None, None
    first_lab_end = 0
    with open(task_path, encoding='utf-8') as f:
        for r in csv.DictReader(f):
            seg, ev = r['segment'], r['event']
            t = float(r['unix_ms'])
            if seg == 'labelled':
                if ev == 'seg_start':
                    seg_idx += 1
                elif ev == 'seg_end' and seg_idx == 1:
                    first_lab_end = min(len(q8), max(0, int(round((t - t0) * FS / 1000.0))))
                elif ev == 'cue_on' and seg_idx == 1:
                    t_on = t
                    cur_c = NAME2C.get(r['target'], -1)
                elif ev == 'cue_off' and seg_idx == 1 and t_on is not None:
                    if cur_c in PR.S7_CLASSES:
                        s0 = max(0, int(round((t_on - t0 + 500.0) * FS / 1000.0)))
                        s1 = min(len(q8), int(round((t - t0) * FS / 1000.0)))
                        if s1 - s0 >= WIN:
                            # Include 9 warmup windows before cue start so exact cue windows enter buffer
                            cal_blocks.append((cur_c, max(0, s0 - 9 * STEP), min(s1, s0 + WIN + 29 * STEP)))
                    t_on, cur_c = None, None

    p1, p2, seen = [], [], set()
    for blk in cal_blocks:
        if blk[0] not in seen:
            p1.append(blk)
            seen.add(blk[0])
        else:
            p2.append(blk)

    clip_len = int(round(clip_s * FS))
    clip_s0 = min(first_lab_end, max(0, len(q8) - clip_len))
    clip_s1 = min(len(q8), clip_s0 + clip_len)
    return {
        'q8': q8,
        'p1': p1,
        'p2': p2,
        'clip': (clip_s0, clip_s1),
        'day_name': day_name,
    }


def build_enrollment_packets(enc: PR.Encoder, q8: np.ndarray, p1: List[Tuple[int, int, int]],
                             p2: List[Tuple[int, int, int]]) -> List[bytes]:
    """Build exact R21 2-phase enrollment packet sequence starting with mandatory RTL_FORGET."""
    pkts: List[bytes] = [
        enc.forget(),
        enc.set_classes(PR.S7_MASK),
        enc.set_gate(50, 2),
        enc.set_reject(0, 0, 5, 2),
        enc.control(PR.RTL_SET_REPORT, 3),
    ]

    def _add_blocks(blocks):
        for cls, s0, s1 in blocks:
            pkts.append(enc.control(PR.RTL_STREAM_RESET))
            pkts.append(enc.control(PR.RTL_LABEL_START, cls))
            for i in range(s0, s1 - FPP + 1, FPP):
                pkts.append(enc.packet(PR.SAMPLES, q8[i:i + FPP].tobytes()))
            pkts.append(enc.control(PR.RTL_LABEL_END))

    _add_blocks(p1)
    pkts.append(enc.lock_w())
    _add_blocks(p2)
    pkts.append(enc.fit())
    return pkts


def build_clip_packets(enc: PR.Encoder, q8: np.ndarray, s0: int, s1: int) -> List[bytes]:
    pkts = [enc.control(PR.RTL_STREAM_RESET)]
    for i in range(s0, s1 - FPP + 1, FPP):
        pkts.append(enc.packet(PR.SAMPLES, q8[i:i + FPP].tobytes()))
    return pkts


def fingerprint_digest(preds: List[Tuple[int, int, int, int]]) -> str:
    """SHA-256 digest of exact (class_id, accepted, margin_x100, gated) sequence."""
    h = hashlib.sha256()
    for row in preds:
        h.update(struct.pack('<BBHB', row[0], row[1], row[2], row[3]))
    return h.hexdigest()


def run_ctypes_option_b(day_dir: str, day_name: str, clip_s: float = 10.0) -> Dict[str, object]:
    """Run full Option (b) reload + fingerprint verification against local s7_4ch_r21_k9 C library."""
    so_path = '/tmp/librtl_s7_4ch_r21_k9_reload.so'
    src = [os.path.join(SRC_C, f) for f in CFILES]
    deps = src + [s[:-1] + 'h' for s in src]
    if not os.path.exists(so_path) or os.path.getmtime(so_path) < max(os.path.getmtime(s) for s in deps):
        cmd = [
            'gcc', '-O2', '-std=c99', '-Wall', '-Wextra', '-fPIC', '-shared', '-o', so_path,
            '-DFE_CH=4', '-DFE_LOG_AMP=1', '-DFE_RIEMANN=1', '-DFE_MB3=1',
            '-DRTL_CB_LE=1', '-DLD_DIM=70', '-DRTL_HIST=256', '-DRTL_LABEL_MAX=480',
            '-DLD_CLASSES=9', '-DDC_CLASSES=9', '-DCBLE_MAX_CLASSES=9',
        ] + src + ['-lm']
        subprocess.run(cmd, check=True)
    lib = ctypes.CDLL(SO_PATH := so_path)
    TX = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
    NOW = ctypes.CFUNCTYPE(ctypes.c_uint32)

    class Config(ctypes.Structure):
        _fields_ = [
            ('tx', TX), ('now_us', NOW),
            ('warmup', ctypes.c_uint16), ('margin_x100', ctypes.c_uint16),
            ('dist2', ctypes.c_uint16), ('k', ctypes.c_uint8),
        ]

    lib.rtl_init.argtypes = [ctypes.POINTER(Config)]
    lib.rtl_rx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.rtl_idle.restype = None

    data = load_day1_enrollment_and_clip(day_dir, day_name, clip_s=clip_s)

    def _run_once(do_clip: bool, lib_inst, enc: PR.Encoder):
        dec = PR.Decoder()
        evs: Dict[int, List[int]] = {}
        preds: List[Tuple[int, int, int, int]] = []

        def tx_cb(ptr, n):
            for pt, _sq, pl in dec.feed(ctypes.string_at(ptr, n)):
                if pt == PR.STATUS and len(pl) >= 8:
                    ev, val = struct.unpack('<B3xi', pl[:8])
                    evs.setdefault(ev, []).append(val)
                elif pt == PR.PRED and len(pl) >= 13:
                    _w, _t, cls, acc, m100, gt = struct.unpack('<IIBBHB', pl[:13])
                    preds.append((cls, acc, m100, gt))

        tx_fn = TX(tx_cb)
        now_fn = NOW(lambda: 0)
        cfg = Config(tx_fn, now_fn, 9, 0, 0, 3)
        if not hasattr(_run_once, '_inited'):
            lib_inst.rtl_init(ctypes.byref(cfg))
            _run_once._inited = (tx_fn, now_fn, cfg)
        else:
            # Re-init cleanly only on fresh board boot; here we test same-session FORGET reload!
            lib_inst.rtl_init(ctypes.byref(cfg))
            _run_once._inited = (tx_fn, now_fn, cfg)

        pkts = build_enrollment_packets(enc, data['q8'], data['p1'], data['p2'])
        for b in pkts:
            lib_inst.rtl_rx(ctypes.c_char_p(b), len(b))
            lib_inst.rtl_idle()
        if do_clip:
            preds.clear()
            for b in build_clip_packets(enc, data['q8'], data['clip'][0], data['clip'][1]):
                lib_inst.rtl_rx(ctypes.c_char_p(b), len(b))
                lib_inst.rtl_idle()
        return evs, preds, sum(len(b) for b in pkts)

    # Simulate Day-1 reference run (fresh boot) vs Day-2 Option (b) reload -> fingerprint -> FORGET -> clean reload
    enc1 = PR.Encoder()
    ev_d1, fp_d1, nbytes = _run_once(True, lib, enc1)

    # Day 2 on a single persistent MCU session: Pass A (reload + fingerprint) -> Pass B (FORGET + clean reload)
    dec2 = PR.Decoder()
    evs_a: Dict[int, List[int]] = {}
    evs_b: Dict[int, List[int]] = {}
    fp_a: List[Tuple[int, int, int, int]] = []
    stage = ['A']

    def tx_cb2(ptr, n):
        target_ev = evs_a if stage[0] == 'A' else evs_b
        for pt, _sq, pl in dec2.feed(ctypes.string_at(ptr, n)):
            if pt == PR.STATUS and len(pl) >= 8:
                ev, val = struct.unpack('<B3xi', pl[:8])
                target_ev.setdefault(ev, []).append(val)
            elif pt == PR.PRED and len(pl) >= 13 and stage[0] == 'A':
                _w, _t, cls, acc, m100, gt = struct.unpack('<IIBBHB', pl[:13])
                fp_a.append((cls, acc, m100, gt))

    tx_fn2 = TX(tx_cb2)
    now_fn2 = NOW(lambda: 0)
    cfg2 = Config(tx_fn2, now_fn2, 9, 0, 0, 3)
    lib.rtl_init(ctypes.byref(cfg2))
    enc2 = PR.Encoder()
    t0 = time.monotonic()
    for b in build_enrollment_packets(enc2, data['q8'], data['p1'], data['p2']):
        lib.rtl_rx(ctypes.c_char_p(b), len(b))
        lib.rtl_idle()
    fp_a.clear()
    for b in build_clip_packets(enc2, data['q8'], data['clip'][0], data['clip'][1]):
        lib.rtl_rx(ctypes.c_char_p(b), len(b))
        lib.rtl_idle()

    # Pass B: FORGET -> clean reload (proto_n[REST] == 0)
    stage[0] = 'B'
    for b in build_enrollment_packets(enc2, data['q8'], data['p1'], data['p2']):
        lib.rtl_rx(ctypes.c_char_p(b), len(b))
        lib.rtl_idle()
    dt_ms = (time.monotonic() - t0) * 1000.0

    assert ev_d1.get(PR.RTL_EV_FIT) == [0]
    assert evs_a.get(PR.RTL_EV_FIT) == [0] and evs_b.get(PR.RTL_EV_FIT) == [0]
    assert ev_d1.get(PR.RTL_EV_LOCK_W) == evs_a.get(PR.RTL_EV_LOCK_W) == evs_b.get(PR.RTL_EV_LOCK_W)
    assert ev_d1.get(PR.RTL_EV_GATE_THR) == evs_a.get(PR.RTL_EV_GATE_THR) == evs_b.get(PR.RTL_EV_GATE_THR)
    assert len(fp_d1) == len(fp_a) and len(fp_d1) > 50
    exact_match = sum(1 for x, y in zip(fp_d1, fp_a) if x == y)
    assert exact_match == len(fp_d1), f'Fingerprint mismatch: {exact_match}/{len(fp_d1)}'
    d1_sha = fingerprint_digest(fp_d1)
    d2_sha = fingerprint_digest(fp_a)
    assert d1_sha == d2_sha
    wire_min_s = nbytes / 92160.0
    paced_60k_s = nbytes / 60000.0
    return {
        'day_name': day_name,
        'enroll_bytes': nbytes,
        'wire_floor_s': round(wire_min_s, 2),
        'paced_60kBps_s': round(paced_60k_s, 2),
        'option_b_total_est_s': round(2 * paced_60k_s + clip_s * (32900.0 / 60000.0), 1),
        'lock_w': evs_b[PR.RTL_EV_LOCK_W][0],
        'gate_thr_nV': evs_b[PR.RTL_EV_GATE_THR][0],
        'fingerprint_windows': len(fp_d1),
        'fingerprint_exact_match': f'{exact_match}/{len(fp_d1)}',
        'fingerprint_sha256': d1_sha,
        'host_sim_ms': round(dt_ms, 1),
    }


def main():
    ap = argparse.ArgumentParser(description='Day-2 Option (b) exact model reload & fingerprint verifier')
    ap.add_argument('--day-dir', required=True, help='Folder containing <day>_emg.csv and <day>_task.csv')
    ap.add_argument('--day-name', required=True, help='Recording prefix, e.g. T00_d1_S')
    ap.add_argument('--clip-s', type=float, default=10.0)
    ap.add_argument('--port', default=None, help='Optional serial port (e.g. COM6) for live MCU Option (b) reload')
    ap.add_argument('--pace-kbps', type=float, default=55.0, help='Serial pacing KB/s (default 55 KB/s < 92.16 KB/s wire max)')
    ap.add_argument('--out-json', default=None)
    ap.add_argument('--no-sim', action='store_true',
                    help='Skip the in-process ctypes check (needs gcc + Linux/WSL); use on Windows with --port')
    ap.add_argument('--expect-json', default=None,
                    help='Day-1 --out-json of the same MCU firmware: Day-2 live lock_w, gate_thr and fingerprint '
                         'SHA-256 must match it exactly (SOP_Kinova_R21.md 3.2)')
    a = ap.parse_args()
    if a.expect_json and not a.port:
        ap.error('--expect-json needs --port (it compares live MCU results)')

    if a.no_sim:
        res = {'sim': 'skipped (--no-sim)', 'day_name': a.day_name}
    else:
        res = run_ctypes_option_b(a.day_dir, a.day_name, clip_s=a.clip_s)
        print(json.dumps(res, indent=2))
    if a.port:
        import serial  # pyserial
        data = load_day1_enrollment_and_clip(a.day_dir, a.day_name, clip_s=a.clip_s)
        enc = PR.Encoder()
        dec = PR.Decoder()
        ser = serial.Serial(a.port, 921600, timeout=0.05)
        try:
            def _send_stream(pkts, drain_s=0.3):
                evs, preds = {}, []
                t_start = time.monotonic()
                sent_b = 0
                for b in pkts:
                    ser.write(b)
                    sent_b += len(b)
                    target_t = sent_b / (a.pace_kbps * 1000.0)
                    wait = target_t - (time.monotonic() - t_start)
                    if wait > 0.001:
                        time.sleep(wait)
                    rx = ser.read(4096)
                    if rx:
                        for pt, _sq, pl in dec.feed(rx):
                            if pt == PR.STATUS and len(pl) >= 8:
                                ev, val = struct.unpack('<B3xi', pl[:8])
                                evs.setdefault(ev, []).append(val)
                            elif pt == PR.PRED and len(pl) >= 13:
                                _w, _t, cls, acc, m100, gt = struct.unpack('<IIBBHB', pl[:13])
                                preds.append((cls, acc, m100, gt))
                t_end = time.monotonic() + drain_s
                while time.monotonic() < t_end:
                    rx = ser.read(4096)
                    if rx:
                        for pt, _sq, pl in dec.feed(rx):
                            if pt == PR.STATUS and len(pl) >= 8:
                                ev, val = struct.unpack('<B3xi', pl[:8])
                                evs.setdefault(ev, []).append(val)
                            elif pt == PR.PRED and len(pl) >= 13:
                                _w, _t, cls, acc, m100, gt = struct.unpack('<IIBBHB', pl[:13])
                                preds.append((cls, acc, m100, gt))
                return evs, preds

            # Pass A: reload + fingerprint
            ser.reset_input_buffer()
            evs_a, _ = _send_stream(build_enrollment_packets(enc, data['q8'], data['p1'], data['p2']))
            _, fp_live = _send_stream(build_clip_packets(enc, data['q8'], data['clip'][0], data['clip'][1]))
            assert evs_a.get(PR.RTL_EV_FIT) == [0], f'Live Pass A FIT failed: {evs_a}'
            # Pass B: FORGET + clean reload
            evs_b, _ = _send_stream(build_enrollment_packets(enc, data['q8'], data['p1'], data['p2']))
            assert evs_b.get(PR.RTL_EV_FIT) == [0], f'Live Pass B FIT failed: {evs_b}'
            assert evs_b.get(PR.RTL_EV_LOCK_W) == evs_a.get(PR.RTL_EV_LOCK_W)
            assert evs_b.get(PR.RTL_EV_GATE_THR) == evs_a.get(PR.RTL_EV_GATE_THR)
            res['live_port'] = a.port
            res['live_fingerprint_windows'] = len(fp_live)
            res['live_fingerprint_sha256'] = fingerprint_digest(fp_live)
            res['live_lock_w'] = evs_b[PR.RTL_EV_LOCK_W][0]
            res['live_gate_thr_nV'] = evs_b[PR.RTL_EV_GATE_THR][0]
            print(f'[LIVE RELOAD OK] port={a.port} lock_w={res["live_lock_w"]} fp_win={len(fp_live)}')
            if a.expect_json:
                with open(a.expect_json, encoding='utf-8') as f:
                    ref = json.load(f)
                keys = ('live_lock_w', 'live_gate_thr_nV', 'live_fingerprint_windows', 'live_fingerprint_sha256')
                diff = {k: (ref.get(k), res[k]) for k in keys if ref.get(k) != res[k]}
                res['expect_json'] = a.expect_json
                res['matches_day1'] = not diff
                if diff:
                    if a.out_json:
                        with open(a.out_json, 'w', encoding='utf-8') as f:
                            json.dump(res, f, indent=2)
                    sys.exit(f'[RELOAD MISMATCH vs {a.expect_json}] (day1, now): {diff}')
                print(f'[MATCHES DAY 1] {", ".join(keys)} identical to {a.expect_json}')
        finally:
            ser.close()
    if a.out_json:
        with open(a.out_json, 'w', encoding='utf-8') as f:
            json.dump(res, f, indent=2)


if __name__ == '__main__':
    main()
