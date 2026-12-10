"""PC side of the serial protocol of src/c/protocol.h, src/c/rt.h, and src/c/rt_lda.h (standard library only).

Packet: 0xA5 0x5A | type u8 | seq u16 | len u16 | payload | crc u16, little-endian,
crc = CRC-16/CCITT-FALSE over type .. payload (binascii.crc_hqx(data, 0xFFFF)).
Samples: frames of 8 int16, 1 LSB = 0.25 uV (LSB_VOLT); 20 frames per packet by default.

Protocol constants are parsed directly from src/c/protocol.h and src/c/rt_lda.h when present in the
repository (with identical fallback defaults when packaged standalone). Call verify_header_sync()
in tests to guarantee zero drift from firmware headers.
"""
import binascii
import os
import re
import struct

_HERE = os.path.dirname(os.path.abspath(__file__))
_C_DIR = os.path.normpath(os.path.join(_HERE, '..', 'c'))


def _parse_c_enums_and_defines(path):
    """Parse integer enum entries and #define constants from a C header."""
    out = {}
    if not os.path.isfile(path):
        return out
    text = open(path, encoding='utf-8').read()
    # Strip /* ... */ and // ... comments
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    text = re.sub(r'//.*', '', text)
    for m in re.finditer(r'^\s*#define\s+([A-Z][A-Z0-9_]*)\s+(0x[0-9A-Fa-f]+|\d+)[uUlL]?\b', text, flags=re.M):
        out[m.group(1)] = int(m.group(2), 0)
    for m in re.finditer(r'\benum\s*\{([^}]*)\}', text, flags=re.S):
        cur = -1
        for item in m.group(1).split(','):
            item = item.strip()
            if not item:
                continue
            if '=' in item:
                k, v = [p.strip() for p in item.split('=', 1)]
                v_clean = re.sub(r'[uUlL]+$', '', v)
                try:
                    cur = int(v_clean, 0)
                except ValueError:
                    continue
                out[k] = cur
            else:
                if re.match(r'^[A-Z][A-Z0-9_]*$', item):
                    cur += 1
                    out[item] = cur
    return out


def _load_header_constants():
    consts = {}
    consts.update(_parse_c_enums_and_defines(os.path.join(_C_DIR, 'protocol.h')))
    consts.update(_parse_c_enums_and_defines(os.path.join(_C_DIR, 'rt_lda.h')))
    return consts


_H = _load_header_constants()

SYNC = bytes([_H.get('PK_SYNC0', 0xA5), _H.get('PK_SYNC1', 0x5A)])
OVERHEAD = _H.get('PK_OVERHEAD', 9)
MAX_PAYLOAD = _H.get('PK_MAX_PAYLOAD', 512)
CH = _H.get('PK_CH', 8)
LSB_VOLT = 2.5e-7
FRAMES_PER_PACKET = 20

SAMPLES = _H.get('PK_SAMPLES', 0x01)
CONTROL = _H.get('PK_CONTROL', 0x02)
COMMAND = _H.get('PK_COMMAND', 0x81)
STATUS = _H.get('PK_STATUS', 0x82)
PRED = _H.get('PK_PRED', 0x83)

# Legacy rt.h control sub-commands (preserved for backwards compatibility)
STREAM_RESET, CAL_START, CAL_END, CALIBRATE, SET_DECISION, SET_REPORT = 1, 2, 3, 4, 5, 6
ALIGN_START, ALIGN_END, LOAD, SET_ADAPT = 7, 8, 9, 10

