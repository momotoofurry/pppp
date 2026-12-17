"""R21 data check after each lab day (lab_kit/SOP_Kinova_R21.md 2.6 / 3.8). Reads only.
Looks for every file the SOP writes, in the Windows folder (/mnt/d/r21_data/<ID>) and the WSL folder (data/<ID>),
and checks that each one is complete enough for the preregistered analyses. Exits 1 if anything FAILs.
  python3 tools/postcheck.py --id T01 --day 1
  python3 tools/postcheck.py --id T01 --day 2
The EMG CSV is read in full (about 10 s per 100 MB)."""
import argparse
import csv
import json
import math
import os
import sys

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
sys.path.insert(0, os.path.join(REPO, 'src', 'pc'))
import protocol as PR  # noqa: E402

FS = 2000.0
S7_NAMES = [PR.GESTURES9[c] for c in PR.S7_CLASSES]            # 7 gestures of Day-1 enrollment (incl. Rest)
ACTIVE6 = [n for n in S7_NAMES if n != 'Rest']                  # 6 active gestures of the probes
ERR_WORDS = ('error', 'dropped', 'crc', 'overflow', 'ovf')


class Report:
    def __init__(self):
        self.levels = []

    def __call__(self, level, name, detail=''):
        self.levels.append(level)
        print(f'{level:<4} {name}' + (f'  ({detail})' if detail else ''), flush=True)

    def fails(self):
        return self.levels.count('FAIL')


def find(dirs, name):
    for d in dirs:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return None


def emg_stats(path):
    """one pass over <name>_emg.csv: samples, span, rate, frame gaps, per-channel RMS (V)"""
    n, t0, t1, prev, gaps = 0, None, None, None, 0
    ss = [0.0] * 8
    with open(path, encoding='utf-8') as f:
        f.readline()
        for line in f:
            p = line.split(',')
            if len(p) < 10:
                continue
            t = float(p[0])
            fr = int(float(p[1]))
            if t0 is None:
                t0 = t
            t1 = t
            if prev is not None and fr != prev + 1:
                gaps += 1
            prev = fr
            for c in range(8):
                v = float(p[2 + c])
                ss[c] += v * v
            n += 1
    span = (t1 - t0) / 1000.0 if n > 1 else 0.0
    return {'n': n, 't0': t0, 't1': t1, 'span_s': span, 'rate': n / span if span > 0 else 0.0, 'gaps': gaps,
            'rms_uV': [math.sqrt(s / max(1, n)) * 1e6 for s in ss]}


def check_emg(rep, path, label):
    if not path:
        rep('FAIL', f'{label} EMG CSV missing')
        return None
    print(f'     reading {path} ...', flush=True)
    st = emg_stats(path)
    rep('PASS' if st['span_s'] > 60 else 'FAIL', f'{label} EMG {st["n"]:,} samples over {st["span_s"] / 60:.1f} min')
    ok_rate = abs(st['rate'] - FS) / FS < 0.01
    rep('PASS' if ok_rate else 'FAIL', f'{label} EMG rate {st["rate"]:.1f} Hz', '' if ok_rate else 'expected 2000 Hz +-1 %')
    rep('PASS' if st['gaps'] == 0 else 'WARN', f'{label} EMG frame counter gaps: {st["gaps"]}')
    rms = st['rms_uV']
    dead = [i + 1 for i in range(4) if rms[i] < 0.5]
    rep('FAIL' if dead else 'PASS', f'{label} EMG ch1-4 RMS ' + ' / '.join(f'{r:.1f}' for r in rms[:4]) + ' uV',
        f'channel {dead} flat: sensor not streaming' if dead else '')
    return st


def read_events(path):
    with open(path, encoding='utf-8') as f:
        return list(csv.DictReader(f))


def cue_counts(rows, segment='labelled', first_segment_only=False):
    counts, seg_idx, times = {}, 0, []
    for r in rows:
        if r.get('segment') != segment:
            continue
        if r.get('event') == 'seg_start':
            seg_idx += 1
        if first_segment_only and seg_idx != 1:
            continue
        if r.get('event') == 'cue_on':
            counts[r.get('target', '')] = counts.get(r.get('target', ''), 0) + 1
            times.append(float(r['unix_ms']))
    return counts, times


