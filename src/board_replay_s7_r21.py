#!/usr/bin/env python3
"""PREREG_R21 2 kHz Real-Time STM32H753ZI Board Replay & Timing Verification (s7_4ch_r21_k9, 70-D CB-LE).

Exercises the complete live MCU pipeline at 2000 Hz over UART 921600 (COM6):
  1) All S7 cued calibration blocks from T00_d1_S -> RTL_FIT (measures exact on-board RTL_EV_FIT_US).
  2) Real-time 2 kHz streaming run windows + 4 confirmed RTL_LABEL_RANGE hindsight updates spanning
     4 active classes (triggering live CB-LE seen_classes >= 3 activation + 70x70 OAS-LDA refit,
     measuring exact on-board RTL_EV_TASK_US per update).
  3) Decodes board rx.bin vs PC s7_4ch_r21_k9 shared library: reports exact on-board E2E latency
     (median/P95/P99 ms), FIT_US, CB-LE+LDA update us, DIAG_STACK peak, CRC errors, and
     Board-vs-PC window prediction agreement (>=99.5%) & S7 command event agreement (100%).
"""
import argparse
import csv
import ctypes
import json
import os
import struct
import subprocess
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SRC_C = os.path.join(HERE, 'c')
sys.path.insert(0, os.path.join(HERE, 'pc'))
import protocol as PR  # noqa: E402

CL = [0, 1, 2, 3, 6, 7, 8]  # S7 classes inside 9-slot protocol
NAMES_9 = ['WristExt', 'WristFlex', 'RadialDev', 'UlnarDev', 'Point', 'ThumbUp', 'HandOpen', 'Fist', 'Rest']
NAME2C = {n: i for i, n in enumerate(NAMES_9)}
MASK = sum(1 << c for c in CL)
LABEL_START, LABEL_END, FIT, SET_REPORT = 2, 3, 4, 6
SET_GATE, SET_CLASSES, LABEL_RANGE, CBLE_LOCK_W = 13, 14, 15, 16
SET_K, SET_STOP_K = 8, 9
WIN, STEP, FS = 400, 200, 2000.0
FPP = PR.FRAMES_PER_PACKET  # 20 frames = 10 ms at 2000 Hz
SO_PATH = '/tmp/librtl_s7_4ch_r21_k9.so'

TX = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
NOW = ctypes.CFUNCTYPE(ctypes.c_uint32)


class Config(ctypes.Structure):
    _fields_ = [
        ('tx', TX), ('now_us', NOW),
        ('warmup', ctypes.c_uint16), ('margin_x100', ctypes.c_uint16),
        ('dist2', ctypes.c_uint16), ('k', ctypes.c_uint8),
    ]


def ctl(enc, sub, payload=b''):
    return enc.packet(PR.CONTROL, bytes([sub]) + payload)


def _emg_ch1_col(path):
    """bridge EMG CSV is 'unix_ms,frame,ch1_V..ch8_V': ch1 is column 2 (2026-12-17 fix: 1:9 read the frame counter)"""
    with open(path, encoding='utf-8') as f:
        hdr = f.readline().strip().split(',')
    return hdr.index('ch1_V') if 'ch1_V' in hdr else (2 if len(hdr) > 1 and hdr[1] == 'frame' else 1)


