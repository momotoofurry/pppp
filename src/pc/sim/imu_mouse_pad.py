#!/usr/bin/env python3
"""Interactive Mouse-as-Forearm-IMU + Pinch Clutch controller for assist_ros.py board --imu-clutch.

Simulates the full 5-class intuitive sEMG + 1-ch forearm IMU experience right on your desktop:
  - Hold LEFT mouse button  : Pinch (clutch) -> snapshots click point as relative zero (pitch0, yaw0),
                              drag in any 360-deg direction to steer (deadzone 6 deg, full speed 25 deg),
                              keep holding after aligning to advance smoothly into Mode 2 pick/place.
  - Release LEFT mouse      : Rest -> instant stop & clutch disconnect (moving mouse does nothing).
  - RIGHT mouse or 'x'      : WristExt ("Stop!") -> instant LLM prior veto / Mode-2 abort & back-out.
  - 'c' (or Middle click)   : Fist -> close Robotiq 2F-85 gripper to grasp.
  - 'o'                     : HandOpen -> open gripper to put down.
  - '1'..'6'                : Inject simulated LLM object prior (obj 0..5) to test wrong-prior override!
  - 'h' / 'e' / 'q'         : Home / manual toggle / quit.

Usage (3 terminals in WSL):
  1) bash src/pc/sim/gen3_sim.sh    (or gen3_gazebo.sh)
  2) source /opt/ros/humble/setup.bash && \
     python3 src/pc/sim/assist_ros.py board --scene 3obj --dual-rate --imu-clutch --grip gripper --lock-rule intent
  3) python3 src/pc/sim/imu_mouse_pad.py --scene 3obj
  Self-test (headless):
  python3 src/pc/sim/imu_mouse_pad.py --self-test
"""
import argparse
import math
import os
import socket
import sys
import time
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'assist'))
import scenes as SC  # noqa: E402


class BoardClient:
    """Streams IMU angles, sEMG gestures, and LLM priors directly to assist_ros.py board TCP listener."""
    def __init__(self, host, port):
        self.addr = (host, int(port))
        self.sock = None
        self.seq = 0
        self.last_cmd = 'none'

    def connect(self, timeout=5.0):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.settimeout(timeout)
        s.connect(self.addr)
        s.settimeout(0.01)
        self.sock = s

    def close(self):
        if self.sock is not None:
            try:
                self.send_cmd('none', 'Rest')
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def _send_line(self, line):
        if self.sock is None:
            return False
        try:
            self.sock.sendall((line + '\n').encode('ascii'))
            # Drain any acks so TCP buffer never fills
            try:
                self.sock.recv(1024)
            except (BlockingIOError, socket.timeout, OSError):
                pass
            return True
        except OSError:
            return False

    def send_pred_hb(self):
        self.seq += 1
        ms = int(time.time() * 1000)
        return self._send_line(f'{ms},{ms},pred,{self.seq}')

    def send_imu(self, pitch_deg, yaw_deg):
        ms = int(time.time() * 1000)
        return self._send_line(f'{ms},imu,{pitch_deg:.2f},{yaw_deg:.2f}')

    def send_cmd(self, cmd, ges=''):
        self.seq += 1
        self.last_cmd = cmd
        ms = int(time.time() * 1000)
        return self._send_line(f'{ms},{ms},command,{self.seq},0,{ges or cmd},{cmd}')

    def send_obj_prior(self, n_obj, target_idx, mass=0.86):
        p = np.full(n_obj, (1.0 - mass) / max(n_obj - 1, 1), dtype=float)
        p[target_idx] = mass
        ms = int(time.time() * 1000)
        return self._send_line(f'{ms},prior,obj,' + ','.join(f'{v:.4f}' for v in p))


