"""tools/postcheck.py on synthetic lab folders: a complete Day 1 / Day 2 passes, each kind of missing piece fails.
  python3 tools/test_postcheck.py"""
import csv
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'src', 'pc'))
import protocol as PR  # noqa: E402

S7 = [PR.GESTURES9[c] for c in PR.S7_CLASSES]
ACT = [g for g in S7 if g != 'Rest']
T0 = 1_800_000_000_000.0
ok = True


def check(name, cond):
    global ok
    print(('ok   ' if cond else 'FAIL ') + name)
    ok &= bool(cond)


def emg(path, seconds, flat_ch=None):
    with open(path, 'w', encoding='utf-8') as f:
        f.write('unix_ms,frame,' + ','.join(f'ch{i}_V' for i in range(1, 9)) + '\n')
        for k in range(int(seconds * 2000)):
            v = [2e-5 * math.sin(k * 0.3 + c) for c in range(8)]
            if flat_ch is not None:
                v[flat_ch] = 0.0
            f.write(f'{T0 + k * 0.5:.1f},{k},' + ','.join(f'{x:.3e}' for x in v) + '\n')


def mcu(path):
    with open(path, 'w', encoding='utf-8') as f:
        f.write('unix_ms,kind,window,t_us,gesture,command,accepted,ratio,pushed,event,value\n')
        f.write(f'{T0:.1f},status,,,,,,,,receive ring high-water (bytes),221\n')


def task_d1(path, reps=3):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['unix_ms', 'segment', 'event', 'step', 'trial', 'target', 'command', 'command_gesture', 'window',
                    'phase', 'result', 'latency_ms', 'text'])
        t = T0 + 5000
        w.writerow([t, 'labelled', 'seg_start'] + [''] * 10)
        for _ in range(reps):
            for g in S7:
                w.writerow([t, 'labelled', 'cue_on', '', '', g] + [''] * 7)
                w.writerow([t + 4000, 'labelled', 'cue_off', '', '', g] + [''] * 7)
                t += 5000
        w.writerow([t, 'labelled', 'seg_end'] + [''] * 10)


def probe(path, reps, rest_s, posture=True):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['unix_ms', 'segment', 'event', 'target'])
        t = T0 + 2000
        for _ in range(reps):
            for g in ACT:
                w.writerow([t, 'labelled', 'cue_on', g])
                w.writerow([t + 3000, 'labelled', 'cue_off', g])
                t += 4000
        w.writerow([t, 'task', 'rest_on', 'Rest'])
        t += rest_s * 1000
        w.writerow([t, 'task', 'rest_off', 'Rest'])
        if posture:
            w.writerow([t, 'posture_rest', 'posture_rest_on', 'PostureRest'])
            w.writerow([t + 40000, 'posture_rest', 'posture_rest_off', 'PostureRest'])


def adl(path, start_s, n_acts=6, aborted=False):
    acts = ['Typing', 'Writing', 'Phone', 'Drinking', 'Talking', 'Reaching'][:n_acts]
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['unix_ms', 'segment', 'event', 'target'])
        t = T0 + start_s * 1000
        w.writerow([t, 'meta', 'adl_config', 'activity_sec=10.00'])
        w.writerow([t, 'adl', 'seg_start', 'adl_block'])
        for i, a in enumerate(acts):
            w.writerow([t, 'adl', 'adl_on', a])
            if i == 1:
                w.writerow([t + 3000, 'adl', 'marker', 'm'])
            end = a + '_aborted' if aborted and i == len(acts) - 1 else a
            w.writerow([t + 10000, 'adl', 'adl_off', end])
            t += 12000
        w.writerow([t, 'adl', 'seg_end', 'adl_block_aborted' if aborted else 'adl_block'])