def rest_span_s(rows, on='rest_on', off='rest_off'):
    t_on = next((float(r['unix_ms']) for r in rows if r.get('event') == on), None)
    t_off = next((float(r['unix_ms']) for r in rows if r.get('event') == off and 'aborted' not in r.get('target', '')),
                 None)
    return None if t_on is None or t_off is None else (t_off - t_on) / 1000.0, t_on, t_off


def within(st, times, rep, label):
    if st is None or not times:
        return
    inside = st['t0'] <= min(times) and max(times) <= st['t1']
    rep('PASS' if inside else 'FAIL', f'{label} cues inside the EMG recording',
        '' if inside else 'the EMG CSV does not cover these cues: was TrignoBridge recording?')


def exploratory(rep, dirs, prefix, st, light=False, more_emg=()):
    """AMENDMENT_2026-12-17 exploratory blocks (ADL idle block, light-force cues): reported as INFO / PASS / WARN
    only, never FAIL, so they can never change COMPLETE / INCOMPLETE of the preregistered R21 check"""
    spans = []

    def covered(times, label):
        if not spans:
            spans.extend(s for s in [st] + [emg_stats(q) for q in (find(dirs, m) for m in more_emg) if q] if s and s.get('t0') is not None)
        if spans and times and not any(s['t0'] <= min(times) and max(times) <= s['t1'] for s in spans):
            rep('WARN', f'{label} outside the EMG recording', 'was TrignoBridge still recording?')
    p = find(dirs, f'{prefix}_adl_task.csv')
    if not p:
        rep('INFO', f'{prefix}_adl_task.csv absent: ADL block not recorded (exploratory, optional)')
    else:
        rows = read_events(p)
        on, secs, acts, aborted, times = {}, 0.0, [], [], []
        for r in rows:
            if r.get('segment') != 'adl':
                continue
            t, ev, tg = float(r['unix_ms']), r.get('event'), r.get('target', '')
            times.append(t)
            if ev == 'adl_on':
                on[tg] = t
            elif ev == 'adl_off':
                if tg.endswith('_aborted'):
                    aborted.append(tg)
                elif tg in on:
                    secs += (t - on.pop(tg)) / 1000.0
                    acts.append(tg)
        markers = sum(1 for r in rows if r.get('event') == 'marker')
        rep('PASS' if acts and not aborted else 'WARN',
            f'ADL block: {len(acts)} activities, {secs / 60:.1f} min, {markers} markers (exploratory)',
            (f'aborted {aborted}' if aborted else '') or ('' if acts else 'no completed activity'))
        covered(times, 'ADL block')
    if light:
        p = find(dirs, f'{prefix}_light_task.csv')
        if not p:
            rep('INFO', f'{prefix}_light_task.csv absent: light-force cues not recorded (exploratory, optional)')
        else:
            counts, times = cue_counts(read_events(p))
            good = sorted(counts) == sorted(ACTIVE6) and all(v == 3 for v in counts.values())
            rep('PASS' if good else 'WARN', f'light-force cues: {sum(counts.values())} (exploratory)',
                '' if good else f'expected 3 x {ACTIVE6}, got {counts}')
            covered(times, 'light-force cues')


def check_mcu(rep, path, label):
    if not path:
        rep('FAIL', f'{label} MCU CSV missing')
        return
    bad = {}
    with open(path, encoding='utf-8') as f:
        for r in csv.DictReader(f):
            if r.get('kind') == 'status' and any(w in (r.get('event') or '').lower() for w in ERR_WORDS):
                try:
                    v = float(r.get('value') or 0)
                except ValueError:
                    v = 0
                if v > 0:
                    bad[r['event']] = max(bad.get(r['event'], 0), v)
    rep('PASS' if not bad else 'WARN', f'{label} MCU error counters', ', '.join(f'{k}={v:g}' for k, v in bad.items()))


def ops_slots(path):
    """'<ms>,note slots 16:11:15:5:16:11:15:5 -> ch 1-8,1' written by TrignoBridge run; None when absent"""
    if not path:
        return None
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            i = line.find('note slots ')
            if i >= 0:
                return line[i + len('note slots '):].split(' ->')[0].strip()
    return None


