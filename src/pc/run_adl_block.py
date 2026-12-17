#!/usr/bin/env python3
"""Read-only cue timer for the exploratory daily-activity (ADL) idle block (AMENDMENT_2026-12-17, not part of the
preregistered R21 analysis).

The subject keeps the sensors on and does ordinary daily activities while TrignoBridge keeps recording EMG and the
MCU decoder output; Kinova is disarmed (assist_ros.py closed). Afterwards the logged decoder output tells what the arm
WOULD have been commanded to do during activities that are not meant as control (S2 in the 2026-12 problem definition).

Safety guarantee (same as run_probe_cues.py):
  - Python stdlib only; never imports `serial` or `socket`; cannot send anything to the MCU or TrignoBridge.

Output CSV (same header as the probe files; run it on WINDOWS so the clock matches TrignoBridge's EMG CSV):
  unix_ms,segment,event,target
    meta: adl_config     (resolved parameters)
    adl:  seg_start, adl_on <Activity>, adl_off <Activity>, marker <text>, seg_end
  The segment / events are 'adl' / 'adl_on' / 'adl_off' on purpose: parsers of the preregistered pure rest
  (segment 'task', rest_on / rest_off) can never pick them up.
  marker: during an activity press  m  to timestamp something unusual (sneeze, accidental gesture, cable pull),
  or  n  for a note typed afterwards (Windows console only; elsewhere markers are disabled).

usage (Windows PowerShell, while TrignoBridge is still recording):
  python src\\pc\\run_adl_block.py --out D:\\r21_data\\<ID>\\<ID>_d2_adl_task.csv
  python src\\pc\\run_adl_block.py --self-test
"""
import argparse
import csv
import math
import os
import random
import sys
import time
from typing import List, Optional, Sequence, Tuple

ACTIVITIES: List[Tuple[str, str]] = [
    ('Typing', '打字：用鍵盤打一段文字，照平常的速度'),
    ('Writing', '寫字：用紙筆抄寫或隨意寫字'),
    ('Phone', '滑手機：看訊息、滑網頁、打字回覆'),
    ('Drinking', '喝水：用裝滿水的杯子或水瓶，單手拿起來喝一口、放回桌上，重複做；水瓶偶爾轉開、轉緊瓶蓋'),
    ('Talking', '聊天：邊講話邊自然地比手勢（描述今天做了什麼）'),
    ('Reaching', '整理桌面：伸手拿書、水瓶等有重量的東西，移動位置再擺回去，手臂可以抬起或往外伸'),
    ('Leaning', '撐桌調整坐姿：用這隻手撐住桌面或椅子扶手，把身體撐起一點、挪一下再坐好，約每 10 秒一次'),
]
DEFAULT_ACTIVITY_SEC = 120.0
DEFAULT_INTER_SEC = 10.0


def _key_reader():
    """non-blocking single-key reader on the Windows console, else None"""
    try:
        import msvcrt  # noqa: PLC0415 (Windows only)
    except ImportError:
        return None

    def read() -> Optional[str]:
        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            return ch.lower() if ch else None
        return None
    return read


