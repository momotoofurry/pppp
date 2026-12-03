#!/usr/bin/env python3
"""2 kHz real-time STM32H753 board replay & timing verification for s7_4ch_r20 (50-D).
1) make:   builds build/board_replay_s7_r20/{stream.bin, schedule.csv, meta.json} from T00_d1_S
           (all S7 cued calibration blocks -> FIT -> 2 s pause -> 1,500 real-time run windows at 2 kHz).
2) (send): powershell -ExecutionPolicy Bypass -File src/pc/serial_replay.ps1 -Dir build/board_replay_s7_r20 -Port COM6 -TailS 3
3) decode: compares board rx.bin against PC librtl_s7_4ch_r20.so window-by-window and reports
           exact on-board fit time (RTL_EV_FIT_US), E2E latency (median/P95/P99), and agreement.
"""
import argparse
import ctypes
import json
import os
import struct
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'pc'))
import check_rt_lda as R  # noqa: E402
import check_rt_s7_r20 as R20  # noqa: E402
import protocol as PR  # noqa: E402
import selftest_analysis as SA  # noqa: E402
import selftest9_analysis as S9  # noqa: E402

CL = S9.SETS['S7']
MASK = sum(1 << c for c in CL)
SET_GATE, SET_CLASSES = 13, 14
SET_K, SET_STOP_K = 8, 9
FPP = PR.FRAMES_PER_PACKET  # 20 frames = 10 ms at 2000 Hz