def run(sid, day, win, wsl):
    p = subprocess.run([sys.executable, os.path.join(HERE, 'postcheck.py'), '--id', sid, '--day', str(day),
                        '--win-dir', win, '--wsl-dir', wsl], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def day1_folder(d, **kw):
    emg(os.path.join(d, 'T99_d1_S_emg.csv'), kw.get('emg_s', 200), kw.get('flat'))
    mcu(os.path.join(d, 'T99_d1_S_mcu.csv'))
    open(os.path.join(d, 'T99_d1_S_ops.csv'), 'w').write('1796191785669.4,note slots 16:11:15:5:16:11:15:5 -> ch 1-8,1\n')
    task_d1(os.path.join(d, 'T99_d1_S_task.csv'), kw.get('reps', 3))
    if kw.get('adl'):
        adl(os.path.join(d, 'T99_d1_adl_task.csv'), kw.get('adl_start', 100))
    if kw.get('practice_emg'):                    # _d1_P recording, 300 s after the enrollment one ends
        with open(os.path.join(d, 'T99_d1_P_emg.csv'), 'w', encoding='utf-8') as f:
            f.write('unix_ms,frame,' + ','.join(f'ch{i}_V' for i in range(1, 9)) + '\n')
            for k in range(int(300 * 2000)):
                f.write(f'{T0 + 300000 + k * 0.5:.1f},{k},' + ','.join(['2e-5'] * 8) + '\n')
    if kw.get('enroll', True):
        json.dump({'live_lock_w': 88, 'live_gate_thr_nV': 1234, 'live_fingerprint_windows': 300,
                   'live_fingerprint_sha256': 'ab' * 32}, open(os.path.join(d, 'T99_d1_enroll.json'), 'w'))


def day2_folders(win, wsl, **kw):
    emg(os.path.join(win, 'T99_d2_emg.csv'), 560)
    mcu(os.path.join(win, 'T99_d2_mcu.csv'))
    open(os.path.join(win, 'T99_d2_rtt.csv'), 'w').write('x\n')
    open(os.path.join(win, 'T99_d1_S_ops.csv'), 'w').write('1,note slots 16:11:15:5:16:11:15:5 -> ch 1-8,1\n')
    open(os.path.join(win, 'T99_d2_ops.csv'), 'w').write(f"1,note slots {kw.get('slots2', '16:11:15:5:16:11:15:5')} -> ch 1-8,1\n")
    json.dump({'matches_day1': kw.get('match', True)}, open(os.path.join(win, 'T99_d2_reload.json'), 'w'))
    probe(os.path.join(win, 'T99_d2_pre_task.csv'), 1, 120)
    probe(os.path.join(win, 'T99_d2_post_task.csv'), 3, kw.get('post_rest', 180))
    if kw.get('adl'):
        adl(os.path.join(win, 'T99_d2_adl_task.csv'), kw.get('adl_start', 300), aborted=kw.get('adl_aborted', False))
    if kw.get('light'):
        probe(os.path.join(win, 'T99_d2_light_task.csv'), kw.get('light_reps', 3), 0, posture=False)
    for f in ('task_events', 'board_events', 'assist_board', 'assist_labels'):
        open(os.path.join(wsl, f'T99_d2_{f}.csv'), 'w').write('x\n')
    with open(os.path.join(wsl, 'T99_d2_trials_result.csv'), 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['trial', 'practice', 'outcome'])
        for i in range(2):
            w.writerow([i, 1, 'success'])
        for i in range(kw.get('n_trials', 12)):
            w.writerow([i + 2, 0, 'success' if i % 3 else 'timeout'])
    rj = os.path.join(wsl, 'T99_d2_rejected_windows.jsonl')
    if kw.get('rejected', True):
        open(rj, 'w').write('')
    json.dump({'profile': 't1_r21', 'git': {'commit': 'abcdef0', 'dirty': kw.get('dirty', False)},
               'rehearsal_overrides': {'allow_dirty': False, 'no_grip_check': False}, 'ros_audit_count': 3,
               'ros_audit_end_error': None, 'forbid_datagram_hits': 0, 'deadman_stops': 0, 'range_labels_sent': 20,
               'conf_sm_diagnostics': {'conf_rate': 0.6, 'rejected_counts': {}},
               'rejected_windows_jsonl': rj, 'rejected_windows_n': 0},
              open(os.path.join(wsl, 'T99_d2_manifest.json'), 'w'))


def case(name, day, want_ok, want_text='', **kw):
    with tempfile.TemporaryDirectory() as td:
        win, wsl = os.path.join(td, 'win'), os.path.join(td, 'wsl')
        os.makedirs(win)
        os.makedirs(wsl)
        (day1_folder(win, **kw) if day == 1 else day2_folders(win, wsl, **kw))
        rc, out = run('T99', day, win, wsl)
        good = (rc == 0) == want_ok and want_text in out
        check(name, good)
        if not good:
            print(out)


def main():
    case('Day 1 complete -> COMPLETE', 1, True, 'COMPLETE')
    case('Day 1 one rep per gesture -> Phase 2 empty', 1, False, 'only once', reps=1)
    case('Day 1 enroll.json missing', 1, False, 'enroll.json missing', enroll=False)
    case('Day 1 flat channel', 1, False, 'flat', flat=2)
    case('Day 2 complete -> COMPLETE', 2, True, 'COMPLETE')
    case('Day 2 reload mismatch', 2, False, 'matches Day 1: False', match=False)
    case('Day 2 post rest too short', 2, False, 'need 180 s', post_rest=60)
    case('Day 2 only 10 scored trials', 2, False, 'scored trials 10/12', n_trials=10)
    case('Day 2 dirty git in manifest', 2, False, 'dirty=True', dirty=True)
    case('Day 2 rejected windows not written', 2, False, 'not written', rejected=False)
    case('Day 2 slots differ from Day 1', 2, False, 'differ from Day 1', slots2='1-8')
    # exploratory blocks (AMENDMENT_2026-12-17): never FAIL, never change COMPLETE
    case('Day 1 with ADL block -> COMPLETE', 1, True, 'ADL block: 6 activities', adl=True)
    case('Day 2 without exploratory blocks -> COMPLETE, noted', 2, True, 'ADL block not recorded')
    case('Day 1 ADL after the enrollment EMG -> WARN only', 1, True, 'ADL block outside the EMG', adl=True,
         adl_start=400)
    case('Day 1 ADL inside the practice (_d1_P) EMG -> no WARN', 1, True, '0 WARN', adl=True, adl_start=400,
         practice_emg=True)
    case('Day 2 with ADL + light-force -> COMPLETE', 2, True, 'light-force cues: 18', adl=True, light=True)
    case('Day 2 ADL marker counted', 2, True, '1 markers', adl=True)
    case('Day 2 aborted ADL -> WARN only', 2, True, 'aborted', adl=True, adl_aborted=True)
    case('Day 2 ADL after EMG ended -> WARN only', 2, True, 'ADL block outside the EMG', adl=True, adl_start=900)
    case('Day 2 light-force short -> WARN only', 2, True, 'expected 3 x', light=True, light_reps=1)
    print('POSTCHECK ALL OK' if ok else 'POSTCHECK FAILED')
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