def check_slots(rep, ops_path, label, want=None):
    """board uses ch1-4 = the first four --slots; Day 2 must map the same sensors as Day 1"""
    sl = ops_slots(ops_path)
    if sl is None:
        rep('WARN', f'{label} TCU slots not found in ops.csv', 'cannot confirm which sensors fed ch1-4')
        return None
    if want is not None and sl != want:
        rep('FAIL', f'{label} TCU slots {sl} differ from Day 1 {want}', 'ch1-4 come from other sensors than Day 1')
    else:
        rep('PASS', f'{label} TCU slots {sl}' + (' (same as Day 1)' if want else ''))
    return sl


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def day1(rep, a, dirs):
    nm = f'{a.id}_d1_{a.cond}'
    st = check_emg(rep, find(dirs, f'{nm}_emg.csv'), 'Day 1')
    check_mcu(rep, find(dirs, f'{nm}_mcu.csv'), 'Day 1')
    rep('PASS' if find(dirs, f'{nm}_ops.csv') else 'WARN', f'{nm}_ops.csv present')
    check_slots(rep, find(dirs, f'{nm}_ops.csv'), 'Day 1')
    tp = find(dirs, f'{nm}_task.csv')
    if not tp:
        rep('FAIL', f'{nm}_task.csv missing: Day 2 cannot reload the model (TaskScreen, SOP 2.3)')
    else:
        counts, times = cue_counts(read_events(tp), first_segment_only=True)
        missing = [g for g in S7_NAMES if counts.get(g, 0) == 0]
        thin = [g for g in S7_NAMES if counts.get(g, 0) == 1]
        if missing:
            rep('FAIL', f'enrollment cues: {missing} never cued', f'counts {counts}')
        elif thin:
            rep('FAIL', f'enrollment cues: {thin} only once: Phase 2 would be empty for them', f'counts {counts}')
        else:
            rep('PASS', 'enrollment cues: all 7 S7 gestures, ' + ', '.join(f'{g} {counts[g]}' for g in S7_NAMES))
        within(st, times, rep, 'Day 1 enrollment')
    ej = find(dirs, f'{a.id}_d1_enroll.json')
    if not ej:
        rep('FAIL', f'{a.id}_d1_enroll.json missing: Day 2 has nothing to compare with (SOP 2.4)')
    else:
        j = load_json(ej)
        ok = j.get('live_lock_w', 0) > 0 and j.get('live_fingerprint_windows', 0) > 0 and j.get('live_fingerprint_sha256')
        rep('PASS' if ok else 'FAIL', f'Day-1 model on the board: lock_w {j.get("live_lock_w")}, '
            f'gate {j.get("live_gate_thr_nV")} nV, fingerprint {j.get("live_fingerprint_windows")} windows')
    exploratory(rep, dirs, f'{a.id}_d1', st, more_emg=(f'{a.id}_d1_P_emg.csv',))   # ADL after the practice run


