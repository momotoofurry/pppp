"""S0 Go/No-Go unit test for src/pc/protocol.py against real C firmware (s7_4ch_r21_k9).

Verifies:
  1) Exact header sync with src/c/protocol.h and src/c/rt_lda.h (verify_header_sync).
  2) Round-trip encode/decode for RTL_FORGET, RTL_SET_CLASSES, RTL_SET_GATE, RTL_SET_REJECT,
     RTL_CBLE_LOCK_W, RTL_FIT, RTL_LABEL_RANGE, RTL_TASK_LABEL.
  3) Live ctypes C-library round-trip into rt_lda.c (s7_4ch_r21_k9):
     - RTL_FORGET -> RTL_EV_FORGOT (16)
     - 2-phase enrollment -> RTL_CBLE_LOCK_W -> RTL_EV_LOCK_W (22) -> RTL_FIT -> RTL_EV_FIT (1) == 0
     - Valid RTL_LABEL_RANGE -> RTL_EV_RANGE (21) > 0
     - Expired/stale RTL_LABEL_RANGE (outside RTL_HIST=256) -> RTL_EV_RANGE (21) == -1
     - Inactive class RTL_LABEL_RANGE (class 4 Point) -> RTL_EV_RANGE (21) == -4
"""
import ctypes
import os
import struct
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, '..', '..'))
SRC_C = os.path.join(REPO, 'src', 'c')
sys.path.insert(0, HERE)
import protocol as PR  # noqa: E402

SO_PATH = '/tmp/librtl_s7_4ch_r21_k9_proto_test.so'
CFILES = ['cb_le.c', 'decision.c', 'features.c', 'ldacal.c', 'protocol.c', 'riemann4.c', 'rt_lda.c']

TX = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
NOW = ctypes.CFUNCTYPE(ctypes.c_uint32)


class Config(ctypes.Structure):
    _fields_ = [
        ('tx', TX), ('now_us', NOW),
        ('warmup', ctypes.c_uint16), ('margin_x100', ctypes.c_uint16),
        ('dist2', ctypes.c_uint16), ('k', ctypes.c_uint8),
    ]


def build_so():
    src = [os.path.join(SRC_C, f) for f in CFILES]
    deps = src + [s[:-1] + 'h' for s in src]
    if not os.path.exists(SO_PATH) or os.path.getmtime(SO_PATH) < max(os.path.getmtime(s) for s in deps):
        cmd = [
            'gcc', '-O2', '-std=c99', '-Wall', '-Wextra', '-fPIC', '-shared', '-o', SO_PATH,
            '-DFE_CH=4', '-DFE_LOG_AMP=1', '-DFE_RIEMANN=1', '-DFE_MB3=1',
            '-DRTL_CB_LE=1', '-DLD_DIM=70', '-DRTL_HIST=256', '-DRTL_LABEL_MAX=480',
            '-DLD_CLASSES=9', '-DDC_CLASSES=9', '-DCBLE_MAX_CLASSES=9',
        ] + src + ['-lm']
        subprocess.run(cmd, check=True)
    lib = ctypes.CDLL(SO_PATH)
    lib.rtl_init.argtypes = [ctypes.POINTER(Config)]
    lib.rtl_rx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.rtl_idle.restype = None
    return lib


def test_header_and_packets():
    assert PR.verify_header_sync() is True
    enc = PR.Encoder()
    dec = PR.Decoder()

    pkts = [
        enc.forget(),
        enc.set_classes(PR.S7_MASK),
        enc.set_gate(50, 2),
        enc.set_reject(0, 0, 5, 2),
        enc.control(PR.RTL_SET_REPORT, 3),
        enc.control(PR.RTL_LABEL_START, 7),
        enc.control(PR.RTL_LABEL_END),
        enc.lock_w(),
        enc.fit(),
        enc.label_range(100, 112, 7),
        enc.control(PR.RTL_TASK_LABEL, 2, 0x0F, 999),
    ]
    raw = b''.join(pkts)
    parsed = dec.feed(raw)
    assert dec.crc_errors == 0 and dec.len_errors == 0 and dec.skipped == 0
    assert len(parsed) == len(pkts)
    subs = [pl[0] for _t, _s, pl in parsed]
    assert subs == [
        PR.RTL_FORGET, PR.RTL_SET_CLASSES, PR.RTL_SET_GATE, PR.RTL_SET_REJECT,
        PR.RTL_SET_REPORT, PR.RTL_LABEL_START, PR.RTL_LABEL_END, PR.RTL_CBLE_LOCK_W,
        PR.RTL_FIT, PR.RTL_LABEL_RANGE, PR.RTL_TASK_LABEL,
    ]
    # Verify LABEL_RANGE payload exact unpacking
    rng_pl = parsed[9][2]
    assert struct.unpack('<BIIB', rng_pl) == (PR.RTL_LABEL_RANGE, 100, 112, 7)

    # Verify parse_mcu for 9-class PRED / COMMAND / STATUS
    p_cmd = struct.pack('<IIBBH', 42, 12345, 8, 7, 350)
    d_cmd = PR.parse_mcu(PR.COMMAND, p_cmd, classes=9)
    assert d_cmd['command'] == 'grip_close' and d_cmd['gesture'] == 'Fist' and abs(d_cmd['margin'] - 3.5) < 1e-6
    p_st = struct.pack('<B3xi', PR.RTL_EV_LOCK_W, 88)
    d_st = PR.parse_mcu(PR.STATUS, p_st, classes=9)
    assert d_st['event'] == 22 and d_st['event_name'] == 'lock_w' and d_st['value'] == 88
    print('[PASS] test_header_and_packets')


