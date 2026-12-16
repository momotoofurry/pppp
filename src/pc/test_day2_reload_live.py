"""day2_reload.py live path without hardware: a fake MCU on a fake serial port (SOP_Kinova_R21.md 2.5 / 3.2).
Checks --no-sim, the Day-1 --out-json, and that --expect-json passes on an identical MCU and fails on a changed one.
python3 src/pc/test_day2_reload_live.py"""
import json
import os
import struct
import sys
import tempfile
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import day2_reload as DR  # noqa: E402
import protocol as PR  # noqa: E402

ok = True


def check(name, cond):
    global ok
    print(('ok   ' if cond else 'FAIL ') + name)
    ok &= bool(cond)


def fake_serial_module(lock_w, gate_thr, cls_offset):
    """pyserial stand-in: answers RTL_CBLE_LOCK_W / RTL_FIT with status events and every sample packet with a PRED"""

    class Serial:
        def __init__(self, *a, **k):
            self.dec, self.out, self.seq = PR.Decoder(), bytearray(), 0

        def _status(self, ev, val):
            self.out += PR.build(PR.STATUS, 0, struct.pack('<B3xi', ev, val))

        def write(self, b):
            for pt, _sq, pl in self.dec.feed(bytes(b)):
                if pt == PR.CONTROL and pl[0] == PR.RTL_CBLE_LOCK_W:
                    self._status(PR.RTL_EV_LOCK_W, lock_w)
                elif pt == PR.CONTROL and pl[0] == PR.RTL_FIT:
                    self._status(PR.RTL_EV_GATE_THR, gate_thr)
                    self._status(PR.RTL_EV_FIT, 0)
                elif pt == PR.SAMPLES:
                    self.seq += 1
                    self.out += PR.build(PR.PRED, 0, struct.pack('<IIBBHB', self.seq, 0,
                                                                  (self.seq + cls_offset) % 9, 90, 150, 0))

        def read(self, n):
            b, self.out = bytes(self.out[:n]), self.out[n:]
            return b

        def reset_input_buffer(self):
            self.out = bytearray()

        def close(self):
            pass

    return types.SimpleNamespace(Serial=Serial)


def fake_day1(day_dir, day_name, clip_s=10.0):
    q8 = (np.arange(4000 * 8) % 200 - 100).astype(np.int16).reshape(-1, 8)
    return {'q8': q8, 'p1': [(0, 0, 800)], 'p2': [(0, 800, 1600)], 'clip': (1600, 2400), 'day_name': day_name}


def run(argv, serial_mod):
    sys.modules['serial'] = serial_mod
    sys.argv = ['day2_reload.py'] + argv
    try:
        DR.main()
        return 0
    except SystemExit as e:
        return 1 if e.code not in (None, 0) else 0


DR.load_day1_enrollment_and_clip = fake_day1
DR.run_ctypes_option_b = lambda *a, **k: (_ for _ in ()).throw(AssertionError('ctypes must be skipped'))
DR.time.sleep = lambda s: None
d = tempfile.mkdtemp()
j1, j2, j3 = (os.path.join(d, n) for n in ('d1.json', 'd2.json', 'd2_bad.json'))
base = ['--day-dir', d, '--day-name', 'T01_d1_S', '--port', 'FAKE', '--no-sim', '--pace-kbps', '1e9']

rc = run(base + ['--out-json', j1], fake_serial_module(7, 123, 0))
r1 = json.load(open(j1, encoding='utf-8'))
check('Day 1: --no-sim skips ctypes, live reload writes lock_w / gate / fingerprint',
      rc == 0 and r1['live_lock_w'] == 7 and r1['live_gate_thr_nV'] == 123 and r1['live_fingerprint_windows'] > 0)
rc = run(base + ['--out-json', j2, '--expect-json', j1], fake_serial_module(7, 123, 0))
check('Day 2: identical MCU -> matches_day1 true, exit 0', rc == 0 and json.load(open(j2))['matches_day1'] is True)
rc = run(base + ['--out-json', j3, '--expect-json', j1], fake_serial_module(7, 123, 1))
check('Day 2: changed predictions -> exit non-zero, matches_day1 false',
      rc != 0 and json.load(open(j3))['matches_day1'] is False)
print('ALL OK' if ok else 'SOME FAILED')
sys.exit(0 if ok else 1)
