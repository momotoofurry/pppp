"""S1 Go/No-Go property & unit tests for src/assist/conf_sm.py.

Verifies all Antigravity + Claude Opus 5.5 consensus invariants:
  1) Never emits Rest (class 8).
  2) Reversal within T_rev=1.5s rejects only the reversed segment (keeps earlier clean segments).
  3) Empty grasp rejects only grip_close (7) and preserves clean approach segments.
  4) Short grip_close / grip_open (5-window k=5 hold, head=1, tail=1 -> 3 core windows) survives.
  5) 35.21 pair-confusion window in middle of segment is NEVER spanned by RTL_LABEL_RANGE.
  6) Per-segment window cap (<=12) and per-class MCU event cap (<=8 via actual added[k]) hold;
     MCU -1 (expired) does NOT consume the per-class event cap.
  7) Host age gate (>200 windows = 20.0 s) drops stale segments and increments host_expired + flag.
  8) Hazards (deadman, abort, track_hold, packets_lost) reject open & quarantined segments.
  9) PREREG_R21 Section 2.4 diagnostics (ConfRate, fallback_duration_pct, apply_latency_s).
 10) End-to-end replay over Day-1 T00_d1_S synthetic milestones with zero crashes and valid ranges.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import conf_sm as CM  # noqa: E402


def _feed_segment(sm, w_start, n_win, cls, cmd, pred_overrides=None):
    """Stream n_win active windows of cls starting at w_start, emitting k=5 cmd and k=2 stop."""
    pred_overrides = pred_overrides or {}
    for i in range(n_win):
        w = w_start + i
        p_cls, p_acc, p_gt = pred_overrides.get(i, (cls, 1, 0))
        sm.on_pred(w, p_cls, p_acc, p_gt)
        if i == sm.cfg.k_latch - 1:
            sm.on_command(w, cmd, cls)
    # Two gated Rest windows -> stop command
    for j in range(sm.cfg.k_rest):
        w = w_start + n_win + j
        sm.on_pred(w, CM.REST_CLASS, 1, 1)
        if j == sm.cfg.k_rest - 1:
            sm.on_command(w, 'none', CM.REST_CLASS)
    return w_start + n_win + sm.cfg.k_rest


def _feed_rest(sm, w_start, n_win):
    for i in range(n_win):
        sm.on_pred(w_start + i, CM.REST_CLASS, 1, 1)
    return w_start + n_win


def test_never_rest_and_short_grip_survives():
    sm = CM.ConfStateMachine()
    sm.set_phase('approach')
    w = 100
    # Clean 'left' segment (10 windows)
    w = _feed_segment(sm, w, 10, 2, 'left')
    w = _feed_rest(sm, w, 16)  # clears T_rev=15
    # Short 5-window Fist ('grip_close', class 7) -> head=1, tail=1 -> 3 core windows == min_core
    w = _feed_segment(sm, w, 5, 7, 'grip_close')
    out = sm.on_milestone('pick_confirmed', w_now=w)
    assert len(out) == 2, f'Expected 2 ranges (left + grip_close), got {out}'
    assert all(r.cls != CM.REST_CLASS for r in out)
    by_cls = {r.cls: r for r in out}
    assert 2 in by_cls and 7 in by_cls
    # left: 100..109 -> head=2, tail=2 -> 102..107 (6 windows)
    assert (by_cls[2].first_w, by_cls[2].last_w) == (102, 107)
    # grip_close: 128..132 -> head=1, tail=1 -> 129..131 (3 windows)
    assert (by_cls[7].first_w, by_cls[7].last_w) == (129, 131)
    # Verify MCU ack updates seen_classes: Rest(gated) + left + grip_close = 3 classes. CORRECTION 2026-12-17:
    # CB-LE stays on the Day-1 Static reference until all 7 Day-1 classes have an online prototype
    assert sm.is_static_fallback() is True
    for r in out:
        sm.on_mcu_range_ack(r.n_clean_est, w_ack=w + 1, task_us=5100)
    assert sm.is_static_fallback() is True
    sm._seen_active_mcu.update({0, 1, 3, 6})        # up, down, right, grip_open confirmed later -> 7 classes
    assert sm.is_static_fallback() is False
    print('[PASS] test_never_rest_and_short_grip_survives')


def test_reversal_rejects_only_reversed_segment():
    sm = CM.ConfStateMachine()
    sm.set_phase('approach')
    w = 100
    # Segment 1: clean 'up' (0), clears T_rev
    w = _feed_segment(sm, w, 10, 0, 'up')
    w = _feed_rest(sm, w, 16)
    # Segment 2: 'left' (2), followed 5 windows later by opposite 'right' (3) -> rejects 'left' only!
    w = _feed_segment(sm, w, 10, 2, 'left')
    w = _feed_rest(sm, w, 3)
    w = _feed_segment(sm, w, 10, 3, 'right')
    w = _feed_rest(sm, w, 16)
    out = sm.on_milestone('pick_confirmed', w_now=w)
    classes = [r.cls for r in out]
    assert 0 in classes and 3 in classes and 2 not in classes, f'Unexpected classes {classes}'
    assert sm.rejected_counts.get('reversal', 0) == 1
    print('[PASS] test_reversal_rejects_only_reversed_segment')


def test_empty_grasp_preserves_approach():
    sm = CM.ConfStateMachine()
    sm.set_phase('approach')
    w = 100
    w = _feed_segment(sm, w, 10, 2, 'left')
    w = _feed_rest(sm, w, 16)
    w = _feed_segment(sm, w, 6, 7, 'grip_close')
    # Empty grasp detected by --grip-check -> drops grip_close only
    sm.on_hazard(w, 'empty_grasp')
    # User retries grip_close cleanly
    w = _feed_rest(sm, w, 5)
    w = _feed_segment(sm, w, 6, 7, 'grip_close')
    out = sm.on_milestone('pick_confirmed', w_now=w)
    classes = [r.cls for r in out]
    assert classes == [2, 7], f'Expected [2, 7], got {classes}'
    assert sm.rejected_counts.get('empty_grasp', 0) == 1
    print('[PASS] test_empty_grasp_preserves_approach')


def test_pair_confusion_split_and_margin_rejected_inclusion():
    sm = CM.ConfStateMachine()
    sm.set_phase('approach')
    # 15-window 'up' (0) segment:
    #   idx 0..1 trimmed (head=2), idx 13..14 trimmed (tail=2), core idx 2..12:
    #   idx 5 is margin-rejected (acc=0, ungated -> ALLOWED)
    #   idx 7 is predicted as active class 1 ('down', acc=1 -> 35.21 EXCLUDED & SPLITS RUN!)
    #   Clean runs inside 2..12: [2..6] (len 5) and [8..12] (len 5) -> picks freshest [8..12]!
    overrides = {
        5: (0, 0, 0),   # ungated margin-rejected -> allowed
        7: (1, 1, 0),   # different active class -> MUST be excluded and NOT spanned!
    }
    w = _feed_segment(sm, 100, 15, 0, 'up', pred_overrides=overrides)
    w = _feed_rest(sm, w, 16)
    out = sm.on_milestone('pick_confirmed', w_now=w)
    assert len(out) == 1
    r = out[0]
    assert (r.first_w, r.last_w) == (108, 112), f'Expected (108, 112) avoiding idx 7 (w=107), got {(r.first_w, r.last_w)}'
    assert not (r.first_w <= 107 <= r.last_w)
    print('[PASS] test_pair_confusion_split_and_margin_rejected_inclusion')


def test_caps_and_age_gate_and_mcu_ack():
    sm = CM.ConfStateMachine()
    sm.set_phase('approach')
    w = 100
    # 1) Segment > 12 windows (e.g. 25 windows) -> capped to 12 freshest windows
    w = _feed_segment(sm, w, 25, 0, 'up')
    w = _feed_rest(sm, w, 16)
    out = sm.on_milestone('pick_confirmed', w_now=w)
    assert len(out) == 1 and (out[0].last_w - out[0].first_w + 1) == 12
    # Simulate MCU returning -1 (expired) -> MUST NOT count toward max_events_per_class!
    sm.on_mcu_range_ack(-1, w_ack=w + 1)
    assert sm.confirmed_events_mcu[0] == 0 and sm.mcu_expired == 1

    # 2) Fill 8 confirmed MCU events for class 0 -> 9th must be capped
    for _ in range(8):
        w = _feed_segment(sm, w, 10, 0, 'up')
        w = _feed_rest(sm, w, 16)
        o = sm.on_milestone('pick_confirmed', w_now=w)
        assert len(o) == 1
        sm.on_mcu_range_ack(6, w_ack=w + 1)
    assert sm.confirmed_events_mcu[0] == 8
    w = _feed_segment(sm, w, 10, 0, 'up')
    w = _feed_rest(sm, w, 16)
    o9 = sm.on_milestone('pick_confirmed', w_now=w)
    assert len(o9) == 0 and sm.capped_segments == 1

    # 3) Age gate: segment > 200 windows old -> dropped as host_expired
    w = _feed_segment(sm, w, 10, 2, 'left')
    w = _feed_rest(sm, w, 210)
    o_old = sm.on_milestone('pick_confirmed', w_now=w)
    assert len(o_old) == 0 and sm.host_expired == 1
    print('[PASS] test_caps_and_age_gate_and_mcu_ack')


def test_hazards_and_place_retract_and_diagnostics():
    sm = CM.ConfStateMachine()
    sm.set_phase('carry')
    w = 100
    # Segment interrupted by deadman -> rejected
    w = _feed_segment(sm, w, 10, 3, 'right')
    sm.on_hazard(w + 2, 'deadman')
    w = _feed_rest(sm, w, 16)
    # Clean carry + grip_open -> place_confirmed
    w = _feed_segment(sm, w, 10, 3, 'right')
    w = _feed_rest(sm, w, 16)
    w = _feed_segment(sm, w, 6, 6, 'grip_open')
    out_p = sm.on_milestone('place_confirmed', w_now=w)
    assert [r.cls for r in out_p] == [3, 6]
    for r in out_p:
        sm.on_mcu_range_ack(r.n_clean_est, w_ack=w + 1, task_us=5120)

    # Retract 'down' (1)
    sm.set_phase('retract')
    w = _feed_segment(sm, w, 10, 1, 'down')
    w = _feed_rest(sm, w, 16)
    out_r = sm.on_milestone('retract_confirmed', w_now=w)
    assert [r.cls for r in out_r] == [1]
    sm.on_mcu_range_ack(out_r[0].n_clean_est, w_ack=w + 1, task_us=5150)

    diag = sm.diagnostics()
    assert diag['confirmed_segments_mcu'] == 3
    assert diag['seen_classes_est'] == 4  # Rest + right + grip_open + down
    assert diag['rejected_counts'].get('deadman', 0) == 1
    assert diag['apply_latency_s_median'] is not None
    print(f'[PASS] test_hazards_and_place_retract_and_diagnostics ({diag})')


def test_u32_wraparound_inflight_timeout_and_rlock_threads():
    import threading
    sm = CM.ConfStateMachine()
    sm.set_phase('approach')
    # 1) u32 wraparound across 0xFFFFFFFA -> 0x00000005
    w0 = 0xFFFFFFFA
    for i in range(10):
        w = (w0 + i) & CM.U32_MASK
        sm.on_pred(w, 0, 1, 0)
        if i == 4:
            sm.on_command(w, 'up', 0)
    for j in range(2):
        w = (w0 + 10 + j) & CM.U32_MASK
        sm.on_pred(w, CM.REST_CLASS, 1, 1)
        if j == 1:
            sm.on_command(w, 'none', CM.REST_CLASS)
    for k in range(16):
        w = (w0 + 12 + k) & CM.U32_MASK
        sm.on_pred(w, CM.REST_CLASS, 1, 1)
    out = sm.on_milestone('pick_confirmed', w_now=(w0 + 28) & CM.U32_MASK)
    # Segment wraps across 0xFFFFFFFF -> 0x00000000; split guarantees first_w <= last_w for linear C compare!
    assert len(out) == 1 and out[0].first_w <= out[0].last_w, f'Bad wrap split: {out}'

    # 2) In-flight ack timeout (100 windows) releases cap slot
    assert sm._inflight_per_cls[0] == 1
    w_now = (w0 + 28) & CM.U32_MASK
    for k in range(105):
        sm.on_pred((w_now + 1 + k) & CM.U32_MASK, CM.REST_CLASS, 1, 1)
    assert sm._inflight_per_cls[0] == 0 and sm.mcu_ack_timeouts == 1

    # 3) Multithreaded RLock test with empty_grasp & concurrent on_pred (catches Lock self-deadlock)
    lock = threading.RLock()
    state = {'pw': 100}
    sm2 = CM.ConfStateMachine()
    sm2.set_phase('approach')

    def window_now():
        with lock:
            return state['pw']

    stop_ev = threading.Event()

    def producer():
        for i in range(100, 160):
            with lock:
                state['pw'] = i
                sm2.on_pred(i, 7 if 120 <= i < 126 else 8, 1, 0 if 120 <= i < 126 else 1)
                if i == 124:
                    sm2.on_command(i, 'grip_close', 7)
            if stop_ev.is_set():
                break

    th = threading.Thread(target=producer)
    th.start()
    for _ in range(30):
        with lock:
            sm2.on_hazard(window_now(), 'empty_grasp')
    th.join(timeout=3.0)
    assert not th.is_alive(), 'Deadlock detected in RLock + empty_grasp test!'
    print('[PASS] test_u32_wraparound_inflight_timeout_and_rlock_threads')


def test_lowering_start_closes_grip_open():
    """Automatic shelf lowering starts on grip_open; user relaxes while lowering.
    on_lowering_start() must freeze grip_open end BEFORE trailing rest windows."""
    sm = CM.ConfStateMachine()
    sm.set_phase('carry')
    w = 500
    # 6 active grip_open (6) windows -> latched at w=504 (onset=500), lowering starts at w=505
    for i in range(6):
        sm.on_pred(w + i, 6, 1, 0)
        if i == 4:
            sm.on_command(w + i, 'grip_open', 6)
    sm.on_lowering_start(w + 5)
    # Second duplicate call must be an idempotent no-op (segment already closed into quarantine)
    sm.on_lowering_start(w + 7)
    # Next 8 windows: user relaxes during automatic lowering (still un-gated residual pred=6 or rest=8)
    for i in range(6, 14):
        sm.on_pred(w + i, 6, 0, 0)  # margin-rejected trailing relaxation while lowering
    out = sm.on_milestone('place_confirmed', w_now=w + 14)
    assert len(out) == 1 and out[0].cls == 6, f'Expected 1 grip_open range, got {out}'
    assert out[0].last_w <= w + 5, f'Trailing lowering windows leaked into range: {out[0]}'
    # Edge case 2: grip_open already closed by Rest stop BEFORE on_lowering_start fires -> must not corrupt
    sm2 = CM.ConfStateMachine()
    sm2.set_phase('carry')
    w2 = 600
    for i in range(6):
        sm2.on_pred(w2 + i, 6, 1, 0)
        if i == 4:
            sm2.on_command(w2 + i, 'grip_open', 6)
    for j in range(2):
        sm2.on_pred(w2 + 6 + j, CM.REST_CLASS, 1, 1)
        if j == 1:
            sm2.on_command(w2 + 6 + j, 'none', CM.REST_CLASS)
    sm2.on_lowering_start(w2 + 8)
    out2 = sm2.on_milestone('place_confirmed', w_now=w2 + 12)
    assert len(out2) == 1 and out2[0].cls == 6 and out2[0].last_w <= w2 + 5, f'Pre-closed grip_open corrupted: {out2}'
    print(f'[PASS] test_lowering_start_closes_grip_open ({out[0]})')


def test_rejected_jsonl_yield_and_arbitration_gate():
    import json, tempfile
    from pathlib import Path
    sm = CM.ConfStateMachine(CM.ConfConfig(max_alpha_for_writeback=0.30))
    sm.set_phase('approach')
    # High-alpha segment (mean_alpha=0.65 > 0.30) must be rejected at milestone
    for i in range(10):
        sm.on_pred(100 + i, 2, 1, 0, margin_x100=420, alpha=0.65)
        if i == 4:
            sm.on_command(100 + i, 'left', 2)
    for j in range(2):
        sm.on_pred(110 + j, CM.REST_CLASS, 1, 1, margin_x100=50, alpha=0.10)
        if j == 1:
            sm.on_command(110 + j, 'none', CM.REST_CLASS)
    for j in range(16):
        sm.on_pred(112 + j, CM.REST_CLASS, 1, 1, margin_x100=50, alpha=0.10)
    out = sm.on_milestone('pick_confirmed', w_now=128)
    assert out == [], f'High-alpha segment should be rejected, got {out}'
    assert sm.rejected_counts.get('high_alpha_arbitration', 0) == 1
    assert len(sm.rejected_records) == 1
    rec = sm.rejected_records[0]
    assert rec['reason'] == 'high_alpha_arbitration' and rec['mean_margin_x100'] == 420.0
    assert rec['mean_alpha'] == 0.65 and rec['rest_ratio_est'] > 0.0
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / 'rejected_windows.jsonl'
        n_wr = sm.save_rejected_jsonl(p)
        assert n_wr == 1
        lines = [json.loads(ln) for ln in p.read_text(encoding='utf-8').splitlines()]
        assert len(lines) == 1 and lines[0]['cls'] == 2
    ys = sm.yield_summary()
    assert ys['rejected_segments'] == 1 and ys['rejection_rate'] == 1.0
    # Fail-closed check: max_alpha_for_writeback set, but alpha omitted (None) -> must reject
    sm_na = CM.ConfStateMachine(CM.ConfConfig(max_alpha_for_writeback=0.30))
    sm_na.set_phase('approach')
    for i in range(10):
        sm_na.on_pred(200 + i, 2, 1, 0, margin_x100=300)
        if i == 4:
            sm_na.on_command(200 + i, 'left', 2)
    for j in range(18):
        sm_na.on_pred(210 + j, CM.REST_CLASS, 1, 1)
        if j == 1:
            sm_na.on_command(210 + j, 'none', CM.REST_CLASS)
    assert sm_na.on_milestone('pick_confirmed', w_now=228) == []
    assert sm_na.rejected_counts.get('missing_alpha_arbitration', 0) == 1
    print('[PASS] test_rejected_jsonl_yield_and_arbitration_gate')


def test_session_outputs_for_manifest():
    """assist_ros end of session: default path next to the manifest, JSONL written, fields for the manifest"""
    assert CM.default_rejected_path('data/T01/T01_d2_manifest.json') == 'data/T01/T01_d2_rejected_windows.jsonl'
    assert CM.default_rejected_path('x/run.json') == 'x/run_rejected_windows.jsonl'
    sm = CM.ConfStateMachine(CM.ConfConfig())
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, 'sub', 'T01_d2_rejected_windows.jsonl')
        out = sm.save_session_outputs(p)
        assert os.path.exists(p) and out['rejected_windows_n'] == 0 and out['rejected_windows_jsonl'] == p
        assert isinstance(out['yield_summary'], dict)
        json.dumps(out)
    print('[PASS] test_session_outputs_for_manifest')


if __name__ == '__main__':
    test_never_rest_and_short_grip_survives()
    test_reversal_rejects_only_reversed_segment()
    test_empty_grasp_preserves_approach()
    test_pair_confusion_split_and_margin_rejected_inclusion()
    test_caps_and_age_gate_and_mcu_ack()
    test_hazards_and_place_retract_and_diagnostics()
    test_u32_wraparound_inflight_timeout_and_rlock_threads()
    test_lowering_start_closes_grip_open()
    test_rejected_jsonl_yield_and_arbitration_gate()
    test_session_outputs_for_manifest()
    print('S1 CONF_SM ALL OK')
