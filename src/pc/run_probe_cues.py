#!/usr/bin/env python3
"""100% Read-Only Day-2 Pre-Probe / Post-Probe Cue Timer (PREREG_R21 / Gate-3).

Safety guarantee:
  - Zero third-party dependencies (Python stdlib only).
  - NEVER imports `serial`, `socket`, or any MCU/TrignoBridge transport module.
  - Physically impossible to transmit `RTL_LABEL_START` or mutate MCU state during Day-2 probes.

Output CSV schema matches T00 `*_task.csv`:
  unix_ms,segment,event,target
    - labelled:     seg_start, cue_on, cue_off, seg_end  (targets: WristExt, WristFlex, RadialDev, UlnarDev, HandOpen, Fist)
    - task:         seg_start, rest_on, rest_off, seg_end (target: Rest; strictly pure tabletop rest, T1 co-primary)
    - posture_rest: seg_start, posture_rest_on, posture_rest_off, seg_end
                    (target: PostureRest; optional secondary arm-posture perturbation strictly AFTER pure rest;
                     NEVER uses rest_on/rest_off so T1 pure-Rest parsers cannot mix posture data)
"""
import argparse
import csv
import math
import os
import random
import sys
import tempfile
import time
from typing import List, Optional, Tuple

POSTURE_SUB_CUES = (
    ('Posture_ElbowFlex', '手肘自然彎曲離桌並放鬆 (Elbow Flexed, Relaxed)'),
    ('Posture_Pronated', '前臂掌心朝下離桌並放鬆 (Forearm Pronated, Relaxed)'),
    ('Posture_Supinated', '前臂掌心朝上離桌並放鬆 (Forearm Supinated, Relaxed)'),
    ('Posture_Raised', '前臂抬高約 15 cm 懸停並放鬆 (Forearm Raised ~15 cm, Relaxed)'),
)

S7_ACTIVE_CLASSES: List[Tuple[int, str, str]] = [
    (0, 'WristExt', '手腕上翹 (WristExt / up)'),
    (1, 'WristFlex', '手腕下壓 (WristFlex / down)'),
    (2, 'RadialDev', '手腕左偏 (RadialDev / left)'),
    (3, 'UlnarDev', '手腕右偏 (UlnarDev / right)'),
    (6, 'HandOpen', '手掌張開 (HandOpen / grip_open)'),
    (7, 'Fist', '握拳 (Fist / grip_close)'),
]

DEFAULT_REST_SEC = {'pre': 120.0, 'post': 180.0}
DEFAULT_POSTURE_SEC = {'pre': 0.0, 'post': 60.0}
DEFAULT_REPS = {'pre': 1, 'post': 3}


def build_cue_schedule(mode: str, seed: int) -> List[Tuple[int, str, str]]:
    """Build balanced randomized cue order (pre: 1 rep x 6 = 6 cues; post: 3 reps x 6 = 18 cues)."""
    reps = DEFAULT_REPS[mode]
    rng = random.Random(seed)
    schedule: List[Tuple[int, str, str]] = []
    for _ in range(reps):
        block = list(S7_ACTIVE_CLASSES)
        rng.shuffle(block)
        if schedule and block[0][0] == schedule[-1][0]:
            block[0], block[-1] = block[-1], block[0]
        schedule.extend(block)
    return schedule


