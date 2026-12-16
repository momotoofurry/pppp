"""src/r21_score_session.py: window rules on a synthetic clock, then the whole chain on the author's real 11/23
self-test recordings (T00_d1_S enrollment -> T00_d2_S stream; skipped when /mnt/d/selftest_data/T00 is absent).
The live board is played by the same C library run like the board (rtl_idle after every packet), its rows written
in the bridge's MCU-CSV format with the board's window counter offset and the bridge's receive delay, so:
  Pre-Probe parity must be 100 %, Coupled must differ from Static only through the Rest-prototype updates,
  a Day-1 enroll.json that does not match must FAIL, and an MCU CSV without predictions must FAIL.
  python3 src/test_r21_score_session.py"""
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import r21_score_session as SS  # noqa: E402

T00 = '/mnt/d/selftest_data/T00'
ok = True


def check(name, cond, detail=''):
    global ok
    print(('ok   ' if cond else 'FAIL ') + name + (f'  ({detail})' if detail and not cond else ''))
    ok &= bool(cond)


def unit():
    t = 1_800_000_000_000.0 + np.arange(2000 * 60) * 0.5
    t = np.floor(t / 13.5) * 13.5                            # batched receive stamps like the bridge
    clock = SS.Clock(t)
    check('clock rate 2000 Hz from batched stamps', abs(clock.rate_hz - 2000) < 0.5, f'{clock.rate_hz}')
    w = SS.cue_windows(clock, clock.ms(20000), clock.ms(28000))       # a 4 s cue
    check('cue windows start after on + 500 ms + one window', w[0] - SS.WIN >= 20000 + 1000 - 30, f'{w[:2]}')
    check('cue windows capped at 30, inside the cue', len(w) == 30 and w[-1] <= 28000 + 30, f'{len(w)} {w[-1]}')
    sp = [SS.rest_span(clock, clock.ms(40000), clock.ms(100000))]
    cmds = [(41000, 'up'), (41200, 'none'), (39900, 'down'), (sp[0][1] + 10, 'left'), (int(sp[0][0]) + SS.WIN + 200, 'grip_close')]
    n, m = SS.count_fa(cmds, sp)
    check('FA counts activations inside the rest only', n == 2, f'{n}')
    check('rest minutes from the span', abs(m - (sp[0][1] - sp[0][0]) / 2000 / 60) < 1e-9)
    preds = {fe: (c, c, 1, 0, 0) for c, ws in [(0, w)] for fe in ws}
    s = SS.score_cues(preds, [(0, w)] + [(c, []) for c in SS.ACTIVE if c != 0])
    check('balanced accuracy needs all 6 classes', np.isnan(s['act_bal_pct']))


def loader_columns():
    """day2_reload / read_emg must take ch1..ch8 from the bridge layout 'unix_ms,frame,ch1_V..ch8_V'"""
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, 'X_d1_S_emg.csv')
        with open(p, 'w') as f:
            f.write('unix_ms,frame,' + ','.join(f'ch{i}_V' for i in range(1, 9)) + '\n')
            for k in range(3000):
                f.write(f'{1.8e12 + k * 0.5:.1f},{k},' + ','.join(f'{(c + 1) * 1e-6:.1e}' for c in range(8)) + '\n')
        open(os.path.join(td, 'X_d1_S_task.csv'), 'w').write('unix_ms,segment,event,target\n')
        q8 = SS.DR.load_day1_enrollment_and_clip(td, 'X_d1_S')['q8']
        want = [round((c + 1) * 1e-6 / SS.PR.LSB_VOLT) for c in range(8)]
        check('day2_reload loader: ch1..ch8, not the frame counter', list(q8[100]) == want, f'{list(q8[100])}')
        _t, q = SS.read_emg(p)
        check('scorer reader: ch1..ch8, not the frame counter', list(q[100]) == want, f'{list(q[100])}')


def write_probe(path, cues, rests):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['unix_ms', 'segment', 'event', 'target'])
        for cls, on, off in cues:
            w.writerow([on, 'labelled', 'cue_on', cls])
            w.writerow([off, 'labelled', 'cue_off', cls])
        for on, off in rests:
            w.writerow([on, 'task', 'rest_on', 'Rest'])
            w.writerow([off, 'task', 'rest_off', 'Rest'])