# rt_lda.h / R21 control sub-commands (parsed directly from src/c/rt_lda.h)
RTL_STREAM_RESET = _H.get('RTL_STREAM_RESET', 1)
RTL_LABEL_START = _H.get('RTL_LABEL_START', 2)
RTL_LABEL_END = _H.get('RTL_LABEL_END', 3)
RTL_FIT = _H.get('RTL_FIT', 4)
RTL_SET_REJECT = _H.get('RTL_SET_REJECT', 5)
RTL_SET_REPORT = _H.get('RTL_SET_REPORT', 6)
RTL_FORGET = _H.get('RTL_FORGET', 11)
RTL_TASK_LABEL = _H.get('RTL_TASK_LABEL', 12)
RTL_SET_GATE = _H.get('RTL_SET_GATE', 13)
RTL_SET_CLASSES = _H.get('RTL_SET_CLASSES', 14)
RTL_LABEL_RANGE = _H.get('RTL_LABEL_RANGE', 15)
RTL_CBLE_LOCK_W = _H.get('RTL_CBLE_LOCK_W', 16)

# Legacy rt.h status events
EV_CALIBRATED, EV_SELFCAL, EV_LOST, EV_CAL_FULL, EV_ALIGNED, EV_ALIGN_SHORT, EV_SC_BEGIN, EV_SC_END = 1, 2, 3, 4, 5, 6, 7, 8
EV_DIAG_RX_HW, EV_DIAG_STACK, EV_DIAG_RX_OVF, EV_DIAG_RX_ERR = 9, 10, 11, 12
EV_SC_SKIP, EV_LOADED = 13, 14
EV_ALIGN_UNSURE = 15

# rt_lda.h / R21 status events (parsed directly from src/c/rt_lda.h)
RTL_EV_FIT = _H.get('RTL_EV_FIT', 1)
RTL_EV_LOST = _H.get('RTL_EV_LOST', 3)
RTL_EV_LABEL_FULL = _H.get('RTL_EV_LABEL_FULL', 4)
RTL_EV_DIAG_RX_HW = _H.get('RTL_EV_DIAG_RX_HW', 9)
RTL_EV_DIAG_STACK = _H.get('RTL_EV_DIAG_STACK', 10)
RTL_EV_DIAG_RX_OVF = _H.get('RTL_EV_DIAG_RX_OVF', 11)
RTL_EV_DIAG_RX_ERR = _H.get('RTL_EV_DIAG_RX_ERR', 12)
RTL_EV_FORGOT = _H.get('RTL_EV_FORGOT', 16)
RTL_EV_FIT_US = _H.get('RTL_EV_FIT_US', 17)
RTL_EV_TASK = _H.get('RTL_EV_TASK', 18)
RTL_EV_TASK_US = _H.get('RTL_EV_TASK_US', 19)
RTL_EV_GATE_THR = _H.get('RTL_EV_GATE_THR', 20)
RTL_EV_RANGE = _H.get('RTL_EV_RANGE', 21)
RTL_EV_LOCK_W = _H.get('RTL_EV_LOCK_W', 22)

RTL_HIST_DEFAULT = _H.get('RTL_HIST', 256)
RTL_RANGE_Q = _H.get('RTL_RANGE_Q', 16)

RTL_EVENT_NAMES = {
    RTL_EV_FIT: 'fit',
    RTL_EV_LOST: 'lost',
    RTL_EV_LABEL_FULL: 'label_full',
    RTL_EV_DIAG_RX_HW: 'diag_rx_hw',
    RTL_EV_DIAG_STACK: 'diag_stack',
    RTL_EV_DIAG_RX_OVF: 'diag_rx_ovf',
    RTL_EV_DIAG_RX_ERR: 'diag_rx_err',
    RTL_EV_FORGOT: 'forgot',
    RTL_EV_FIT_US: 'fit_us',
    RTL_EV_TASK: 'task',
    RTL_EV_TASK_US: 'task_us',
    RTL_EV_GATE_THR: 'gate_thr',
    RTL_EV_RANGE: 'range',
    RTL_EV_LOCK_W: 'lock_w',
}

# 6-class legacy mapping (rt.c / pilot-freeze-5)
COMMANDS = {0: 'none', 1: 'pose_A', 2: 'grip', 3: 'pose_B', 4: 'release', 5: 'home'}
GESTURES = ['Power', 'Lateral', 'Tripod', 'Pointer', 'Open', 'Rest']