def run_probe(
    mode: str,
    out_csv: str,
    cue_sec: float = 4.0,
    rest_sec: float = -1.0,
    inter_sec: float = 2.5,
    posture_sec: Optional[float] = None,
    seed: int = 2026,
    quiet: bool = False,
    time_scale: float = 1.0,
) -> List[Tuple[int, str, str, str]]:
    """Execute read-only Day-2 probe cues + pure tabletop rest (+ optional scripted posture block) and write CSV."""
    if mode not in ('pre', 'post'):
        raise ValueError(f'Unsupported mode: {mode}')
    eff_rest = DEFAULT_REST_SEC[mode] if rest_sec < 0.0 else rest_sec
    eff_posture = DEFAULT_POSTURE_SEC[mode] if posture_sec is None else posture_sec
    for pname, pval in (('cue_sec', cue_sec), ('inter_sec', inter_sec), ('rest_sec', eff_rest), ('posture_sec', eff_posture)):
        if not math.isfinite(pval) or pval < 0.0:
            raise ValueError(f'{pname} must be finite and >= 0, got {pval}')
    schedule = build_cue_schedule(mode, seed)
    rows: List[Tuple[int, str, str, str]] = []

    def now_ms() -> int:
        return int(round(time.time() * 1000.0))

    def emit(segment: str, event: str, target: str) -> int:
        ts = now_ms()
        rows.append((ts, segment, event, target))
        return ts

    def sleep_scaled(sec: float) -> None:
        if sec > 0.0 and time_scale > 0.0:
            time.sleep(sec * time_scale)

    def _flush_csv() -> None:
        out_dir = os.path.dirname(os.path.abspath(out_csv))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        with open(out_csv, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['unix_ms', 'segment', 'event', 'target'])
            w.writerows(rows)

    if not quiet:
        posture_desc = f'{eff_posture:.1f}s (4x{eff_posture / len(POSTURE_SUB_CUES):.1f}s)' if eff_posture > 0.0 else 'disabled'
        print(f'=== Day-2 Read-Only {mode.upper()}-Probe (cues={len(schedule)} x {cue_sec:.1f}s, '
              f'inter={inter_sec:.1f}s, pure_rest={eff_rest:.1f}s, posture_rest={posture_desc}) ===')
        print('[SAFE] Read-only timer: NO serial/socket connection to MCU or TrignoBridge.')

    # Record resolved parameters so skipped / pre-default / aborted posture blocks are distinguishable
    emit('meta', 'probe_config',
         f'mode={mode};cue_sec={cue_sec:.2f};inter_sec={inter_sec:.2f};'
         f'rest_sec={eff_rest:.2f};posture_sec={eff_posture:.2f}')

    # 1) Active gesture cues (segment='labelled')
    emit('labelled', 'seg_start', f'{mode}_probe')
    for idx, (_cls_id, name, zh_label) in enumerate(schedule, start=1):
        if not quiet:
            print(f'[{idx:02d}/{len(schedule):02d}] 準備下一個手勢... ({inter_sec:.1f}s)', flush=True)
        sleep_scaled(inter_sec)
        if not quiet:
            print(f'[{idx:02d}/{len(schedule):02d}] >>> 執行: {zh_label}  ({cue_sec:.1f}s) <<<', flush=True)
        emit('labelled', 'cue_on', name)
        sleep_scaled(cue_sec)
        emit('labelled', 'cue_off', name)
        if not quiet:
            print(f'[{idx:02d}/{len(schedule):02d}] 放鬆 (Rest)', flush=True)
    sleep_scaled(inter_sec)
    emit('labelled', 'seg_end', f'{mode}_probe')

    # 2) Pure tabletop rest block (segment='task', rest_on .. rest_off; T1 co-primary)
    if not quiet:
        print(f'\n>>> 開始純桌面靜止區塊 ({eff_rest:.1f}s)：請受試者「純桌面靜止放鬆、勿抬臂」 <<<', flush=True)
    emit('task', 'seg_start', f'{mode}_pure_rest')
    emit('task', 'rest_on', 'Rest')
    try:
        sleep_scaled(eff_rest)
        rest_off_ms = emit('task', 'rest_off', 'Rest')
        emit('task', 'seg_end', f'{mode}_pure_rest')
    except KeyboardInterrupt:
        emit('task', 'rest_off', 'Rest_aborted')
        emit('task', 'seg_end', f'{mode}_pure_rest_aborted')
        _flush_csv()
        raise

    # 3) Optional secondary scripted arm-posture perturbation block (strictly AFTER pure tabletop rest)
    #    Isolated under segment='posture_rest' and event='posture_rest_on'/'posture_rest_off'
    #    so offline T1 pure-Rest parsers scanning segment=='task' & event=='rest_on' can NEVER mix posture data.
    if eff_posture > 0.0:
        sub_sec = eff_posture / len(POSTURE_SUB_CUES)
        if not quiet:
            print(
                f'\n>>> [次要姿態干擾區塊 — 不計入 T1 主靜止] ({eff_posture:.1f}s, 4 姿態各 {sub_sec:.1f}s)：'
                '請依序變換前臂姿態並保持放鬆 (Kinova 已關閉，僅記錄 MCU 解碼輸出) <<<',
                flush=True,
            )
        sleep_scaled(inter_sec)
        while now_ms() <= rest_off_ms:
            time.sleep(0.001)
        emit('posture_rest', 'seg_start', f'{mode}_posture_rest')
        emit('posture_rest', 'posture_rest_on', 'PostureRest')
        try:
            for p_idx, (p_name, p_zh) in enumerate(POSTURE_SUB_CUES, start=1):
                if not quiet:
                    print(f'  [姿態 {p_idx}/{len(POSTURE_SUB_CUES)}] {p_zh} ({sub_sec:.1f}s)', flush=True)
                emit('posture_rest', 'posture_sub_on', p_name)
                sleep_scaled(sub_sec)
                emit('posture_rest', 'posture_sub_off', p_name)
            emit('posture_rest', 'posture_rest_off', 'PostureRest')
            emit('posture_rest', 'seg_end', f'{mode}_posture_rest')
        except KeyboardInterrupt:
            emit('posture_rest', 'posture_rest_off', 'PostureRest_aborted')
            emit('posture_rest', 'seg_end', f'{mode}_posture_rest_aborted')
            _flush_csv()
            raise

    _flush_csv()

    if not quiet:
        print(f'[DONE] Wrote {len(rows)} events -> {out_csv}')
    return rows