def day2(rep, a, dirs):
    nm = f'{a.id}_d2'
    rj = find(dirs, f'{nm}_reload.json')
    if not rj:
        rep('FAIL', f'{nm}_reload.json missing (SOP 3.2)')
    else:
        m = load_json(rj).get('matches_day1')
        rep('PASS' if m is True else 'FAIL', f'Day-2 reload matches Day 1: {m}')
    st = check_emg(rep, find(dirs, f'{nm}_emg.csv'), 'Day 2')
    check_mcu(rep, find(dirs, f'{nm}_mcu.csv'), 'Day 2')
    check_slots(rep, find(dirs, f'{nm}_ops.csv'), 'Day 2', ops_slots(find(dirs, f'{a.id}_d1_{a.cond}_ops.csv')))
    rep('PASS' if find(dirs, f'{nm}_rtt.csv') else 'WARN', f'{nm}_rtt.csv present')
    for mode, reps_, rest_min in (('pre', 1, 120.0), ('post', 3, 180.0)):
        p = find(dirs, f'{nm}_{mode}_task.csv')
        if not p:
            rep('FAIL', f'{nm}_{mode}_task.csv missing ({mode.capitalize()}-Probe)')
            continue
        rows = read_events(p)
        counts, times = cue_counts(rows)
        good = sorted(counts) == sorted(ACTIVE6) and all(v == reps_ for v in counts.values())
        rep('PASS' if good else 'FAIL', f'{mode.capitalize()}-Probe cues: {sum(counts.values())}',
            '' if good else f'expected {reps_} x {ACTIVE6}, got {counts}')
        span, t_on, t_off = rest_span_s(rows)
        ok_rest = span is not None and span >= rest_min - 2
        rep('PASS' if ok_rest else 'FAIL', f'{mode.capitalize()}-Probe pure rest '
            + (f'{span:.0f} s' if span is not None else 'missing'), '' if ok_rest else f'need {rest_min:.0f} s')
        within(st, times + ([t_on, t_off] if span is not None else []), rep, f'{mode.capitalize()}-Probe')
        if mode == 'post':
            ps, _, _ = rest_span_s(rows, 'posture_rest_on', 'posture_rest_off')
            rep('PASS' if ps else 'WARN', 'Post-Probe posture block ' + (f'{ps:.0f} s' if ps else 'absent (secondary only)'))
    tr = find(dirs, f'{nm}_trials_result.csv')
    if not tr:
        rep('FAIL', f'{nm}_trials_result.csv missing (kinova_trials run)')
    else:
        rows = read_events(tr)
        sc = [r for r in rows if str(r.get('practice')) == '0']
        done = [r for r in sc if r.get('outcome')]
        out = {}
        for r in done:
            out[r['outcome']] = out.get(r['outcome'], 0) + 1
        rep('PASS' if len(done) == 12 else 'FAIL', f'scored trials {len(done)}/12', ', '.join(f'{k} {v}' for k, v in out.items()))
    mp = find(dirs, f'{nm}_manifest.json')
    if not mp:
        rep('FAIL', f'{nm}_manifest.json missing (assist_ros.py ends by writing it: was it stopped with Ctrl+C?)')
    else:
        m = load_json(mp)
        git = m.get('git') or {}
        ov = m.get('rehearsal_overrides') or {}
        rep('PASS' if m.get('profile') == 't1_r21' else 'FAIL', f'manifest profile {m.get("profile")}')
        rep('PASS' if not git.get('dirty') and not any(ov.values()) else 'FAIL',
            f'manifest git {str(git.get("commit", ""))[:7]} clean, no rehearsal overrides',
            '' if not git.get('dirty') and not any(ov.values()) else f'dirty={git.get("dirty")} overrides={ov}')
        audit_ok = not m.get('ros_audit_end_error') and not m.get('forbid_datagram_hits')
        rep('PASS' if audit_ok else 'FAIL', f'ROS audit x{m.get("ros_audit_count")}, forbidden datagrams {m.get("forbid_datagram_hits")}',
            m.get('ros_audit_end_error') or '')
        d = m.get('conf_sm_diagnostics') or {}
        rep('INFO', f'confirmations: {m.get("range_labels_sent")} ranges sent, conf_rate {d.get("conf_rate")}, '
            f'rejected {d.get("rejected_counts")}, deadman stops {m.get("deadman_stops")}')
        rp = m.get('rejected_windows_jsonl')
        rp_ok = bool(rp) and (os.path.exists(rp) or find(dirs, os.path.basename(rp)))
        rep('PASS' if rp_ok else 'FAIL', f'rejected windows JSONL ({m.get("rejected_windows_n")} segments)',
            '' if rp_ok else 'not written: PREREG_GATE3 2.2 item 6 needs it')
    for f in (f'{nm}_task_events.csv', f'{nm}_board_events.csv', f'{nm}_assist_board.csv', f'{nm}_assist_labels.csv'):
        p = find(dirs, f)
        rep('PASS' if p and os.path.getsize(p) > 0 else 'FAIL', f'{f} present')
    exploratory(rep, dirs, nm, st, light=True)


def main():
    ap = argparse.ArgumentParser(description='R21 data check after a lab day')
    ap.add_argument('--id', required=True)
    ap.add_argument('--day', type=int, choices=[1, 2], required=True)
    ap.add_argument('--cond', default='S', help='Day-1 TaskScreen condition letter (S, or T after a re-record)')
    ap.add_argument('--win-dir', default=None, help='default /mnt/d/r21_data/<ID>')
    ap.add_argument('--wsl-dir', default=None, help='default data/<ID>')
    a = ap.parse_args()
    dirs = [a.win_dir or f'/mnt/d/r21_data/{a.id}', a.wsl_dir or os.path.join(REPO, 'data', a.id)]
    print(f'=== R21 postcheck  id={a.id} day={a.day}  folders: {", ".join(dirs)}', flush=True)
    rep = Report()
    (day1 if a.day == 1 else day2)(rep, a, dirs)
    n_fail, n_warn = rep.fails(), rep.levels.count('WARN')
    print(f'=== {"COMPLETE" if not n_fail else "INCOMPLETE"}: {n_fail} FAIL, {n_warn} WARN', flush=True)
    return 1 if n_fail else 0


if __name__ == '__main__':
    sys.exit(main())