def cmd_make(a):
    os.makedirs(a.out, exist_ok=True)
    folder = S9.day_folder(a.dir, a.day)
    X, t0, _ = SA.load_emg(os.path.join(folder, f'{a.day}_emg.csv'))
    q = np.clip(np.round(X.astype(np.float64) / 2.5e-7), -32768, 32767).astype(np.int16)
    n_pk = len(q) // FPP
    nw = (len(q) - SA.WIN) // SA.STEP + 1
    day = S9.load_day(a.dir, a.day, 4.0, frozenset(CL))

    rows, labs = day['cal_rows'], day['cal_lab']
    runs = []
    i = 0
    while i < len(rows):
        j = i + 1
        while j < len(rows) and rows[j] == rows[j - 1] + 1 and labs[j] == labs[i]:
            j += 1
        runs.append((int(rows[i]), int(rows[j - 1]), int(labs[i])))
        i = j

    before = {(a_ * SA.STEP + SA.WIN) // FPP - 1: g for a_, _, g in runs}
    after = {(b_ * SA.STEP + SA.WIN) // FPP - 1 for _, b_, _ in runs}
    fit_after = max(after)
    end_pk = min(n_pk, fit_after + 1 + a.run_windows * (SA.STEP // FPP))

    enc = PR.Encoder()
    stream = bytearray()
    sched = []  # (end_byte, send_time_s)
    t_s = 0.0

    def emit(b, dt=0.0):
        nonlocal t_s
        stream.extend(b)
        sched.append((len(stream), t_s))
        t_s += dt

    # Init config packets
    cfg = (R.ctl(enc, SET_CLASSES, struct.pack('<H', MASK))
           + R.ctl(enc, SET_GATE, bytes([50, 2]))
           + R.ctl(enc, SET_K, bytes([5]))
           + R.ctl(enc, SET_STOP_K, bytes([2]))
           + R.ctl(enc, R.SET_REPORT, bytes([3]))
           + R.ctl(enc, PR.STREAM_RESET))
    emit(cfg, 0.05)

    win_pk_map = {}  # board_window_1based -> schedule_index
    sample_count = 0
    for k in range(end_pk):
        b = b''
        if k in before:
            b += R.ctl(enc, R.LABEL_START, bytes([before[k]]))
        b += enc.packet(PR.SAMPLES, q[k * FPP:(k + 1) * FPP].tobytes())
        if k in after:
            b += R.ctl(enc, R.LABEL_END)
        if k == fit_after:
            b += R.ctl(enc, R.FIT)
        sched_idx = len(sched)
        # Wait 2.0 s after FIT so board completes AIRM + OAS Cholesky before run stream resumes
        emit(b, 2.0 if k == fit_after else (FPP / SA.FS))
        sample_count += FPP
        if sample_count >= SA.WIN and (sample_count - SA.WIN) % SA.STEP == 0:
            w1 = (sample_count - SA.WIN) // SA.STEP + 1
            win_pk_map[w1] = sched_idx

    with open(os.path.join(a.out, 'stream.bin'), 'wb') as f:
        f.write(stream)
    with open(os.path.join(a.out, 'schedule.csv'), 'w', encoding='utf-8') as f:
        f.write('end,time_s\n')
        for e, ts in sched:
            f.write(f'{e},{ts:.6f}\n')
    meta = dict(day=a.day, fit_after_pk=fit_after, end_pk=end_pk,
                cal_windows=len(rows), run_windows=a.run_windows,
                duration_s=round(t_s, 2), win_pk_map=win_pk_map)
    with open(os.path.join(a.out, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f)
    print(f"MADE {a.out}: {len(stream)} bytes, {len(sched)} packets, cal={len(rows)} win, "
          f"run={a.run_windows} win, duration={t_s:.1f} s ({t_s/60:.2f} min)")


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

    # 1. Parse board rx.bin
    rx_raw = open(os.path.join(a.out, 'rx.bin'), 'rb').read()
    b_preds, b_cmds, b_stats, b_crc = parse_stream(rx_raw)

    # 2. Replay exact same stream.bin through PC s7_4ch_r20 C library
    lib = R20.build_lib()
    pc_rx = bytearray()
    tx_cb = R.TX(lambda p, n: pc_rx.extend(ctypes.string_at(p, n)))
    lib.rtl_init(ctypes.byref(R.Config(tx_cb, R.NOW(0), 9, 0, 0, 3)))

    stream = open(os.path.join(a.out, 'stream.bin'), 'rb').read()
    sched = []
    with open(os.path.join(a.out, 'schedule.csv'), encoding='utf-8') as f:
        next(f)
        for line in f:
            e, ts = line.strip().split(',')
            sched.append(int(e))

    prev = 0
    for end in sched:
        chunk = stream[prev:end]
        lib.rtl_rx(chunk, len(chunk))
        lib.rtl_idle()
        prev = end

    p_preds, p_cmds, p_stats, p_crc = parse_stream(bytes(pc_rx))

    # 3. Latency from tx_log.csv and rx_log.csv
    tx_ms = {}
    with open(os.path.join(a.out, 'tx_log.csv'), encoding='utf-8') as f:
        for line in f:
            if not line[0].isdigit():
                continue
            k, ms = line.strip().split(',')
            tx_ms[int(k)] = float(ms)
    rx_bytes, rx_ms = [], []
    with open(os.path.join(a.out, 'rx_log.csv'), encoding='utf-8') as f:
        for line in f:
            if not line[0].isdigit():
                continue
            nb, ms = line.strip().split(',')
            rx_bytes.append(int(nb))
            rx_ms.append(float(ms))
    rx_bytes = np.array(rx_bytes)
    rx_ms = np.array(rx_ms)

    lats = []
    for w_, cls, acc, margin, gated, end_b in b_preds:
        if w_ in win_pk_map and win_pk_map[w_] in tx_ms:
            idx = int(np.searchsorted(rx_bytes, end_b, side='left'))
            if idx < len(rx_ms):
                lats.append(rx_ms[idx] - tx_ms[win_pk_map[w_]])

    # 4. Compare board vs PC
    pm = {x[0]: x for x in p_preds}
    common = [(b, pm[b[0]]) for b in b_preds if b[0] in pm]
    cls_ok = sum(1 for b, p in common if b[1] == p[1])
    gate_ok = sum(1 for b, p in common if b[4] == p[4])
    acc_ok = sum(1 for b, p in common if b[2] == p[2])

    ev_names = {1: 'FIT', 3: 'LOST', 4: 'LABEL_FULL', 17: 'FIT_US', 20: 'GATE_THR_nV',
                9: 'DIAG_RX_HW', 10: 'DIAG_STACK', 11: 'DIAG_RX_OVF', 12: 'DIAG_RX_ERR'}
    fit_us = [v for e, v in b_stats if e == 17]
    fit_res = [v for e, v in b_stats if e == 1]
    b_thr = [v for e, v in b_stats if e == 20]
    p_thr = [v for e, v in p_stats if e == 20]
    lost = [v for e, v in b_stats if e == 3]

    lines = [
        f"=== STM32H753 On-Board 2 kHz Replay: s7_4ch_r20 (50-D) on {meta['day']} ===",
        f"  Board rx bytes: {len(rx_raw)}, CRC errors: {b_crc}, lost packets: {lost}",
        f"  Board fit result: {fit_res}, fit duration (AIRM + re-proj + OAS Cholesky on {meta['cal_windows']} win): "
        + (f"{fit_us[0]} us ({fit_us[0]/1000:.2f} ms)" if fit_us else "N/A"),
        f"  Gate threshold: board={b_thr} nV vs PC={p_thr} nV",
        f"  PRED windows: board={len(b_preds)}, PC={len(p_preds)}, matched={len(common)}",
        f"  Window agreement: class={100*cls_ok/max(len(common),1):.3f}% ({cls_ok}/{len(common)}), "
        f"gate={100*gate_ok/max(len(common),1):.3f}% ({gate_ok}/{len(common)}), "
        f"accepted={100*acc_ok/max(len(common),1):.3f}%",
        f"  Commands: board={len(b_cmds)}, PC={len(p_cmds)}, identical={b_cmds == p_cmds}",
    ]
    if lats:
        la = np.array(lats)
        lines.append(f"  E2E latency (n={len(la)}): median={np.median(la):.2f} ms, "
                     f"P95={np.percentile(la, 95):.2f} ms, P99={np.percentile(la, 99):.2f} ms, max={np.max(la):.2f} ms")
    other_ev = [(ev_names.get(e, str(e)), v) for e, v in b_stats if e not in (1, 17, 20)]
    if other_ev:
        lines.append(f"  Other board status events: {other_ev}")
    txt = '\n'.join(lines)
    print(txt)
    os.makedirs('/work/results/riemann_110', exist_ok=True)
    with open('/work/results/riemann_110/board_replay_s7_4ch_r20.txt', 'w', encoding='utf-8') as f:
        f.write(txt + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['make', 'decode'])
    ap.add_argument('--dir', default='/data')
    ap.add_argument('--day', default='T00_d1_S')
    ap.add_argument('--out', default='/work/build/board_replay_s7_r20')
    ap.add_argument('--run-windows', type=int, default=1500)
    a = ap.parse_args()
    if a.cmd == 'make':
        cmd_make(a)
    else:
        cmd_decode(a)


if __name__ == '__main__':
    main()