def run_self_test() -> None:
    """Fast non-interactive self-test verifying schema, posture isolation, balance, and zero-transport isolation."""
    # Verify read-only transport isolation
    for forbidden in ('serial', 'pyserial', 'socket'):
        assert forbidden not in sys.modules, f'Forbidden transport module loaded: {forbidden}'

    expected_targets = {name for _, name, _ in S7_ACTIVE_CLASSES}

    def _read_and_check_base(csv_path: str, mode: str, n_cues: int, expect_posture: bool) -> List[dict]:
        with open(csv_path, 'r', encoding='utf-8') as f:
            rdr = csv.DictReader(f)
            assert rdr.fieldnames == ['unix_ms', 'segment', 'event', 'target'], f'Bad header: {rdr.fieldnames}'
            parsed = list(rdr)

        # 1 meta row + labelled (2 + 2*n_cues) + pure rest (4) + optional posture (4 + 2*4 sub-cues = 12)
        expected_rows = 1 + 2 + 2 * n_cues + 4 + (12 if expect_posture else 0)
        assert len(parsed) == expected_rows, f'{mode}: expected {expected_rows} rows, got {len(parsed)}'
        assert parsed[0]['segment'] == 'meta' and parsed[0]['event'] == 'probe_config'
        assert f'mode={mode};' in parsed[0]['target'] and 'posture_sec=' in parsed[0]['target']

        cue_on = [r['target'] for r in parsed if r['segment'] == 'labelled' and r['event'] == 'cue_on']
        cue_off = [r['target'] for r in parsed if r['segment'] == 'labelled' and r['event'] == 'cue_off']
        assert len(cue_on) == n_cues and cue_on == cue_off
        assert set(cue_on) == expected_targets
        reps = DEFAULT_REPS[mode]
        for name in expected_targets:
            assert cue_on.count(name) == reps, f'{mode}: class {name} count != {reps}'

        # Schema isolation + T1 pure-Rest parser check: strictly segment=='task' & event in ('rest_on','rest_off')
        all_rest_on = [r for r in parsed if r['event'] == 'rest_on']
        all_rest_off = [r for r in parsed if r['event'] == 'rest_off']
        assert len(all_rest_on) == 1 and len(all_rest_off) == 1
        assert all_rest_on[0]['segment'] == 'task' and all_rest_off[0]['segment'] == 'task'
        assert all_rest_on[0]['target'] == 'Rest' and all_rest_off[0]['target'] == 'Rest'
        t1_rest_start = int(all_rest_on[0]['unix_ms'])
        t1_rest_end = int(all_rest_off[0]['unix_ms'])

        posture_rows = [r for r in parsed if r['segment'] == 'posture_rest']
        posture_on = [r for r in parsed if r['event'] == 'posture_rest_on']
        posture_off = [r for r in parsed if r['event'] == 'posture_rest_off']
        sub_on = [r['target'] for r in parsed if r['event'] == 'posture_sub_on']
        sub_off = [r['target'] for r in parsed if r['event'] == 'posture_sub_off']
        if expect_posture:
            assert len(posture_rows) == 12, f'{mode}: expected 12 posture_rest rows, got {len(posture_rows)}'
            assert len(posture_on) == 1 and len(posture_off) == 1
            assert sub_on == sub_off == [p[0] for p in POSTURE_SUB_CUES]
            assert posture_on[0]['segment'] == 'posture_rest' and posture_off[0]['segment'] == 'posture_rest'
            # Strict non-overlap with T1 pure-Rest window
            assert int(posture_on[0]['unix_ms']) > t1_rest_end >= t1_rest_start, (
                f'posture_rest_on ({posture_on[0]["unix_ms"]}) must be strictly > rest_off ({t1_rest_end})'
            )
            assert int(posture_off[0]['unix_ms']) >= int(posture_on[0]['unix_ms'])
        else:
            assert len(posture_rows) == 0, f'{mode}: expected 0 posture_rest rows, got {len(posture_rows)}'
            assert len(posture_on) == 0 and len(posture_off) == 0 and len(sub_on) == 0

        ts = [int(r['unix_ms']) for r in parsed]
        assert ts == sorted(ts), f'{mode}: timestamps not monotonic'
        return parsed

    # Reject nan / inf / negative durations
    for bad_val in (float('nan'), float('inf'), -1.0):
        try:
            run_probe('post', '/tmp/_unused.csv', posture_sec=bad_val, quiet=True)
            raise AssertionError(f'Expected ValueError for posture_sec={bad_val}')
        except ValueError:
            pass

    with tempfile.TemporaryDirectory() as td:
        # 1) --mode pre default (posture_sec=None -> resolves to 0.0 -> 0 posture_rest rows)
        pre_csv = os.path.join(td, 'test_pre_task.csv')
        run_probe(
            mode='pre',
            out_csv=pre_csv,
            cue_sec=4.0,
            rest_sec=-1.0,
            inter_sec=2.5,
            posture_sec=None,
            seed=2026,
            quiet=True,
            time_scale=1e-5,
        )
        _read_and_check_base(pre_csv, 'pre', 6, expect_posture=False)

        # 2) (a) --mode post with --posture-sec 0.02 (1 rest_on/off + 1 separate posture_rest_on/off, posture_rest_on > rest_off)
        post_pos_csv = os.path.join(td, 'test_post_posture_task.csv')
        run_probe(
            mode='post',
            out_csv=post_pos_csv,
            cue_sec=0.0,
            rest_sec=0.005,
            inter_sec=0.002,
            posture_sec=0.02,
            seed=2026,
            quiet=True,
            time_scale=1.0,
        )
        _read_and_check_base(post_pos_csv, 'post', 18, expect_posture=True)

        # 3) --mode post default (posture_sec=None -> resolves to 60.0 -> posture_rest emitted)
        post_def_csv = os.path.join(td, 'test_post_default_task.csv')
        run_probe(
            mode='post',
            out_csv=post_def_csv,
            cue_sec=4.0,
            rest_sec=-1.0,
            inter_sec=2.5,
            posture_sec=None,
            seed=2026,
            quiet=True,
            time_scale=1e-5,
        )
        _read_and_check_base(post_def_csv, 'post', 18, expect_posture=True)

        # 4) (b) --mode post --posture-sec 0 -> 0 posture_rest rows
        post_zero_csv = os.path.join(td, 'test_post_noposture_task.csv')
        run_probe(
            mode='post',
            out_csv=post_zero_csv,
            cue_sec=4.0,
            rest_sec=-1.0,
            inter_sec=2.5,
            posture_sec=0.0,
            seed=2026,
            quiet=True,
            time_scale=1e-5,
        )
        _read_and_check_base(post_zero_csv, 'post', 18, expect_posture=False)

    # (c) Re-verify zero serial/socket modules imported after full run
    for forbidden in ('serial', 'pyserial', 'socket'):
        assert forbidden not in sys.modules, f'Forbidden transport module loaded: {forbidden}'

    print('RUN_PROBE_CUES ALL OK')