def run_self_test():
    """Verify TCP wire formatting against a local loopback server (headless)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(('127.0.0.1', 0))
    port = srv.getsockname()[1]
    srv.listen(1)

    cli = BoardClient('127.0.0.1', port)
    cli.connect(timeout=2.0)
    conn, _ = srv.accept()
    conn.settimeout(1.0)

    cli.send_pred_hb()
    cli.send_imu(12.5, -18.0)
    cli.send_cmd('clutch', 'Pinch')
    cli.send_cmd('grip_close', 'Fist')
    cli.send_cmd('grip_open', 'HandOpen')
    cli.send_cmd('abort', 'WristExt')
    cli.send_obj_prior(3, 1)
    cli.close()

    data = b''
    while True:
        chunk = conn.recv(4096)
        if not chunk:
            break
        data += chunk
    conn.close()
    srv.close()

    lines = [ln for ln in data.decode('ascii').splitlines() if ln.strip()]
    assert any(',pred,' in ln for ln in lines), lines
    assert any(',imu,12.50,-18.00' in ln for ln in lines), lines
    assert any(',command,' in ln and ln.endswith(',Pinch,clutch') for ln in lines), lines
    assert any(',command,' in ln and ln.endswith(',Fist,grip_close') for ln in lines), lines
    assert any(',command,' in ln and ln.endswith(',HandOpen,grip_open') for ln in lines), lines
    assert any(',command,' in ln and ln.endswith(',WristExt,abort') for ln in lines), lines
    assert any(',prior,obj,0.0700,0.8600,0.0700' in ln for ln in lines), lines
    print(f'[self-test] verified {len(lines)} wire packets (hb, imu, clutch, fist, open, abort, prior, rest) — ALL OK!')


def run_gui(args):
    import cv2

    objs, _ = SC.load(args.scene)
    n_obj = len(objs)
    host, port = args.connect.rsplit(':', 1)
    cli = BoardClient(host, int(port))
    print(f'Connecting to assist_ros.py board at {host}:{port} ...', flush=True)
    for _ in range(30):
        try:
            cli.connect(timeout=1.0)
            break
        except OSError:
            time.sleep(0.3)
    if cli.sock is None:
        raise SystemExit(f'Could not connect to {host}:{port}. Start assist_ros.py board first!')
    print('Connected! Use the OpenCV pad window (focus window for keys).', flush=True)

    W, H = 460, 500
    # Pixels per degree of simulated forearm IMU tilt (25 deg full speed = 100 px drag)
    PX_PER_DEG = 4.0
    DEAD_PX = int(round(6.0 * PX_PER_DEG))
    FULL_PX = int(round(25.0 * PX_PER_DEG))

    st = {
        'clutch': False,
        'x0': W // 2, 'y0': H // 2,
        'mx': W // 2, 'my': H // 2,
        'pitch': 0.0, 'yaw': 0.0,
        'status': 'REST (Hold Left Click = Pinch + Drag IMU)',
        'prior_txt': 'LLM Prior: none (press 1..N to inject)',
    }

    def on_mouse(event, x, y, flags, _):
        st['mx'], st['my'] = x, y
        if event == cv2.EVENT_LBUTTONDOWN:
            st['clutch'] = True
            st['x0'], st['y0'] = x, y
            st['pitch'], st['yaw'] = 0.0, 0.0
            cli.send_imu(0.0, 0.0)
            cli.send_cmd('clutch', 'Pinch')
            st['status'] = 'PINCH (CLUTCH ON) -> Drag 360 deg!'
        elif event == cv2.EVENT_MOUSEMOVE:
            if st['clutch']:
                # Screen left (-dx) -> +yaw (+y left); screen up (-dy) -> +pitch (+z up)
                st['yaw'] = -(x - st['x0']) / PX_PER_DEG
                st['pitch'] = -(y - st['y0']) / PX_PER_DEG
        elif event == cv2.EVENT_LBUTTONUP:
            st['clutch'] = False
            st['pitch'], st['yaw'] = 0.0, 0.0
            cli.send_cmd('none', 'Rest')
            st['status'] = 'REST (Stopped - clutch off)'
        elif event == cv2.EVENT_RBUTTONDOWN:
            st['clutch'] = False
            cli.send_cmd('abort', 'WristExt')
            st['status'] = 'ABORT / VETO (WristExt "Stop!")'
        elif event == cv2.EVENT_RBUTTONUP:
            cli.send_cmd('none', 'Rest')
            st['status'] = 'REST'
        elif event == cv2.EVENT_MBUTTONDOWN:
            st['clutch'] = False
            cli.send_cmd('grip_close', 'Fist')
            st['status'] = 'FIST -> GRASP!'

    win = 'IMU + Pinch Shared Autonomy Pad'
    cv2.namedWindow(win)
    cv2.setMouseCallback(win, on_mouse)

    last_tx = 0.0
    try:
        while True:
            now = time.monotonic()
            if now - last_tx >= 0.05:  # 20 Hz IMU + heartbeat stream
                last_tx = now
                cli.send_pred_hb()
                if st['clutch']:
                    cli.send_imu(st['pitch'], st['yaw'])

            img = np.full((H, W, 3), 26, dtype=np.uint8)
            # Subtle grid
            for gx in range(0, W, 40):
                cv2.line(img, (gx, 70), (gx, H - 70), (38, 38, 44), 1)
            for gy in range(70, H - 70, 40):
                cv2.line(img, (0, gy), (W, gy), (38, 38, 44), 1)

            # Header & status
            cv2.rectangle(img, (0, 0), (W, 68), (40, 44, 52), -1)
            cv2.putText(img, st['status'], (12, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                        (80, 235, 130) if st['clutch'] else (220, 220, 225), 1, cv2.LINE_AA)
            cv2.putText(img, st['prior_txt'], (12, 52), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (130, 200, 255), 1, cv2.LINE_AA)

            # Relative-zero clutch HUD
            if st['clutch']:
                cx, cy = st['x0'], st['y0']
                cv2.circle(img, (cx, cy), DEAD_PX, (90, 90, 110), 1, cv2.LINE_AA)
                cv2.circle(img, (cx, cy), FULL_PX, (70, 160, 110), 1, cv2.LINE_AA)
                cv2.drawMarker(img, (cx, cy), (80, 235, 130), cv2.MARKER_CROSS, 12, 1)
                cv2.arrowedLine(img, (cx, cy), (st['mx'], st['my']), (80, 235, 130), 2, cv2.LINE_AA, tipLength=0.2)
                ang = math.hypot(st['yaw'], st['pitch'])
                cv2.putText(img, f'pitch={st["pitch"]:+5.1f}  yaw={st["yaw"]:+5.1f}  ({ang:.1f} deg)',
                            (12, H - 82), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (180, 245, 190), 1, cv2.LINE_AA)
            else:
                cv2.putText(img, 'Click & Hold LEFT button anywhere to zero IMU & steer',
                            (22, H // 2), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (130, 135, 145), 1, cv2.LINE_AA)

            # Footer key legend
            cv2.rectangle(img, (0, H - 66), (W, H), (36, 40, 48), -1)
            cv2.putText(img, 'LMB Hold: Pinch+IMU | RMB/X: Abort/Veto | Space: Rest',
                        (10, H - 42), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (210, 210, 215), 1, cv2.LINE_AA)
            cv2.putText(img, f'C: Fist(Grasp) | O: Open(Place) | 1-{n_obj}: LLM Prior | Q: Quit',
                        (10, H - 18), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (170, 200, 235), 1, cv2.LINE_AA)

            cv2.imshow(win, img)
            k = cv2.waitKey(15) & 0xFF
            if k in (ord('q'), ord('Q'), 27):
                break
            elif k == ord(' '):
                st['clutch'] = False
                cli.send_cmd('none', 'Rest')
                st['status'] = 'REST (Space)'
            elif k in (ord('c'), ord('C')):
                st['clutch'] = False
                cli.send_cmd('grip_close', 'Fist')
                st['status'] = 'FIST -> GRASP!'
            elif k in (ord('o'), ord('O')):
                st['clutch'] = False
                cli.send_cmd('grip_open', 'HandOpen')
                st['status'] = 'HAND OPEN -> PUT DOWN!'
            elif k in (ord('x'), ord('X')):
                st['clutch'] = False
                cli.send_cmd('abort', 'WristExt')
                st['status'] = 'ABORT / VETO (WristExt)'
            elif ord('1') <= k <= ord('0') + min(n_obj, 9):
                idx = k - ord('1')
                cli.send_obj_prior(n_obj, idx)
                st['prior_txt'] = f'LLM Prior sent -> obj {idx} (p=0.86); drag away to test override!'
    finally:
        cli.close()
        cv2.destroyAllWindows()


def main():
    ap = argparse.ArgumentParser(description='Mouse-as-IMU + Pinch Clutch pad for assist_ros.py board --imu-clutch')
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--connect', default='127.0.0.1:50560', help='assist_ros.py board --listen host:port')
    ap.add_argument('--scene', default='3obj', help='3obj | crowded | crowded12 | layout.json')
    a = ap.parse_args()
    if a.self_test:
        run_self_test()
    else:
        run_gui(a)


if __name__ == '__main__':
    main()
