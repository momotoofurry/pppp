"""Stage S4 mock board+user driver for assist_ros.py board --profile t1_r21 + kinova_trials.py --profile t1_r21.

Connects to assist_ros.py TCP listener (127.0.0.1:50560) just like udp_tcp_relay.py, streams realistic
100 ms PK_PRED heartbeats + PK_COMMAND events (including S7 grip_close / grip_open), receives
'range,<w0>,<w1>,<cls>' back from ConfStateMachine, asserts zero Rest (8) ranges, and echoes back
realistic RTL_EV_TASK_US (5120 us) + RTL_EV_RANGE (added windows) status lines so assist_ros.py logs
complete PREREG_R21 Section 2.4 diagnostics in its manifest JSON.
"""
import csv
import os
import socket
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', 'assist'))
import scenes as SC  # noqa: E402

LOG, EVF, LIST, SCENE, OUT = sys.argv[1:6]
LIMIT = float(sys.argv[6]) if len(sys.argv) > 6 else 180.0
GEST = {
    'up': 'WristExt', 'down': 'WristFlex', 'left': 'RadialDev', 'right': 'UlnarDev',
    'grip_open': 'HandOpen', 'grip_close': 'Fist', 'rest': 'Rest',
}
OBJ, SHELVES = SC.load(SCENE)
AIM = SC.OBJ_H / 2 + 0.04
with open(LIST, encoding='utf-8') as f:
    PLAN = {r['trial']: (int(r['obj']), int(r['shelf'])) for r in csv.DictReader(f)}

c = None
for _ in range(100):
    try:
        c = socket.create_connection(('127.0.0.1', 50560), timeout=2.0)
        break
    except OSError:
        time.sleep(0.5)
if c is None:
    sys.exit('no assist_ros on 127.0.0.1:50560')
c.setblocking(False)

out = open(OUT, 'w', encoding='utf-8')
w = 1000
cur_cmd = 'rest'
run_len = 0
ranges_rx = []
rx_buf = b''


def say(msg):
    print(msg, flush=True)
    out.write(msg + '\n')
    out.flush()


def send_line(s):
    try:
        c.sendall((s + '\n').encode('ascii'))
    except OSError:
        pass


def poll_rx():
    global rx_buf
    try:
        chunk = c.recv(65536)
        if chunk:
            rx_buf += chunk
    except (BlockingIOError, OSError):
        pass
    while b'\n' in rx_buf:
        line, rx_buf = rx_buf.split(b'\n', 1)
        s = line.decode('ascii', 'replace').strip()
        if s.startswith('range,'):
            f = s.split(',')
            if len(f) == 4:
                w0, w1, cls = int(f[1]), int(f[2]), int(f[3])
                assert cls != 8, f'FORBIDDEN Rest (8) range received: {s}'
                added = max(1, w1 - w0 + 1)
                ranges_rx.append((w0, w1, cls, added))
                say(f'  [driver rx range] {s} -> ack task_us=5120 added={added}')
                # Echo TrignoBridge-exact status format back to assist_ros boardreader
                send_line('1,1,status,,,,,,,,task update took (us),5120')
                send_line(f'1,1,status,,,,,,,,range label (windows added; < 0 refused),{added}')


def step_send(cmd):
    """Simulate S7 k=5 active latch / k=2 rest stop with every 100 ms PK_PRED heartbeat."""
    global w, cur_cmd, run_len
    w += 1
    g = GEST[cmd]
    gt = 1 if cmd == 'rest' else 0
    # 1) Always send PK_PRED (matches TrignoBridge --fwd-pred 1 'report 3')
    send_line(f'1,1,pred,{w},0,{g},,1,5.000,{gt},,')
    # 2) Track latch transitions
    if cmd == cur_cmd:
        run_len += 1
    else:
        cur_cmd = cmd
        run_len = 1
    if cmd == 'rest' and run_len == 2:
        send_line(f'1,1,command,{w},0,Rest,none,,1.000,,,')
    elif cmd != 'rest' and run_len == 5:
        send_line(f'1,1,command,{w},0,{g},{cmd},,5.000,,,')
    poll_rx()