def main() -> None:
    ap = argparse.ArgumentParser(description='100% Read-Only Day-2 Pre/Post Probe Cue Timer (no MCU/serial I/O)')
    ap.add_argument('--mode', choices=['pre', 'post'], default='post', help='Probe mode: pre (6 cues) or post (18 cues)')
    ap.add_argument('--out', default=None, help='Output T00-compatible *_task.csv path')
    ap.add_argument('--cue-sec', type=float, default=4.0, help='Active cue hold duration in seconds (default: 4.0)')
    ap.add_argument('--rest-sec', type=float, default=-1.0,
                    help='Pure tabletop rest duration in seconds (default: 120.0 for pre, 180.0 for post)')
    ap.add_argument('--inter-sec', type=float, default=2.5, help='Inter-cue relax interval in seconds (default: 2.5)')
    ap.add_argument('--posture-sec', type=float, default=None,
                    help='Optional secondary arm-posture perturbation duration in seconds strictly after pure rest '
                         '(default: 60.0 for post, 0.0 for pre; pass 0 to disable)')
    ap.add_argument('--seed', type=int, default=2026, help='RNG seed for balanced cue randomization')
    ap.add_argument('--self-test', action='store_true', help='Run fast non-interactive schema & isolation self-test')
    args = ap.parse_args()

    if args.self_test:
        run_self_test()
        return

    if not args.out:
        ap.error('--out is required unless --self-test is specified')

    run_probe(
        mode=args.mode,
        out_csv=args.out,
        cue_sec=args.cue_sec,
        rest_sec=args.rest_sec,
        inter_sec=args.inter_sec,
        posture_sec=args.posture_sec,
        seed=args.seed,
    )


if __name__ == '__main__':
    main()