# 9-slot S7 mapping (rt_lda.c / decision.c DC_CLASSES == 9)
GESTURES9 = ['WristExt', 'WristFlex', 'RadialDev', 'UlnarDev', 'Point', 'ThumbUp', 'HandOpen', 'Fist', 'Rest']
COMMANDS9 = {0: 'none', 1: 'up', 2: 'down', 3: 'left', 4: 'right', 5: 'forward', 6: 'back',
             7: 'grip_open', 8: 'grip_close'}
S7_CLASSES = (0, 1, 2, 3, 6, 7, 8)
S7_ACTIVE_CLASSES = (0, 1, 2, 3, 6, 7)
S7_MASK = 0x1CF
REST9 = 8
CMD_TO_CLS9 = {'up': 0, 'down': 1, 'left': 2, 'right': 3, 'grip_open': 6, 'grip_close': 7, 'rest': 8, 'none': 8}
CLS9_TO_CMD = {0: 'up', 1: 'down', 2: 'left', 3: 'right', 6: 'grip_open', 7: 'grip_close', 8: 'rest'}


def verify_header_sync():
    """Verify all protocol constants match src/c/protocol.h and src/c/rt_lda.h verbatim."""
    p_hdr = os.path.join(_C_DIR, 'protocol.h')
    r_hdr = os.path.join(_C_DIR, 'rt_lda.h')
    if not (os.path.isfile(p_hdr) and os.path.isfile(r_hdr)):
        raise FileNotFoundError(f'Missing C headers under {_C_DIR}')
    h = {}
    h.update(_parse_c_enums_and_defines(p_hdr))
    h.update(_parse_c_enums_and_defines(r_hdr))
    expected = {
        'PK_OVERHEAD': OVERHEAD,
        'PK_MAX_PAYLOAD': MAX_PAYLOAD,
        'PK_CH': CH,
        'PK_SAMPLES': SAMPLES,
        'PK_CONTROL': CONTROL,
        'PK_COMMAND': COMMAND,
        'PK_STATUS': STATUS,
        'PK_PRED': PRED,
        'RTL_STREAM_RESET': RTL_STREAM_RESET,
        'RTL_LABEL_START': RTL_LABEL_START,
        'RTL_LABEL_END': RTL_LABEL_END,
        'RTL_FIT': RTL_FIT,
        'RTL_SET_REJECT': RTL_SET_REJECT,
        'RTL_SET_REPORT': RTL_SET_REPORT,
        'RTL_FORGET': RTL_FORGET,
        'RTL_TASK_LABEL': RTL_TASK_LABEL,
        'RTL_SET_GATE': RTL_SET_GATE,
        'RTL_SET_CLASSES': RTL_SET_CLASSES,
        'RTL_LABEL_RANGE': RTL_LABEL_RANGE,
        'RTL_CBLE_LOCK_W': RTL_CBLE_LOCK_W,
        'RTL_EV_FIT': RTL_EV_FIT,
        'RTL_EV_LOST': RTL_EV_LOST,
        'RTL_EV_LABEL_FULL': RTL_EV_LABEL_FULL,
        'RTL_EV_DIAG_RX_HW': RTL_EV_DIAG_RX_HW,
        'RTL_EV_DIAG_STACK': RTL_EV_DIAG_STACK,
        'RTL_EV_DIAG_RX_OVF': RTL_EV_DIAG_RX_OVF,
        'RTL_EV_DIAG_RX_ERR': RTL_EV_DIAG_RX_ERR,
        'RTL_EV_FORGOT': RTL_EV_FORGOT,
        'RTL_EV_FIT_US': RTL_EV_FIT_US,
        'RTL_EV_TASK': RTL_EV_TASK,
        'RTL_EV_TASK_US': RTL_EV_TASK_US,
        'RTL_EV_GATE_THR': RTL_EV_GATE_THR,
        'RTL_EV_RANGE': RTL_EV_RANGE,
        'RTL_EV_LOCK_W': RTL_EV_LOCK_W,
        'RTL_HIST': RTL_HIST_DEFAULT,
        'RTL_RANGE_Q': RTL_RANGE_Q,
    }
    for name, val in expected.items():
        if name not in h:
            raise AssertionError(f'Header constant {name} not found in C headers')
        if h[name] != val:
            raise AssertionError(f'Header mismatch for {name}: header={h[name]} vs python={val}')
    assert SYNC == bytes([h['PK_SYNC0'], h['PK_SYNC1']])
    return True