def run_block(out_csv: str, activity_sec: float = DEFAULT_ACTIVITY_SEC, inter_sec: float = DEFAULT_INTER_SEC,
              seed: Optional[int] = None, only: Optional[Sequence[str]] = None, quiet: bool = False,
              time_scale: float = 1.0, wait_enter: bool = True, keys=None) -> List[Tuple[int, str, str, str]]:
    for pname, pval in (('activity_sec', activity_sec), ('inter_sec', inter_sec)):
        if not math.isfinite(pval) or pval < 0.0:
            raise ValueError(f'{pname} must be finite and >= 0, got {pval}')
    acts = list(ACTIVITIES)
    if only:
        names = {a for a, _ in ACTIVITIES}
        bad = [o for o in only if o not in names]
        if bad:
            raise ValueError(f'unknown activities {bad}; choose from {sorted(names)}')
        acts = [a for a in ACTIVITIES if a[0] in only]
    if seed is not None:
        random.Random(seed).shuffle(acts)
    rows: List[Tuple[int, str, str, str]] = []

    def emit(segment: str, event: str, target: str) -> int:
        ts = int(round(time.time() * 1000.0))
        if rows and ts < rows[-1][0]:
            ts = rows[-1][0]
        rows.append((ts, segment, event, target))
        return ts

    def flush() -> None:
        d = os.path.dirname(os.path.abspath(out_csv))
        if d:
            os.makedirs(d, exist_ok=True)
        with open(out_csv, 'w', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['unix_ms', 'segment', 'event', 'target'])
            w.writerows(rows)

    def wait(sec: float, poll=None) -> None:
        end = time.time() + sec * time_scale
        while True:
            if poll is not None:
                poll()
            left = end - time.time()
            if left <= 0:
                return
            time.sleep(min(0.05, left))

    def poll_keys() -> None:
        if keys is None:
            return
        k = keys()
        if k == 'm':
            emit('adl', 'marker', 'm')
            if not quiet:
                print('    [marker 已記錄]', flush=True)
        elif k == 'n':
            text = input('    註記內容（Enter 結束）: ').strip().replace(',', ' ')
            emit('adl', 'marker', text or 'n')

    total = len(acts) * activity_sec + max(len(acts) - 1, 0) * inter_sec
    if not quiet:
        print(f'=== 日常活動閒置段（探索性，AMENDMENT_2026-12-17）：{len(acts)} 項 x {activity_sec:.0f} s，'
              f'間隔 {inter_sec:.0f} s，約 {total / 60:.1f} 分鐘 ===')
        print('[SAFE] 唯讀計時器：不連 MCU、不連 TrignoBridge。')
        print('[確認] TrignoBridge 仍在錄 EMG／MCU；assist_ros.py 已關閉、Kinova 解除武裝。')
        if keys is not None:
            print('活動中按  m  記錄異常時間點（打噴嚏、不小心做出手勢、扯到線），按  n  輸入一句註記。')
    if wait_enter and not quiet:
        input('準備好後按 Enter 開始 ... ')
    emit('meta', 'adl_config', f'activity_sec={activity_sec:.2f};inter_sec={inter_sec:.2f};'
         f'seed={seed};order={"|".join(a for a, _ in acts)}')
    emit('adl', 'seg_start', 'adl_block')
    cur = None
    try:
        for i, (name, zh) in enumerate(acts, start=1):
            if i > 1:
                if not quiet:
                    print(f'\n下一項 [{i}/{len(acts)}]：{zh}   （{inter_sec:.0f} s 準備，先停下手上的事）', flush=True)
                wait(inter_sec)
            if not quiet:
                print(f'>>> [{i}/{len(acts)}] 開始：{zh}  ({activity_sec:.0f} s)', flush=True)
            cur = name
            emit('adl', 'adl_on', name)
            wait(activity_sec, poll_keys)
            emit('adl', 'adl_off', name)
            cur = None
            if not quiet:
                print(f'    [{i}/{len(acts)}] {name} 結束', flush=True)
        emit('adl', 'seg_end', 'adl_block')
    except KeyboardInterrupt:
        if cur is not None:
            emit('adl', 'adl_off', f'{cur}_aborted')
        emit('adl', 'seg_end', 'adl_block_aborted')
        flush()
        if not quiet:
            print(f'\n[ABORTED] 已寫出 {len(rows)} 筆到 {out_csv}')
        raise
    flush()
    if not quiet:
        print(f'[DONE] 已寫出 {len(rows)} 筆到 {out_csv}')
    return rows


