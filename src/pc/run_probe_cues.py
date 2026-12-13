#!/usr/bin/env python3
"""100% Read-Only Day-2 Pre-Probe / Post-Probe Cue Timer (PREREG_R21 / Gate-3).

Safety guarantee:
  - Zero third-party dependencies (Python stdlib only).
  - NEVER imports `serial`, `socket`, or any MCU/TrignoBridge transport module.
  - Physically impossible to transmit `RTL_LABEL_START` or mutate MCU state during Day-2 probes.

Output CSV schema matches T00 `*_task.csv`:
  unix_ms,segment,event,target
    - labelled: seg_start, cue_on, cue_off, seg_end  (targets: WristExt, WristFlex, RadialDev, UlnarDev, HandOpen, Fist)
    - task:     seg_start, rest_on, rest_off, seg_end (target: Rest; strictly pure tabletop rest)
"""
import argparse
import csv
import os
import random
import sys
import tempfile
import time
from typing import List, Tuple

S7_ACTIVE_CLASSES: List[Tuple[int, str, str]] = [
    (0, 'WristExt', '手腕上翹 (WristExt / up)'),
    (1, 'WristFlex', '手腕下壓 (WristFlex / down)'),
    (2, 'RadialDev', '手腕左偏 (RadialDev / left)'),
    (3, 'UlnarDev', '手腕右偏 (UlnarDev / right)'),
    (6, 'HandOpen', '手掌張開 (HandOpen / grip_open)'),
    (7, 'Fist', '握拳 (Fist / grip_close)'),
]

DEFAULT_REST_SEC = {'pre': 120.0, 'post': 180.0}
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
    seed: int = 2026,
    quiet: bool = False,
    time_scale: float = 1.0,
) -> List[Tuple[int, str, str, str]]:
    """Execute read-only Day-2 probe cues + pure tabletop rest block and write T00-compatible CSV."""
    if mode not in ('pre', 'post'):
        raise ValueError(f'Unsupported mode: {mode}')
    eff_rest = DEFAULT_REST_SEC[mode] if rest_sec < 0.0 else rest_sec
    schedule = build_cue_schedule(mode, seed)
    rows: List[Tuple[int, str, str, str]] = []

    def now_ms() -> int:
        return int(round(time.time() * 1000.0))

    def emit(segment: str, event: str, target: str) -> None:
        rows.append((now_ms(), segment, event, target))

    def sleep_scaled(sec: float) -> None:
        if sec > 0.0 and time_scale > 0.0:
            time.sleep(sec * time_scale)

    if not quiet:
        print(f'=== Day-2 Read-Only {mode.upper()}-Probe (cues={len(schedule)} x {cue_sec:.1f}s, '
              f'inter={inter_sec:.1f}s, pure_rest={eff_rest:.1f}s) ===')
        print('[SAFE] Read-only timer: NO serial/socket connection to MCU or TrignoBridge.')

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

    # 2) Pure tabletop rest block (segment='task', rest_on .. rest_off)
    if not quiet:
        print(f'\n>>> 開始純桌面靜止區塊 ({eff_rest:.1f}s)：請受試者「純桌面靜止放鬆、勿抬臂」 <<<', flush=True)
    emit('task', 'seg_start', f'{mode}_pure_rest')
    emit('task', 'rest_on', 'Rest')
    sleep_scaled(eff_rest)
    emit('task', 'rest_off', 'Rest')
    emit('task', 'seg_end', f'{mode}_pure_rest')

    out_dir = os.path.dirname(os.path.abspath(out_csv))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_csv, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['unix_ms', 'segment', 'event', 'target'])
        w.writerows(rows)

    if not quiet:
        print(f'[DONE] Wrote {len(rows)} events -> {out_csv}')
    return rows


def run_self_test() -> None:
    """Fast (~0.01s) non-interactive self-test verifying schema, balance, and zero-transport isolation."""
    # Verify read-only transport isolation
    for forbidden in ('serial', 'pyserial', 'socket'):
        assert forbidden not in sys.modules, f'Forbidden transport module loaded: {forbidden}'

    expected_targets = {name for _, name, _ in S7_ACTIVE_CLASSES}
    with tempfile.TemporaryDirectory() as td:
        for mode, n_cues in (('pre', 6), ('post', 18)):
            out_csv = os.path.join(td, f'test_{mode}_task.csv')
            run_probe(
                mode=mode,
                out_csv=out_csv,
                cue_sec=4.0,
                rest_sec=-1.0,
                inter_sec=2.5,
                seed=2026,
                quiet=True,
                time_scale=1e-5,
            )
            with open(out_csv, 'r', encoding='utf-8') as f:
                rdr = csv.DictReader(f)
                assert rdr.fieldnames == ['unix_ms', 'segment', 'event', 'target'], f'Bad header: {rdr.fieldnames}'
                parsed = list(rdr)

            # Exact row count: seg_start + 2*n_cues + seg_end + (seg_start + rest_on + rest_off + seg_end)
            expected_rows = 2 + 2 * n_cues + 4
            assert len(parsed) == expected_rows, f'{mode}: expected {expected_rows} rows, got {len(parsed)}'

            cue_on = [r['target'] for r in parsed if r['segment'] == 'labelled' and r['event'] == 'cue_on']
            cue_off = [r['target'] for r in parsed if r['segment'] == 'labelled' and r['event'] == 'cue_off']
            assert len(cue_on) == n_cues and cue_on == cue_off
            assert set(cue_on) == expected_targets
            reps = DEFAULT_REPS[mode]
            for name in expected_targets:
                assert cue_on.count(name) == reps, f'{mode}: class {name} count != {reps}'

            rest_on = [r for r in parsed if r['segment'] == 'task' and r['event'] == 'rest_on']
            rest_off = [r for r in parsed if r['segment'] == 'task' and r['event'] == 'rest_off']
            assert len(rest_on) == 1 and len(rest_off) == 1
            assert rest_on[0]['target'] == 'Rest' and rest_off[0]['target'] == 'Rest'

            ts = [int(r['unix_ms']) for r in parsed]
            assert ts == sorted(ts), f'{mode}: timestamps not monotonic'

    print('RUN_PROBE_CUES ALL OK')


def main() -> None:
    ap = argparse.ArgumentParser(description='100% Read-Only Day-2 Pre/Post Probe Cue Timer (no MCU/serial I/O)')
    ap.add_argument('--mode', choices=['pre', 'post'], default='post', help='Probe mode: pre (6 cues) or post (18 cues)')
    ap.add_argument('--out', default=None, help='Output T00-compatible *_task.csv path')
    ap.add_argument('--cue-sec', type=float, default=4.0, help='Active cue hold duration in seconds (default: 4.0)')
    ap.add_argument('--rest-sec', type=float, default=-1.0,
                    help='Pure tabletop rest duration in seconds (default: 120.0 for pre, 180.0 for post)')
    ap.add_argument('--inter-sec', type=float, default=2.5, help='Inter-cue relax interval in seconds (default: 2.5)')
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
        seed=args.seed,
    )


if __name__ == '__main__':
    main()