def crc16(data):
    return binascii.crc_hqx(bytes(data), 0xFFFF)


def build(ptype, seq, payload=b''):
    if len(payload) > MAX_PAYLOAD:
        raise ValueError('payload too long')
    body = struct.pack('<BHH', ptype, seq & 0xFFFF, len(payload)) + bytes(payload)
    return SYNC + body + struct.pack('<H', crc16(body))


def volts_to_int16(frames):
    """frames: sequence of CH-sample rows in volts -> list of int16 rows (saturating), number clipped."""
    out, clipped = [], 0
    for row in frames:
        q = []
        for v in row:
            x = int(round(v / LSB_VOLT))
            if x > 32767 or x < -32768:
                clipped += 1
                x = max(-32768, min(32767, x))
            q.append(x)
        out.append(q)
    return out, clipped


def samples_payload(int16_frames):
    return b''.join(struct.pack('<%dh' % CH, *row) for row in int16_frames)


def control_payload(sub, *args):
    if sub == CAL_START:
        return struct.pack('<BB', sub, args[0])
    if sub == SET_DECISION:
        # Legacy rt.c (2 args): tau_permille u16, k u8
        # rt_lda.c RTL_SET_REJECT (3, 4, or 6 args): margin_x100 u16, dist2 u16, k u8 [, k_rest u8 [, k_fast u8, fast_m100 u16]]
        if len(args) == 2:
            return struct.pack('<BHB', sub, args[0], args[1])
        if len(args) == 3:
            return struct.pack('<BHHB', sub, args[0], args[1], args[2])
        if len(args) == 4:
            return struct.pack('<BHHBB', sub, args[0], args[1], args[2], args[3])
        if len(args) == 6:
            return struct.pack('<BHHBBBH', sub, args[0], args[1], args[2], args[3], args[4], args[5])
        raise ValueError(f'SET_DECISION/RTL_SET_REJECT expects 2, 3, 4, or 6 args, got {len(args)}')
    if sub in (SET_REPORT, SET_ADAPT):
        return struct.pack('<BB', sub, args[0])
    if sub == RTL_TASK_LABEL:
        if len(args) == 2:
            return struct.pack('<BBB', sub, args[0], args[1])
        if len(args) == 3:
            return struct.pack('<BBBI', sub, args[0], args[1], args[2])
        raise ValueError(f'RTL_TASK_LABEL expects 2 or 3 args, got {len(args)}')
    if sub == RTL_SET_GATE:
        return struct.pack('<BHB', sub, args[0], args[1])
    if sub == RTL_SET_CLASSES:
        return struct.pack('<BH', sub, args[0])
    if sub == RTL_LABEL_RANGE:
        return struct.pack('<BIIB', sub, args[0], args[1], args[2])
    if sub in (STREAM_RESET, CAL_END, CALIBRATE, ALIGN_START, ALIGN_END, LOAD, RTL_FORGET, RTL_CBLE_LOCK_W):
        return struct.pack('<B', sub)
    return struct.pack('<B', sub)