def load_t00_emg_and_cal(root, day):
    """Pure-CSV loader for T00_d1_S_emg.csv and T00_d1_S_task.csv (zero pandas dependency)."""
    folder = os.path.join(root, day)
    # Load raw 8-ch EMG (V) and start unix_ms
    emg_path = os.path.join(folder, f'{day}_emg.csv')
    with open(emg_path, encoding='utf-8') as f:
        header = f.readline().strip().split(',')
    # Columns: unix_ms, ch0..ch7 (or similar)
    arr = np.loadtxt(emg_path, delimiter=',', skiprows=1, dtype=np.float64)
    t0_ms = float(arr[0, 0])
    X8 = arr[:, _emg_ch1_col(emg_path):][:, :8]  # ch1..ch8 in Volts
    nw = (len(X8) - WIN) // STEP + 1

    # Parse labelled calibration blocks from _task.csv
    runs = []
    t_on, cur_cls = None, None
    in_first_labelled = False
    seen_first_end = False
    with open(os.path.join(folder, f'{day}_task.csv'), encoding='utf-8') as f:
        for r in csv.DictReader(f):
            seg, ev = r['segment'], r['event']
            if seg != 'labelled' or seen_first_end:
                continue
            if ev == 'seg_start':
                in_first_labelled = True
            elif ev == 'seg_end' and in_first_labelled:
                seen_first_end = True
            elif ev == 'cue_on':
                t_on = float(r['unix_ms'])
                cur_cls = NAME2C.get(r['target'], -1)
            elif ev == 'cue_off' and t_on is not None:
                t_off = float(r['unix_ms'])
                if cur_cls in CL:
                    # Windows starting >= 0.5 s after cue onset and ending before cue offset, cap 30
                    s0 = int(round((t_on - t0_ms + 500.0) * FS / 1000.0))
                    s1 = int(round((t_off - t0_ms) * FS / 1000.0))
                    w_a = max(0, (s0 + STEP - 1) // STEP)
                    w_b = min(nw - 1, (s1 - WIN) // STEP)
                    if w_b >= w_a:
                        w_b = min(w_b, w_a + 29)
                        runs.append((w_a, w_b, cur_cls))
                t_on, cur_cls = None, None
    return X8, runs


def build_pc_lib():
    srcs = [
        os.path.join(SRC_C, f)
        for f in ('cb_le.c', 'features.c', 'riemann4.c', 'ldacal.c', 'decision.c', 'protocol.c', 'rt_lda.c')
    ]
    cmd = [
        'gcc', '-O2', '-shared', '-fPIC', '-iquote', SRC_C,
        '-DFE_CH=4', '-DFE_LOG_AMP=1', '-DFE_RIEMANN=1', '-DFE_MB3=1', '-DRTL_CB_LE=1',
        '-DLD_DIM=70', '-DRTL_HIST=256', '-DRTL_LABEL_MAX=480',
        '-DLD_CLASSES=9', '-DDC_CLASSES=9', '-DCBLE_MAX_CLASSES=9',
        *srcs, '-lm', '-o', SO_PATH,
    ]
    subprocess.check_call(cmd)
    lib = ctypes.CDLL(SO_PATH)
    lib.rtl_init.argtypes = [ctypes.POINTER(Config)]
    lib.rtl_rx.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
    lib.rtl_idle.argtypes = []
    return lib


def cmd_make(a):
    os.makedirs(a.out, exist_ok=True)
    X, runs = load_t00_emg_and_cal(a.dir, a.day)
    q_full = np.clip(np.round(X.astype(np.float64) / 2.5e-7), -32768, 32767).astype(np.int16)
    if a.compact:
        # Stitch exact real T00_d1_S cue segments (first 2 blocks per S7 class -> ~280 cal windows)
        # followed by continuous real run stream -> total ~50s real-time 2 kHz replay!
        chunks = [q_full[:WIN * 3]]  # 0.6s warmup
        cur_w = (WIN * 3 - WIN) // STEP + 1
        new_runs = []
        # Group up to 3 cues per S7 class, then interleave round-robin:
        # Pass 1 (1 cue/class) -> RTL_CBLE_LOCK_W (locks Day-1 W_bb)
        # Pass 2 & 3 (2 cues/class) -> recorded WITH W_bb ACTIVE -> RTL_FIT!
        by_c = {c: [] for c in CL}
        for wa, wb, g in runs:
            if len(by_c[g]) < 3:
                by_c[g].append((wa, wb, g))
        ordered_runs = []
        for p_idx in range(3):
            for c in CL:
                if p_idx < len(by_c[c]):
                    ordered_runs.append(by_c[c][p_idx])
        for wa, wb, g in ordered_runs:
            wb_c = min(wb, wa + 19)
            s0 = wa * STEP
            s1 = wb_c * STEP + WIN
            seg = q_full[s0:s1]
            start_s = sum(len(c_) for c_ in chunks)
            chunks.append(seg)
            w_first = (start_s + STEP - 1) // STEP
            w_last = (start_s + len(seg) - WIN) // STEP
            if w_last >= w_first:
                new_runs.append((w_first, w_last, g))
        # Append continuous real task run segment from after original cal
        run_s0 = (max(b_ for _, b_, _ in runs) + 5) * STEP
        run_len = (a.run_windows + 20) * STEP + WIN
        chunks.append(q_full[run_s0:min(len(q_full), run_s0 + run_len)])
        q = np.vstack(chunks)
        runs = new_runs
    else:
        q = q_full
    n_pk = len(q) // FPP
    cal_win_tot = sum(b_ - a_ + 1 for a_, b_, _ in runs)

    before = {(a_ * STEP + WIN) // FPP - 1: g for a_, _, g in runs}
    after = {(b_ * STEP + WIN) // FPP - 1 for _, b_, _ in runs}
    # 2-phase Day-1 enrollment (PREREG_R21 Addendum): lock W_bb after the first block of every S7 class!
    first_seen = {}
    for wa, wb, g in runs:
        if g not in first_seen:
            first_seen[g] = (wb * STEP + WIN) // FPP - 1
    lock_w_after = max(first_seen.values()) if len(first_seen) == len(CL) else -1
    fit_after = max(after)
    if lock_w_after >= fit_after:
        lock_w_after = -1
    end_pk = min(n_pk, fit_after + 1 + a.run_windows * (STEP // FPP))

    # Schedule 4 confirmed RTL_LABEL_RANGE updates across 4 distinct active S7 classes during run phase
    fit_win = (fit_after + 1 - WIN // FPP) // (STEP // FPP) + 1
    range_triggers = [
        (fit_after + 1 + 80 * (STEP // FPP), fit_win + 40, fit_win + 60, 0),
        (fit_after + 1 + 150 * (STEP // FPP), fit_win + 110, fit_win + 130, 1),
        (fit_after + 1 + 220 * (STEP // FPP), fit_win + 180, fit_win + 200, 2),
        (fit_after + 1 + 290 * (STEP // FPP), fit_win + 250, fit_win + 270, 3),
    ]
    trig_map = {pk: (w0, w1, cls) for pk, w0, w1, cls in range_triggers}

    enc = PR.Encoder()
    stream = bytearray()
    sched = []
    t_s = 0.0

    def emit(b, dt=0.0):
        nonlocal t_s
        stream.extend(b)
        sched.append((len(stream), t_s))
        t_s += dt

    cfg = (ctl(enc, SET_CLASSES, struct.pack('<H', MASK))
           + ctl(enc, SET_GATE, bytes([50, 2]))
           + ctl(enc, SET_K, bytes([5]))
           + ctl(enc, SET_STOP_K, bytes([2]))
           + ctl(enc, SET_REPORT, bytes([3]))
           + ctl(enc, PR.STREAM_RESET))
    emit(cfg, 0.05)

    win_pk_map = {}
    sample_count = 0
    for k in range(end_pk):
        b = b''
        if k in before:
            b += ctl(enc, LABEL_START, bytes([before[k]]))
        b += enc.packet(PR.SAMPLES, q[k * FPP:(k + 1) * FPP].tobytes())
        if k in after:
            b += ctl(enc, LABEL_END)
        if k == lock_w_after:
            b += ctl(enc, CBLE_LOCK_W)
        if k == fit_after:
            b += ctl(enc, FIT)
        if k in trig_map:
            w0, w1, cls = trig_map[k]
            b += ctl(enc, LABEL_RANGE, struct.pack('<IIB', w0, w1, cls))
        sched_idx = len(sched)
        dt_wait = 1.0 if k == fit_after else (0.25 if (k in trig_map or k == lock_w_after) else (FPP / FS))
        emit(b, dt_wait)
        sample_count += FPP
        if sample_count >= WIN and (sample_count - WIN) % STEP == 0:
            w1 = (sample_count - WIN) // STEP + 1
            win_pk_map[w1] = sched_idx

    with open(os.path.join(a.out, 'stream.bin'), 'wb') as f:
        f.write(stream)
    with open(os.path.join(a.out, 'schedule.csv'), 'w', encoding='utf-8') as f:
        f.write('end,time_s\n')
        for e, ts in sched:
            f.write(f'{e},{ts:.6f}\n')
    meta = dict(day=a.day, fit_after_pk=fit_after, end_pk=end_pk,
                cal_windows=cal_win_tot, run_windows=a.run_windows,
                duration_s=round(t_s, 2), win_pk_map=win_pk_map)
    with open(os.path.join(a.out, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f)
    print(f'MADE {a.out}: {len(stream)} B, {len(sched)} pkts, cal={cal_win_tot} win, '
          f'run={a.run_windows} win + 4 RTL_LABEL_RANGE CB-LE updates, duration={t_s:.1f}s')


def parse_stream(raw):
    dec = PR.Decoder()
    preds, cmds, stats = [], [], []
    pos = 0
    for b in raw:
        pos += 1
        for t, _, p in dec.feed(bytes([b])):
            if t == PR.PRED:
                w_, _, cls, acc, margin, gated = struct.unpack('<IIBBHB', p[:13])
                preds.append((w_, cls, acc, margin, gated, pos))
            elif t == PR.COMMAND:
                w_, _, cmd, cls, _ = struct.unpack('<IIBBH', p[:12])
                cmds.append((w_, cmd, cls))
            elif t == PR.STATUS:
                ev, val = struct.unpack('<B3xi', p[:8])
                stats.append((ev, val))
    return preds, cmds, stats, dec.crc_errors


def cmd_decode(a):
    with open(os.path.join(a.out, 'meta.json'), encoding='utf-8') as f:
        meta = json.load(f)
    win_pk_map = {int(k): v for k, v in meta['win_pk_map'].items()}

    rx_raw = open(os.path.join(a.out, 'rx.bin'), 'rb').read()
    b_preds, b_cmds, b_stats, b_crc = parse_stream(rx_raw)

    lib = build_pc_lib()
    pc_rx = bytearray()
    tx_cb = TX(lambda p, n: pc_rx.extend(ctypes.string_at(p, n)))
    lib.rtl_init(ctypes.byref(Config(tx_cb, NOW(0), 9, 0, 0, 3)))

    stream = open(os.path.join(a.out, 'stream.bin'), 'rb').read()
    sched = []
    with open(os.path.join(a.out, 'schedule.csv'), encoding='utf-8') as f:
        next(f)
        for line in f:
            e, _ = line.strip().split(',')
            sched.append(int(e))

    prev = 0
    for end in sched:
        chunk = stream[prev:end]
        lib.rtl_rx(chunk, len(chunk))
        lib.rtl_idle()
        prev = end

    p_preds, p_cmds, p_stats, p_crc = parse_stream(bytes(pc_rx))

    tx_ms = {}
    with open(os.path.join(a.out, 'tx_log.csv'), encoding='utf-8') as f:
        for line in f:
            if line[0].isdigit():
                k, ms = line.strip().split(',')
                tx_ms[int(k)] = float(ms)
    rx_bytes, rx_ms = [], []
    with open(os.path.join(a.out, 'rx_log.csv'), encoding='utf-8') as f:
        for line in f:
            if line[0].isdigit():
                nb, ms = line.strip().split(',')
                rx_bytes.append(int(nb))
                rx_ms.append(float(ms))
    rx_bytes, rx_ms = np.array(rx_bytes), np.array(rx_ms)

    lats = []
    for w_, cls, acc, margin, gated, end_b in b_preds:
        if w_ in win_pk_map and win_pk_map[w_] in tx_ms:
            idx = int(np.searchsorted(rx_bytes, end_b, side='left'))
            if idx < len(rx_ms):
                lats.append(rx_ms[idx] - tx_ms[win_pk_map[w_]])

    pm = {x[0]: x for x in p_preds}
    common = [(b, pm[b[0]]) for b in b_preds if b[0] in pm]
    cls_ok = sum(1 for b, p in common if b[1] == p[1])
    gate_ok = sum(1 for b, p in common if b[4] == p[4])
    acc_ok = sum(1 for b, p in common if b[2] == p[2])
    cmd_exact = (b_cmds == p_cmds)

    fit_us = [v for e, v in b_stats if e == 17]
    fit_res = [v for e, v in b_stats if e == 1]
    lock_w = [v for e, v in b_stats if e == 22]
    rng_us = [v for e, v in b_stats if e == 19]
    rng_res = [v for e, v in b_stats if e == 21]
    stacks = [v for e, v in b_stats if e == 10]
    rx_hw = [v for e, v in b_stats if e == 9]
    rx_ovf = [v for e, v in b_stats if e == 11]
    rx_err = [v for e, v in b_stats if e == 12]

    print('=== LIVE STM32H753ZI HARDWARE VERIFICATION (s7_4ch_r21_k9, 70-D CB-LE, 2-Phase W_bb + Double-Buffer) ===')
    print(f'Board CRC errors      : {b_crc} (PC: {p_crc})')
    print(f'Board RTL_EV_LOCK_W   : {lock_w} (Phase-1 windows used to lock Day-1 W_bb)')
    print(f'Board FIT result/time : res={fit_res}, FIT_US={fit_us} us ({[round(v/1000, 2) for v in fit_us]} ms)')
    print(f'Board CB-LE+LDA update: RTL_EV_RANGE={rng_res}, TASK_US={rng_us} us ({[round(v/1000, 2) for v in rng_us]} ms)')
    print(f'Board DIAG_STACK peak : {max(stacks) if stacks else "N/A"} B | RX_HW={max(rx_hw) if rx_hw else "N/A"} B | OVF={max(rx_ovf) if rx_ovf else 0} | ERR={max(rx_err) if rx_err else 0}')
    if lats:
        la = np.array(lats)
        print(f'E2E Window Latency    : n={len(la)}, median={np.median(la):.2f} ms, P95={np.percentile(la,95):.2f} ms, P99={np.percentile(la,99):.2f} ms, max={np.max(la):.2f} ms')
    win_agr = 100.0 * cls_ok / max(len(common), 1)
    print(f'Board-vs-PC Agreement : {cls_ok}/{len(common)} ({win_agr:.3f}%) class, {gate_ok}/{len(common)} gate, {acc_ok}/{len(common)} accept')
    print(f'S7 Output Commands    : board={len(b_cmds)}, PC={len(p_cmds)}, exact_match={cmd_exact}')
    if not cmd_exact:
        print('  Board cmds:', b_cmds[:10])
        print('  PC cmds   :', p_cmds[:10])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    m = sub.add_parser('make')
    m.add_argument('--dir', default='/mnt/d/selftest_data/T00')
    m.add_argument('--day', default='T00_d1_S')
    m.add_argument('--out', default=os.path.join(REPO, 'build', 'board_replay_s7_r21'))
    m.add_argument('--run-windows', type=int, default=350)
    m.add_argument('--compact', action='store_true')
    d = sub.add_parser('decode')
    d.add_argument('--out', default=os.path.join(REPO, 'build', 'board_replay_s7_r21'))
    a = ap.parse_args()
    if a.cmd == 'make':
        cmd_make(a)
    else:
        cmd_decode(a)


if __name__ == '__main__':
    main()