class Row:
    pass


def last_log():
    try:
        lines = open(LOG, encoding='utf-8').read().splitlines()
    except OSError:
        return None
    if len(lines) < 2 or lines[-1].count(',') != lines[0].count(','):
        return None
    r = Row()
    for k, v in zip(lines[0].split(','), lines[-1].split(',')):
        setattr(r, k, float(v) if k in ('x', 'y', 'z') else v)
    return r


ev_pos = 0


def new_trial():
    global ev_pos
    tid = None
    try:
        with open(EVF, encoding='utf-8') as f:
            f.seek(ev_pos)
            for line in f:
                if not line.endswith('\n'):
                    break
                ev_pos += len(line.encode('utf-8'))
                p = line.split(',')
                if len(p) > 3 and p[2] == 'reset_done':
                    tid = p[3]
    except OSError:
        pass
    return tid


def axis(dy, dz, tol=0.015):
    if abs(dy) < tol and abs(dz) < tol:
        return 'rest'
    if abs(dy) >= abs(dz):
        return 'left' if dy > 0 else 'right'
    return 'up' if dz > 0 else 'down'


phase, rest_until, t0, tgt = 'wait', 0.0, time.monotonic(), None
done_trials = 0
while time.monotonic() - t0 < LIMIT:
    tick = time.monotonic()
    tid = new_trial()
    if tid is not None and tid in PLAN:
        tgt = PLAN[tid]
        phase, rest_until = 'to_obj', tick + 0.5
        say(f'{tick - t0:6.1f} s  trial {tid}: object {tgt[0]} -> shelf {tgt[1]}')
    r = last_log()
    if r is None or tgt is None:
        step_send('rest')
        time.sleep(0.1)
        continue
    o, s = OBJ[tgt[0]], SHELVES[tgt[1]]
    st, x, y, z = r.state, r.x, r.y, r.z
    if phase == 'wait' or tick < rest_until:
        cmd = 'rest'
    elif phase == 'to_obj':
        if st == 'mode2-pick':
            if r.goal == str(tgt[0]):
                phase, cmd = 'grasp', 'up'
            else:
                cmd = 'down'
        else:
            cmd = axis(o[1] - y, o[2] - z)
            if cmd == 'rest':
                rest_until = tick + 1.6
    elif phase == 'grasp':
        if st == 'mode2-out':
            phase, cmd = 'out', 'down'
            say(f'{tick - t0:6.1f} s  grasped')
        elif ((x - o[0]) ** 2 + (y - o[1]) ** 2 + (z - o[2]) ** 2) ** 0.5 < 0.015:
            cmd = 'grip_close'
        else:
            cmd = 'up'
    elif phase == 'out':
        if st == 'mode1':
            phase, cmd, rest_until = 'carry', 'rest', tick + 1.6
        else:
            cmd = 'down'
    elif phase == 'carry':
        if st == 'mode2-place':
            if r.shelf == str(tgt[1]):
                phase, cmd = 'in', 'up'
            else:
                cmd = 'down'
        else:
            cmd = axis(s[1] - y, s[2] + AIM - z)
            if cmd == 'rest':
                rest_until = tick + 1.6
    elif phase == 'in':
        if st == 'mode2-out':
            phase, cmd = 'out2', 'down'
            done_trials += 1
            say(f'{tick - t0:6.1f} s  put down (done_trials={done_trials})')
        else:
            cmd = 'up' if x < s[0] else 'grip_open'
    elif phase == 'out2':
        if st == 'mode1':
            phase, cmd, rest_until = 'wait', 'rest', tick + 1.6
        else:
            cmd = 'down'
    step_send(cmd)
    if done_trials >= len(PLAN) and phase == 'wait' and tick > rest_until + 0.5:
        break
    time.sleep(max(0.0, 0.1 - (time.monotonic() - tick)))

say(f'R21_MOCK_DRIVER DONE trials={done_trials} ranges_rx={len(ranges_rx)} classes={sorted(set(x[2] for x in ranges_rx))}')
c.close()