class Encoder:
    """Packets with their own sequence numbers per type."""

    def __init__(self):
        self.seq = {SAMPLES: 0, CONTROL: 0}

    def packet(self, ptype, payload):
        s = self.seq[ptype]
        self.seq[ptype] = (s + 1) & 0xFFFF
        return build(ptype, s, payload)

    def samples(self, int16_frames):
        return self.packet(SAMPLES, samples_payload(int16_frames))

    def control(self, sub, *args):
        return self.packet(CONTROL, control_payload(sub, *args))

    # Convenience helpers for R21 / rt_lda.h
    def forget(self):
        return self.control(RTL_FORGET)

    def lock_w(self):
        return self.control(RTL_CBLE_LOCK_W)

    def fit(self):
        return self.control(RTL_FIT)

    def set_classes(self, mask):
        return self.control(RTL_SET_CLASSES, mask)

    def set_gate(self, k_x100, mode):
        return self.control(RTL_SET_GATE, k_x100, mode)

    def set_reject(self, margin_x100, dist2, k, k_rest=0, k_fast=0, fast_m100=0):
        if k_fast:
            return self.control(RTL_SET_REJECT, margin_x100, dist2, k, k_rest, k_fast, fast_m100)
        if k_rest:
            return self.control(RTL_SET_REJECT, margin_x100, dist2, k, k_rest)
        return self.control(RTL_SET_REJECT, margin_x100, dist2, k)

    def label_range(self, first, last, cls):
        return self.control(RTL_LABEL_RANGE, first, last, cls)


class Decoder:
    """Incremental parser with the same resync rule as protocol.c: after a bad packet, rescan from the byte
    after its sync word. feed() returns the good packets as (type, seq, payload)."""

    def __init__(self):
        self.buf = bytearray()
        self.ok = self.crc_errors = self.len_errors = self.skipped = 0

    def _resync(self):
        k = self.buf.find(b'\xa5', 1)
        k = len(self.buf) if k < 0 else k
        self.skipped += k
        del self.buf[:k]

    def feed(self, data):
        self.buf += data
        out = []
        while self.buf:
            if self.buf[0] != 0xA5 or (len(self.buf) >= 2 and self.buf[1] != 0x5A):
                self._resync()
                continue
            if len(self.buf) < 7:
                break
            ptype, seq, n = struct.unpack_from('<BHH', self.buf, 2)
            if n > MAX_PAYLOAD:
                self.len_errors += 1
                self._resync()
                continue
            if len(self.buf) < OVERHEAD + n:
                break
            if crc16(self.buf[2:7 + n]) != struct.unpack_from('<H', self.buf, 7 + n)[0]:
                self.crc_errors += 1
                self._resync()
                continue
            self.ok += 1
            out.append((ptype, seq, bytes(self.buf[7:7 + n])))
            del self.buf[:OVERHEAD + n]
        return out


def parse_mcu(ptype, payload, classes=6):
    """MCU -> PC payloads as dicts. classes=6 (rt.c legacy) or classes=9 (rt_lda.c S7/R21)."""
    gestures = GESTURES9 if classes == 9 else GESTURES
    commands = COMMANDS9 if classes == 9 else COMMANDS
    if ptype == COMMAND:
        w, t, cmd, cls, ratio = struct.unpack('<IIBBH', payload[:12])
        return dict(kind='command', window=w, t_us=t, command=commands.get(cmd, cmd), command_code=cmd,
                    gesture=gestures[cls] if cls < len(gestures) else cls, class_id=cls,
                    ratio=ratio / 1000.0, margin=ratio / 100.0)
    if ptype == PRED:
        w, t, cls, acc, ratio, pushed = struct.unpack('<IIBBHB', payload[:13])
        return dict(kind='pred', window=w, t_us=t, gesture=gestures[cls] if cls < len(gestures) else cls,
                    class_id=cls, accepted=acc, ratio=ratio / 1000.0, margin=ratio / 100.0,
                    pushed=pushed, gated=pushed)
    if ptype == STATUS:
        ev, value = struct.unpack('<B3xi', payload[:8])
        return dict(kind='status', event=ev, event_name=RTL_EVENT_NAMES.get(ev, str(ev)), value=value)
    return dict(kind='unknown', type=ptype, length=len(payload))