def t00_events():
    """T00_d2_S: segment 1 (first rep of each active gesture) + segment-2 task rests -> Pre-Probe;
    segment 5 (3 reps) + segment-4 task rests -> Post-Probe."""
    seg, pre_c, post_c, pre_r, post_r, seen = 0, [], [], [], [], set()
    on = r_on = None
    for r in SS.read_rows(f'{T00}/T00_d2_S/T00_d2_S_task.csv'):
        ev, t, tg = r['event'], float(r['unix_ms']), r['target']
        if ev == 'seg_start':
            seg += 1
        elif r['segment'] == 'labelled' and ev == 'cue_on':
            on = (tg, t)
        elif r['segment'] == 'labelled' and ev == 'cue_off' and on and tg != 'Rest':
            if seg == 1 and tg not in seen:
                pre_c.append((tg, on[1], t))
                seen.add(tg)
            elif seg == 5:
                post_c.append((tg, on[1], t))
        elif r['segment'] == 'task' and ev == 'rest_on':
            r_on = t
        elif r['segment'] == 'task' and ev == 'rest_off' and r_on:
            (pre_r if seg == 2 else post_r if seg == 4 else []).append((r_on, t))
            r_on = None
    return pre_c, post_c, pre_r, post_r


def fake_live(board, d1, q8, clock, path, with_preds=True):
    SS.enroll(board, d1, clip=False)
    board.stream(q8, len(q8), idle=True)
    rng = np.random.default_rng(7)
    rows = []
    for fe, (_e, cls, acc, m100, gt) in board.preds.items():
        rows.append((clock.ms(fe) + 6.3 + rng.uniform(0, 3), 'pred', fe // SS.STEP + 777, SS.PR.GESTURES9[cls], '',
                     acc, m100 / 1000.0, gt))
    for fe, cmd in board.cmds:
        rows.append((clock.ms(fe) + 6.5, 'command', fe // SS.STEP + 777, '', cmd, '', 1.0, ''))
    rows.sort()
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['unix_ms', 'kind', 'window', 't_us', 'gesture', 'command', 'accepted', 'ratio', 'pushed', 'event', 'value'])
        for t, kind, win, g, cmd, acc, ratio, gt in rows:
            if kind == 'pred' and not with_preds:
                continue
            w.writerow([f'{t:.1f}', kind, win, 0, g, cmd, acc, f'{ratio:.3f}', gt, '', ''])
    return dict(board.preds)


def run(win, wsl, *extra):
    p = subprocess.run([sys.executable, os.path.join(HERE, 'r21_score_session.py'), '--id', 'T99', '--win-dir', win,
                        '--wsl-dir', wsl] + list(extra), capture_output=True, text=True)
    out = os.path.join(wsl, 'T99_t1_score.json')
    rec = json.load(open(out, encoding='utf-8')) if os.path.exists(out) else {}
    return p.returncode, p.stdout + p.stderr, rec


def chain():
    if not os.path.isdir(f'{T00}/T00_d2_S'):
        print('skip T00 chain: /mnt/d/selftest_data/T00 not found')
        return
    with tempfile.TemporaryDirectory() as td:
        win, wsl = os.path.join(td, 'win'), os.path.join(td, 'wsl')
        os.makedirs(win)
        os.makedirs(wsl)
        for s, d in (('T00_d1_S/T00_d1_S_emg.csv', 'T99_d1_S_emg.csv'), ('T00_d1_S/T00_d1_S_task.csv', 'T99_d1_S_task.csv'),
                     ('T00_d2_S/T00_d2_S_emg.csv', 'T99_d2_emg.csv')):
            os.symlink(f'{T00}/{s}', os.path.join(win, d))
        pre_c, post_c, pre_r, post_r = t00_events()
        write_probe(os.path.join(win, 'T99_d2_pre_task.csv'), pre_c, pre_r)
        write_probe(os.path.join(win, 'T99_d2_post_task.csv'), post_c, post_r)
        print('     building the fake live board from the real T00 streams ...', flush=True)
        board = SS.Board(SS.build_lib())
        d1 = SS.DR.load_day1_enrollment_and_clip(win, 'T99_d1_S')
        ref = SS.enroll(board, d1, clip=True)
        enroll = {'live_lock_w': ref['lock_w'], 'live_gate_thr_nV': ref['gate_thr_nV'],
                  'live_fingerprint_windows': ref['fingerprint_windows'], 'live_fingerprint_sha256': ref['fingerprint_sha256']}
        json.dump(enroll, open(os.path.join(win, 'T99_d1_enroll.json'), 'w'))
        t, q8 = SS.read_emg(os.path.join(win, 'T99_d2_emg.csv'))
        clock = SS.Clock(t)
        live = fake_live(board, d1, q8, clock, os.path.join(win, 'T99_d2_mcu.csv'))
        check('replay windows end on packet boundaries', all(fe % SS.STEP == 0 for fe in live))

        rc, out, rec = run(win, wsl)
        print('\n'.join('     | ' + x for x in out.splitlines() if x.startswith(('PASS', 'WARN', 'FAIL', '  ', '==='))))
        check('T00 chain scores VALID', rc == 0 and rec.get('valid'), out[-600:])
        par = rec.get('pre_probe_parity', {})
        check('Pre-Probe parity 100 % (placement + replay exact)', par.get('class_agreement_pct') == 100.0, f'{par}')
        check('live rows placed in one counter run', rec.get('live', {}).get('counter_runs') == 1)
        t1 = rec.get('t1', {})
        st, cp = t1.get('static', {}), t1.get('coupled', {})
        check('cues line up with the EMG (energy >= 2 x rest)', rec.get('cue_energy_ratio_median', 0) >= 2.0,
              f'{rec.get("cue_energy_ratio_median")}')
        ab_s, ab_c = st.get('post_probe', {}).get('act_bal_pct'), cp.get('post_probe', {}).get('act_bal_pct')
        check('both arms give a plausible accuracy (40-100 %)', all(isinstance(x, float) and 40 <= x <= 100 for x in (ab_s, ab_c)),
              f'{ab_s} / {ab_c}')
        check('no Post-Probe window without a prediction',
              st.get('post_probe', {}).get('missing_windows') == 0 and cp.get('post_probe', {}).get('missing_windows') == 0)
        check('both arms scored on 18 Post-Probe cues', len(st.get('post_probe', {}).get('per_cue', [])) == 18
              and len(cp.get('post_probe', {}).get('per_cue', [])) == 18)
        g3 = rec.get('gate3_record', {})
        check('gate3 record has the r21_gate3_stats keys', all(k in g3 for k in (
            'subject_id', 'static_ba_pp', 'coupled_ba_pp', 'pure_rest_min', 'fa_static_count', 'fa_coupled_count')))

        bad = dict(enroll, live_lock_w=enroll['live_lock_w'] + 1)
        json.dump(bad, open(os.path.join(win, 'T99_d1_enroll.json'), 'w'))
        rc, out, rec = run(win, wsl)
        check('Day-1 model mismatch -> FAIL, not valid', rc == 1 and rec.get('valid') is False and 'Static = board' in out)
        json.dump(enroll, open(os.path.join(win, 'T99_d1_enroll.json'), 'w'))

        fake_live(board, d1, q8, clock, os.path.join(win, 'T99_d2_mcu.csv'), with_preds=False)
        rc, out, rec = run(win, wsl)
        check('MCU CSV without predictions -> FAIL', rc == 1 and 'no live predictions' in out)

        shutil.copy(os.path.join(win, 'T99_d2_pre_task.csv'), os.path.join(wsl, 'T99_d2_pre_task.csv'))
        os.remove(os.path.join(win, 'T99_d2_pre_task.csv'))
        rc, out, rec = run(win, wsl)
        check('probe file on the WSL side is flagged', 'WSL clock' in out)


if __name__ == '__main__':
    unit()
    loader_columns()
    chain()
    print('R21 SCORE SESSION ALL OK' if ok else 'R21 SCORE SESSION FAILED')
    sys.exit(0 if ok else 1)