def run_self_test() -> None:
    import tempfile  # noqa: PLC0415
    for forbidden in ('serial', 'socket'):
        assert forbidden not in sys.modules, f'forbidden transport module loaded: {forbidden}'
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, 'Z99_d2_adl_task.csv')
        rows = run_block(p, activity_sec=0.02, inter_sec=0.01, quiet=True, wait_enter=False)
        with open(p, encoding='utf-8') as f:
            parsed = list(csv.DictReader(f))
        assert [r[0] for r in rows] == sorted(r[0] for r in rows), 'timestamps not monotonic'
        assert parsed[0]['event'] == 'adl_config' and 'order=Typing|Writing' in parsed[0]['target']
        on = [r['target'] for r in parsed if r['event'] == 'adl_on']
        off = [r['target'] for r in parsed if r['event'] == 'adl_off']
        assert on == off == [a for a, _ in ACTIVITIES], (on, off)
        assert all(r['segment'] in ('meta', 'adl') for r in parsed), 'ADL rows must never use segment task'
        assert not any(r['event'] in ('rest_on', 'rest_off', 'cue_on') for r in parsed)
        assert parsed[-1]['event'] == 'seg_end' and parsed[-1]['target'] == 'adl_block'
        # shuffled order is reproducible, subset works
        a = run_block(p, 0.0, 0.0, seed=3, quiet=True, wait_enter=False)
        b = run_block(p, 0.0, 0.0, seed=3, quiet=True, wait_enter=False)
        assert [r[3] for r in a if r[2] == 'adl_on'] == [r[3] for r in b if r[2] == 'adl_on']
        c = run_block(p, 0.0, 0.0, only=['Drinking', 'Talking'], quiet=True, wait_enter=False)
        assert [r[3] for r in c if r[2] == 'adl_on'] == ['Drinking', 'Talking']
        # markers from a scripted key source
        seq = iter(['m', None, None])
        d = run_block(p, 0.05, 0.0, only=['Typing'], quiet=True, wait_enter=False, keys=lambda: next(seq, None))
        assert sum(1 for r in d if r[2] == 'marker') == 1
        # Ctrl+C mid-activity still writes the file with an aborted end
        def boom():
            raise KeyboardInterrupt
        try:
            run_block(p, 1.0, 0.0, only=['Phone'], quiet=True, wait_enter=False, keys=boom)
            raise AssertionError('expected KeyboardInterrupt')
        except KeyboardInterrupt:
            pass
        with open(p, encoding='utf-8') as f:
            tail = list(csv.DictReader(f))[-2:]
        assert tail[0]['target'] == 'Phone_aborted' and tail[1]['target'] == 'adl_block_aborted', tail
        # bad parameters are refused
        bad_calls = (
            ('activity_sec=-1', lambda: run_block(p, activity_sec=-1.0, quiet=True, wait_enter=False)),
            ('inter_sec=nan', lambda: run_block(p, inter_sec=float('nan'), quiet=True, wait_enter=False)),
            ('only=Juggling', lambda: run_block(p, only=['Juggling'], quiet=True, wait_enter=False)),
        )
        for label, call in bad_calls:
            try:
                call()
                raise AssertionError(f'expected ValueError for {label}')
            except ValueError:
                pass
    for forbidden in ('serial', 'socket'):
        assert forbidden not in sys.modules, f'forbidden transport module loaded: {forbidden}'
    print('RUN_ADL_BLOCK ALL OK')


def main() -> None:
    ap = argparse.ArgumentParser(description='Read-only ADL idle block cue timer (exploratory, AMENDMENT_2026-12-17)')
    ap.add_argument('--out', default=None, help='output *_adl_task.csv (e.g. D:\\r21_data\\<ID>\\<ID>_d2_adl_task.csv)')
    ap.add_argument('--activity-sec', type=float, default=DEFAULT_ACTIVITY_SEC, help='seconds per activity (120)')
    ap.add_argument('--inter-sec', type=float, default=DEFAULT_INTER_SEC, help='seconds between activities (10)')
    ap.add_argument('--seed', type=int, default=None, help='shuffle the activity order (default: fixed order, same every day)')
    ap.add_argument('--only', nargs='+', default=None, help='subset, e.g. --only Typing Drinking')
    ap.add_argument('--self-test', action='store_true', help='fast non-interactive self-test')
    a = ap.parse_args()
    if a.self_test:
        run_self_test()
        return
    if not a.out:
        ap.error('--out is required unless --self-test is given')
    run_block(a.out, a.activity_sec, a.inter_sec, a.seed, a.only, keys=_key_reader())


if __name__ == '__main__':
    main()