def test_c_firmware_roundtrip():
    lib = build_so()
    enc = PR.Encoder()
    dec = PR.Decoder()
    events = []
    preds = []

    def tx_cb(ptr, n):
        for pt, _seq, pl in dec.feed(ctypes.string_at(ptr, n)):
            m = PR.parse_mcu(pt, pl, classes=9)
            if m['kind'] == 'status':
                events.append((m['event'], m['value']))
            elif m['kind'] == 'pred':
                preds.append(m)

    tx_fn = TX(tx_cb)
    now_fn = NOW(lambda: 1000)
    cfg = Config(tx_fn, now_fn, 9, 0, 0, 3)
    lib.rtl_init(ctypes.byref(cfg))

    def send(pkt, idle=False):
        lib.rtl_rx(ctypes.c_char_p(pkt), len(pkt))
        if idle:
            lib.rtl_idle()

    rng = np.random.default_rng(7)

    def make_class_frames(cls, n_win):
        # Distinct 4-ch amplitudes/frequencies per class (200 samples/step + warmup)
        n_samp = (n_win + 10) * 200
        t = np.arange(n_samp, dtype=np.float64) / 2000.0
        amp = 2e-5 if cls == PR.REST9 else (2e-4 + 4e-5 * cls)
        f0 = 35.0 + 18.0 * cls
        x = np.zeros((n_samp, 8), dtype=np.float64)
        for ch in range(4):
            phase = 0.4 * ch + 0.3 * cls
            x[:, ch] = amp * (0.6 + 0.25 * ((ch + cls) % 4)) * np.sin(2 * np.pi * (f0 + 11 * ch) * t + phase)
            x[:, ch] += (amp * 0.2) * rng.standard_normal(n_samp)
        return np.clip(np.round(x / PR.LSB_VOLT), -32768, 32767).astype(np.int16)

    def stream(frames):
        for i in range(0, len(frames) - PR.FRAMES_PER_PACKET + 1, PR.FRAMES_PER_PACKET):
            send(enc.samples(frames[i:i + PR.FRAMES_PER_PACKET].tolist()), idle=True)

    # 1) RTL_FORGET + S7 config
    send(enc.forget(), idle=True)
    assert (PR.RTL_EV_FORGOT, 0) in events
    send(enc.set_classes(PR.S7_MASK), idle=True)
    send(enc.set_gate(50, 2), idle=True)
    send(enc.set_reject(0, 0, 5, 2), idle=True)
    send(enc.control(PR.RTL_SET_REPORT, 3), idle=True)

    # 2) Phase 1 -> RTL_CBLE_LOCK_W
    for c in PR.S7_CLASSES:
        send(enc.control(PR.RTL_STREAM_RESET), idle=True)
        send(enc.control(PR.RTL_LABEL_START, c), idle=True)
        stream(make_class_frames(c, 5))
        send(enc.control(PR.RTL_LABEL_END), idle=True)
    send(enc.lock_w(), idle=True)
    lock_evs = [v for e, v in events if e == PR.RTL_EV_LOCK_W]
    assert len(lock_evs) == 1 and lock_evs[0] > 0, f'Expected RTL_EV_LOCK_W > 0, got {lock_evs}'

    # 3) Phase 2 -> RTL_FIT
    for c in PR.S7_CLASSES:
        send(enc.control(PR.RTL_STREAM_RESET), idle=True)
        send(enc.control(PR.RTL_LABEL_START, c), idle=True)
        stream(make_class_frames(c, 12))
        send(enc.control(PR.RTL_LABEL_END), idle=True)
    send(enc.fit(), idle=True)
    fit_evs = [v for e, v in events if e == PR.RTL_EV_FIT]
    assert fit_evs == [0], f'Expected RTL_EV_FIT == 0, got {fit_evs}'

    # 4) Run mode: stream active class 7 (Fist), confirm valid RTL_LABEL_RANGE
    preds.clear()
    send(enc.control(PR.RTL_STREAM_RESET), idle=True)
    stream(make_class_frames(7, 15))
    assert len(preds) >= 10
    w_first, w_last = preds[2]['window'], preds[9]['window']
    events.clear()
    send(enc.label_range(w_first, w_last, 7), idle=True)
    rng_evs = [v for e, v in events if e == PR.RTL_EV_RANGE]
    assert len(rng_evs) == 1 and rng_evs[0] > 0, f'Expected valid RTL_EV_RANGE > 0, got {rng_evs}'

    # 5) Inactive class (4 = Point) -> RTL_EV_RANGE == -4
    events.clear()
    send(enc.label_range(w_first, w_last, 4), idle=True)
    rng_evs = [v for e, v in events if e == PR.RTL_EV_RANGE]
    assert rng_evs == [-4], f'Expected -4 for inactive class, got {rng_evs}'

    # 6) Advance > RTL_HIST (270 windows) so w_first..w_last are overwritten -> RTL_EV_RANGE == -1
    stream(make_class_frames(0, 270))
    events.clear()
    send(enc.label_range(w_first, w_last, 7), idle=True)
    rng_evs = [v for e, v in events if e == PR.RTL_EV_RANGE]
    assert rng_evs == [-1], f'Expected -1 for expired range, got {rng_evs}'

    # 7) Gate-2/3 Firmware Guard (#if RTL_CB_LE): RTL_LABEL_START from RUN without RTL_FORGET MUST be rejected
    #    with (RTL_EV_FIT, -4) and preserve RUN mode predictions without corrupting ldacal / cb_le.
    lib.rtl_mode.restype = ctypes.c_int
    assert lib.rtl_mode() == 2, f'Expected RTL_MODE_RUN (2), got {lib.rtl_mode()}'
    probe_frames = make_class_frames(7, 12)
    preds.clear()
    send(enc.control(PR.RTL_STREAM_RESET), idle=True)
    stream(probe_frames)
    preds_before = [(p['class_id'], p['accepted'], p['margin'], p['gated']) for p in preds]
    assert len(preds_before) >= 8, f'Expected RUN predictions before guard check, got {len(preds_before)}'

    events.clear()
    send(enc.control(PR.RTL_LABEL_START, 0), idle=True)
    assert (PR.RTL_EV_FIT, -4) in events, f'Expected (RTL_EV_FIT, -4) on RUN->LABEL without FORGET, got {events}'
    assert lib.rtl_mode() == 2, f'Expected mode to remain RTL_MODE_RUN (2), got {lib.rtl_mode()}'

    preds.clear()
    send(enc.control(PR.RTL_STREAM_RESET), idle=True)
    stream(probe_frames)
    preds_after = [(p['class_id'], p['accepted'], p['margin'], p['gated']) for p in preds]
    assert preds_after == preds_before, 'RUN predictions changed after rejected RTL_LABEL_START!'

    # 8) After explicit RTL_FORGET, RTL_LABEL_START transitions cleanly into LABEL mode and 2-phase re-enrollment passes
    events.clear()
    send(enc.forget(), idle=True)
    assert (PR.RTL_EV_FORGOT, 0) in events
    assert lib.rtl_mode() == 0, f'Expected RTL_MODE_IDLE (0) after FORGET, got {lib.rtl_mode()}'
    send(enc.control(PR.RTL_LABEL_START, 0), idle=True)
    assert lib.rtl_mode() == 1, f'Expected RTL_MODE_LABEL (1) after FORGET+LABEL_START, got {lib.rtl_mode()}'
    assert (PR.RTL_EV_FIT, -4) not in events

    print(f'[PASS] test_c_firmware_roundtrip (LOCK_W={lock_evs[0]}, valid_added>0, inactive=-4, expired=-1, run_guard=-4)')


if __name__ == '__main__':
    test_header_and_packets()
    test_c_firmware_roundtrip()
    print('S0 ALL OK')
