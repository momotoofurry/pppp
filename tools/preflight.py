"""R21 pre-session check, WSL side (lab_kit/SOP_Kinova_R21.md 0.1). Reads only; it creates data/<ID>/ and nothing else.
Prints one line per check (PASS / WARN / FAIL / INFO) and exits 1 if anything FAILs.
  python3 tools/preflight.py --id T01 [--arm-ip <IP>] [--jitter]
--jitter runs src/pc/s7_test/loop_jitter.py 300 (5 min); --arm-ip pings the arm over the wired link."""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(REPO, 'src', 'assist'))
import profile_guard as PG  # noqa: E402

TESTS = ['src/pc/test_sop_commands.py', 'src/assist/test_profile_guard.py', 'src/assist/test_conf_sm.py',
         'src/pc/sim/kinova_trials_test.py', 'src/pc/test_day2_reload_live.py', 'tools/test_postcheck.py']
TEMPLATE_SCENE = 'lab_kit/tabletop_scene.json'
results = []


def rep(level, name, detail=''):
    results.append(level)
    print(f'{level:<4} {name}' + (f'  ({detail})' if detail else ''), flush=True)


def run(cmd, timeout=120):
    try:
        p = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return -1, f'timeout after {timeout} s'
    except OSError as e:
        return -1, str(e)


def last_line(text):
    lines = [x for x in text.splitlines() if x.strip()]
    return lines[-1][:160] if lines else ''


def check_git():
    _, br = run(['git', 'rev-parse', '--abbrev-ref', 'HEAD'])
    rep('PASS' if br == 'leaf-refresh' else 'WARN', f'git branch {br}', '' if br == 'leaf-refresh' else 'expected leaf-refresh')
    _, st = run(['git', 'status', '--porcelain'])
    if st:
        rep('FAIL', 'git working tree is dirty: --profile t1_r21 will refuse to start',
            '; '.join(st.splitlines()[:4]))
    else:
        rep('PASS', 'git working tree clean')
    rc, _ = run(['git', 'fetch', '-q', 'origin', br], timeout=30)
    if rc != 0:
        rep('WARN', 'git fetch failed: could not compare with GitHub (offline?)')
        return
    _, head = run(['git', 'rev-parse', 'HEAD'])
    _, remote = run(['git', 'rev-parse', f'origin/{br}'])
    rep('PASS' if head == remote else 'WARN', f'local {head[:7]} vs origin/{br} {remote[:7]}',
        '' if head == remote else 'pull or push before the session')


def check_profile():
    try:
        cfg, sha, _ = PG.load_profile_yaml()
    except Exception as e:  # noqa: BLE001
        rep('FAIL', 't1_r21.yaml could not be read', repr(e))
        return
    rep('INFO', f't1_r21.yaml sha256 {sha[:12]}...')
    scene = str(cfg.get('scene', ''))
    sp = scene if os.path.isabs(scene) else os.path.join(REPO, scene)
    if not os.path.exists(sp):
        rep('FAIL', f'scene file missing: {scene}')
        return
    got = hashlib.sha256(open(sp, 'rb').read()).hexdigest()
    want = str(cfg.get('scene_sha256', '')).lower()
    rep('PASS' if got == want else 'FAIL', f'scene {scene} sha256 matches t1_r21.yaml',
        '' if got == want else f'file {got[:12]}..., yaml {want[:12]}...')
    if scene == TEMPLATE_SCENE:
        rep('WARN', 'scene is still the template: take the lab snapshot and lock it first (SOP 1.3)')
    fw = cfg.get('firmware_md5')
    rep('INFO' if fw else 'WARN', f'expected board firmware md5 {fw} ({cfg.get("firmware_bytes")} B)' if fw
        else 'no firmware_md5 in t1_r21.yaml', 'checked on Windows by tools/preflight_win.ps1' if fw else '')


def check_tests():
    for t in TESTS:
        if not os.path.exists(os.path.join(REPO, t)):
            rep('FAIL', f'test missing: {t}')
            continue
        rc, out = run([sys.executable, t], timeout=300)
        rep('PASS' if rc == 0 else 'FAIL', f'test {t}', last_line(out) if rc != 0 else '')


def check_data(sid):
    d = os.path.join(REPO, 'data', sid)
    os.makedirs(d, exist_ok=True)
    files = sorted(os.listdir(d))
    rep('INFO', f'data/{sid}/ ready', f'{len(files)} files already there' if files else 'empty')
    win = f'/mnt/d/r21_data/{sid}'
    if os.path.isdir('/mnt/d'):
        rep('INFO', f'Windows data folder {win}', 'exists' if os.path.isdir(win) else 'created by preflight_win.ps1')


def check_tools(arm_ip):
    rep('PASS' if shutil.which('ros2') else 'WARN', 'ros2 on PATH',
        '' if shutil.which('ros2') else 'source /opt/ros/<distro>/setup.bash and the kortex workspace')
    if arm_ip:
        rc, out = run(['ping', '-c', '3', '-W', '1', arm_ip], timeout=15)
        m = re.search(r'(\d+)% packet loss', out)
        rep('PASS' if rc == 0 else 'FAIL', f'ping arm {arm_ip}', m.group(0) if m else last_line(out))
    else:
        rep('INFO', 'arm ping skipped (pass --arm-ip <IP>)')


def check_jitter():
    print('     loop_jitter.py 300 runs for 5 minutes...', flush=True)
    rc, out = run([sys.executable, 'src/pc/s7_test/loop_jitter.py', '300'], timeout=420)
    passed = rc == 0 and bool(out) and out.splitlines()[-1].strip() == 'PASS'
    rep('PASS' if passed else 'FAIL', 'WSL clock / loop jitter (300 s)', '' if passed else last_line(out))


def main():
    ap = argparse.ArgumentParser(description='R21 pre-session check (WSL side)')
    ap.add_argument('--id', required=True, help='subject code, e.g. T01 (never a name)')
    ap.add_argument('--arm-ip', default='', help='Kinova IP to ping over the wired link')
    ap.add_argument('--jitter', action='store_true', help='also run loop_jitter.py 300 (5 min)')
    a = ap.parse_args()
    if not re.fullmatch(r'[A-Za-z]\w{1,15}', a.id):
        sys.exit('--id must be a short subject code such as T01')
    print(f'=== R21 preflight (WSL)  id={a.id}  repo={REPO}', flush=True)
    check_git()
    check_profile()
    check_tests()
    check_data(a.id)
    check_tools(a.arm_ip)
    if a.jitter:
        check_jitter()
    else:
        rep('INFO', 'loop_jitter skipped (pass --jitter, or run SOP 0.1 by hand)')
    n_fail, n_warn = results.count('FAIL'), results.count('WARN')
    print(f'=== {"READY" if not n_fail else "NOT READY"}: {n_fail} FAIL, {n_warn} WARN', flush=True)
    sys.exit(1 if n_fail else 0)


if __name__ == '__main__':
    main()
