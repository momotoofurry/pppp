"""Segment-level Confirmed Robot Hindsight (Conf) State Machine for PREREG_R21 (CB-LE-Conf).

Pure, deterministic, zero-I/O state machine implementing the Antigravity + Claude Opus 5.5
consensus design (locked before multi-subject data collection):

  1. Strict MCU window-ID timebase: every range [first_w, last_w] comes directly from
     board PK_PRED / PK_COMMAND monotonic window numbers (never PC wall clock or arm kinematics).
  2. Segment-level confirmation + milestone dispatch:
       - An active command segment becomes a clean candidate once T_rev (1.5 s = 15 windows)
         elapses after segment end with zero opposite-direction reversal, abort, track_hold,
         deadman, or packet-loss hazard.
       - Candidates are dispatched at robot task milestones:
           * 'pick_confirmed'    (non-empty grasp verified by --grip-check): flushes approach + grip_close
           * 'place_confirmed'   (valid shelf put-down): flushes carry + grip_open
           * 'retract_confirmed' (clean return to travel plane m==1): flushes retract down
       - An empty grasp drops only grip_close (7); clean approach segments are preserved.
  3. Anti-poisoning & 35.21 pair-confusion safeguards:
       - Active S7 classes only: {0, 1, 2, 3, 6, 7}. NEVER emits Rest (8), which rt_lda.c
         updates automatically on gated Rest windows.
       - Inside a clean segment, trims boundary transitions (dirs: head=2, tail=2; grips: head=1, tail=1),
         keeps only ungated windows predicted as cls OR margin-rejected (accepted==0), and strictly
         excludes any window predicted as a different active class Y != cls. Splits on excluded windows
         so RTL_LABEL_RANGE never spans across a pair-confusion window.
       - Minimum core length min_core = 3 (frozen empirically on Day-1 T00_d1_S/T00_d1_G only:
         100% survival [91/91] on HandOpen/Fist).
       - Per-segment cap <= 12 windows AND per-class event cap <= 8 confirmed events tracked via
         actual MCU RTL_EV_RANGE added[k] acknowledgements (keeps ldacal pooled covariance balanced).
       - Max window age at dispatch <= 200 windows (20.0 s, leaving 5.6 s margin inside RTL_HIST=256);
         older candidates are dropped and logged as 'expired' (session flagged if > 20%).
  4. PREREG_R21 Section 2.4 live diagnostics:
       ConfRate, expired rate, confirmation apply latency (s), and Static fallback duration (%).
"""
import json
import math
import os
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import statistics
from typing import Dict, List, Optional, Set, Tuple

ACTIVE_CLASSES: Tuple[int, ...] = (0, 1, 2, 3, 6, 7)
DIR_CLASSES: Set[int] = {0, 1, 2, 3}
GRIP_CLASSES: Set[int] = {6, 7}
REST_CLASS: int = 8

CMD_TO_CLS: Dict[str, int] = {
    'up': 0, 'down': 1, 'left': 2, 'right': 3,
    'grip_open': 6, 'grip_close': 7, 'rest': 8, 'none': 8,
}
CLS_TO_CMD: Dict[int, str] = {
    0: 'up', 1: 'down', 2: 'left', 3: 'right', 6: 'grip_open', 7: 'grip_close', 8: 'rest',
}
OPPOSITE_CLS: Dict[int, int] = {0: 1, 1: 0, 2: 3, 3: 2}


U32_MASK: int = 0xFFFFFFFF


def u32_diff(a: int, b: int) -> int:
    """Wrap-safe unsigned 32-bit modular difference (a - b) mod 2^32."""
    return (int(a) - int(b)) & U32_MASK


@dataclass(frozen=True)
class ConfConfig:
    k_latch: int = 5                 # S7 active command latch windows
    k_rest: int = 2                  # S7 stop (Rest) latch windows
    t_rev_win: int = 15              # 1.5 s reversal/hazard quarantine after segment end
    dir_head_trim: int = 2           # trim first 2 windows of direction segments
    dir_tail_trim: int = 2           # trim last 2 windows of direction segments
    grip_head_trim: int = 1          # trim first 1 window of grip segments
    grip_tail_trim: int = 1          # trim last 1 window of grip segments
    min_core: int = 3                # frozen from Day-1 T00_d1_S/T00_d1_G (100% grip survival)
    max_seg_windows: int = 12        # per-segment window cap
    max_events_per_class: int = 8    # per-class confirmed event cap (tracked via MCU added[k])
    max_age_windows: int = 200       # 20.0 s host age gate (5.6 s margin inside RTL_HIST=256)
    inflight_timeout_win: int = 100  # 10.0 s timeout to release un-acked in-flight cap slots
    expired_flag_thr: float = 0.20   # flag session if expired rate > 20%
    cble_min_seen: int = 7           # all 7 Day-1 S7 classes (cb_le.c day1_mask, CORRECTION 2026-12-17)
    step_s: float = 0.1              # 100 ms window step
    pred_hist_max: int = 800         # local PK_PRED lookup ring
    max_alpha_for_writeback: Optional[float] = None  # optional arbitration-aware gate (None = disabled)


@dataclass
class _Segment:
    seg_id: int
    cls: int
    w_start: int
    w_end: Optional[int] = None
    phase_tag: str = 'approach'      # 'approach' | 'carry' | 'retract' | 'grip_close' | 'grip_open'
    state: str = 'open'              # 'open' | 'quarantine' | 'candidate' | 'sent' | 'rejected' | 'expired' | 'capped'
    reject_reason: str = ''
    w_sent: Optional[int] = None


@dataclass(frozen=True)
class RangeCommand:
    first_w: int
    last_w: int
    cls: int
    seg_id: int
    n_clean_est: int
    age_win: int
    milestone: str


def default_rejected_path(manifest_path: str) -> str:
    """<x>_manifest.json -> <x>_rejected_windows.jsonl (same folder; any other name: <stem>_rejected_windows.jsonl)"""
    stem = manifest_path[:-len('_manifest.json')] if manifest_path.endswith('_manifest.json') else os.path.splitext(manifest_path)[0]
    return stem + '_rejected_windows.jsonl'


class ConfStateMachine:
    """Deterministic segment-level hindsight confirmation & anti-poisoning state machine."""

    def __init__(self, cfg: Optional[ConfConfig] = None):
        self.cfg = cfg or ConfConfig()
        self._preds: Dict[int, Tuple[int, int, int]] = {}     # w -> (cls, accepted, gated)
        self._pred_margins: Dict[int, int] = {}               # w -> margin_x100
        self._pred_alphas: Dict[int, float] = {}              # w -> optional arbitration alpha
        self._pred_order: deque = deque()
        self._cur_w: Optional[int] = None
        self._next_seg_id: int = 1
        self._open_seg: Optional[_Segment] = None
        self._quarantine: List[_Segment] = []
        self._candidates: List[_Segment] = []
        self._inflight: deque = deque()                       # (RangeCommand, seg_w_end)

        # Current task phase context (updated by robot side, e.g. assist_ros / closed_loop_fw)
        self._phase: str = 'approach'                         # 'approach' | 'carry' | 'retract'

        # MCU-verified accounting (strictly updated by on_mcu_range_ack)
        self.confirmed_events_mcu: Dict[int, int] = {c: 0 for c in ACTIVE_CLASSES}
        self.confirmed_windows_mcu: Dict[int, int] = {c: 0 for c in ACTIVE_CLASSES}
        self._inflight_per_cls: Dict[int, int] = {c: 0 for c in ACTIVE_CLASSES}
        self._seen_active_mcu: Set[int] = set()
        self._rest_seen_mcu: bool = False

        # PREREG_R21 Section 2.4 diagnostics counters
        self.total_run_windows: int = 0
        self._rest_run_windows: int = 0
        self.fallback_windows: int = 0
        self.total_active_segments: int = 0
        self.candidate_segments: int = 0
        self.sent_ranges: int = 0
        self.confirmed_segments_mcu: int = 0
        self.host_expired: int = 0
        self.mcu_expired: int = 0
        self.mcu_errors: int = 0
        self.mcu_ack_timeouts: int = 0
        self.rejected_counts: Dict[str, int] = {}
        self.rejected_records: List[Dict[str, object]] = []
        self.capped_segments: int = 0
        self.apply_latencies_s: List[float] = []
        self.task_us_list: List[int] = []

    def set_phase(self, phase: str) -> None:
        """Set high-level task phase ('approach', 'carry', 'retract') for milestone bucketing."""
        if phase in ('approach', 'carry', 'retract'):
            self._phase = phase

    def is_static_fallback(self) -> bool:
        seen = len(self._seen_active_mcu) + (1 if self._rest_seen_mcu else 0)
        return seen < self.cfg.cble_min_seen

    def _seg_window_stats(self, seg: _Segment) -> Tuple[int, Optional[float], Optional[float]]:
        w_e = seg.w_end if seg.w_end is not None else (self._cur_w if self._cur_w is not None else seg.w_start)
        span = u32_diff(w_e, seg.w_start) + 1
        if span > (1 << 30):
            span = 1
        n_scan = min(span, self.cfg.pred_hist_max)
        margins: List[int] = []
        alphas: List[float] = []
        for offset in range(n_scan):
            ww = (seg.w_start + offset) & U32_MASK
            if ww in self._pred_margins:
                margins.append(self._pred_margins[ww])
            if ww in self._pred_alphas:
                alphas.append(self._pred_alphas[ww])
        mean_m = (sum(margins) / len(margins)) if margins else None
        mean_a = (sum(alphas) / len(alphas)) if alphas else None
        return span, mean_m, mean_a

    def _record_reject(self, seg: _Segment, reason: str, milestone: str = '') -> None:
        seg.state = 'rejected'
        seg.reject_reason = reason
        self.rejected_counts[reason] = self.rejected_counts.get(reason, 0) + 1
        n_win, mean_m, mean_a = self._seg_window_stats(seg)
        self.rejected_records.append({
            'seg_id': seg.seg_id,
            'w_start': seg.w_start,
            'w_end': seg.w_end,
            'cls': seg.cls,
            'reason': reason,
            'phase': seg.phase_tag,
            'milestone': milestone,
            'n_windows': n_win,
            'mean_margin_x100': round(mean_m, 2) if mean_m is not None else None,
            'mean_alpha': round(mean_a, 4) if mean_a is not None else None,
            'rest_ratio_est': round(self._rest_run_windows / max(1, self.total_run_windows), 4),
        })

    def _expire_stale_inflight(self, cur_w: int) -> None:
        while self._inflight:
            rc, _seg_w_end, w_sent = self._inflight[0]
            if u32_diff(cur_w, w_sent) >= self.cfg.inflight_timeout_win:
                self._inflight.popleft()
                self._inflight_per_cls[rc.cls] = max(0, self._inflight_per_cls[rc.cls] - 1)
                self.mcu_ack_timeouts += 1
            else:
                break

    def _mature_quarantine(self, cur_w: int) -> None:
        self._expire_stale_inflight(cur_w)
        still = []
        for seg in self._quarantine:
            if seg.state != 'quarantine':
                continue
            if seg.w_end is not None and u32_diff(cur_w, seg.w_end) >= self.cfg.t_rev_win:
                seg.state = 'candidate'
                self.candidate_segments += 1
                self._candidates.append(seg)
            else:
                still.append(seg)
        self._quarantine = still

    def on_pred(self, w: int, cls: int, accepted: int, gated: int, margin_x100: int = 0, alpha: Optional[float] = None) -> None:
        """Feed every board PK_PRED (100 ms window) while in RUN mode."""
        self._cur_w = w
        self.total_run_windows += 1
        if gated or int(cls) == REST_CLASS:
            self._rest_run_windows += 1
        if gated:
            self._rest_seen_mcu = True
        if self.is_static_fallback():
            self.fallback_windows += 1

        if w not in self._preds:
            self._pred_order.append(w)
        self._preds[w] = (int(cls), int(accepted), int(gated))
        self._pred_margins[w] = int(margin_x100)
        if alpha is not None:
            self._pred_alphas[w] = float(alpha)
        while len(self._pred_order) > self.cfg.pred_hist_max:
            old_w = self._pred_order.popleft()
            self._preds.pop(old_w, None)
            self._pred_margins.pop(old_w, None)
            self._pred_alphas.pop(old_w, None)

        self._mature_quarantine(w)

    def _close_open_segment(self, w_end: int) -> Optional[_Segment]:
        seg = self._open_seg
        if seg is None:
            return None
        self._open_seg = None
        w_e = int(w_end) & U32_MASK
        # Clamp only if w_end < w_start in modular u32 arithmetic (diff > 2^31)
        seg.w_end = seg.w_start if u32_diff(w_e, seg.w_start) > (1 << 31) else w_e
        seg.state = 'quarantine'
        self._quarantine.append(seg)
        return seg

    def on_command(self, w: int, cmd: str, cls: Optional[int] = None) -> None:
        """Feed every board PK_COMMAND (active command or Rest stop event)."""
        self._cur_w = w
        c = CMD_TO_CLS.get(cmd, REST_CLASS) if cls is None else int(cls)

        if c == REST_CLASS:
            # Stop established at w (k_rest consecutive Rest windows -> last active was w - k_rest)
            if self._open_seg is not None:
                self._close_open_segment((w - self.cfg.k_rest) & U32_MASK)
            self._mature_quarantine(w)
            return

        if c not in ACTIVE_CLASSES:
            return

        # New active command established at w (k_latch consecutive windows -> started at w - k_latch + 1)
        w_onset = (w - (self.cfg.k_latch - 1)) & U32_MASK

        # Close any currently open segment just before new onset
        if self._open_seg is not None:
            self._close_open_segment((w_onset - 1) & U32_MASK)

        # Check reversal against quarantine segments (opposite direction within T_rev of seg.w_end)
        opp = OPPOSITE_CLS.get(c)
        if opp is not None:
            kept = []
            for seg in self._quarantine:
                if seg.cls == opp and seg.w_end is not None and u32_diff(w_onset, seg.w_end) <= self.cfg.t_rev_win:
                    self._record_reject(seg, 'reversal')
                else:
                    kept.append(seg)
            self._quarantine = kept

        # Open new active segment
        if c == 7:
            ptag = 'grip_close'
        elif c == 6:
            ptag = 'grip_open'
        else:
            ptag = self._phase
        seg = _Segment(seg_id=self._next_seg_id, cls=c, w_start=w_onset, phase_tag=ptag)
        self._next_seg_id += 1
        self.total_active_segments += 1
        self._open_seg = seg

    def on_hazard(self, w: Optional[int], reason: str) -> None:
        """Feed safety/control hazard: 'abort', 'track_hold', 'deadman', 'packets_lost', 'empty_grasp', 'estop'."""
        cur_w = self._cur_w if w is None else int(w)
        if reason == 'empty_grasp':
            # Drop only grip_close (7); preserve clean approach direction segments
            if self._open_seg is not None and self._open_seg.cls == 7:
                self._record_reject(self._open_seg, 'empty_grasp')
                self._open_seg = None
            kept_q = []
            for seg in self._quarantine:
                if seg.cls == 7:
                    self._record_reject(seg, 'empty_grasp')
                else:
                    kept_q.append(seg)
            self._quarantine = kept_q
            kept_c = []
            for seg in self._candidates:
                if seg.cls == 7:
                    self._record_reject(seg, 'empty_grasp')
                else:
                    kept_c.append(seg)
            self._candidates = kept_c
            return

        # General hazard rejects open segment and any segment still within T_rev quarantine
        if self._open_seg is not None:
            self._record_reject(self._open_seg, reason)
            self._open_seg = None
        kept = []
        for seg in self._quarantine:
            if cur_w is None or seg.w_end is None or u32_diff(cur_w, seg.w_end) <= self.cfg.t_rev_win:
                self._record_reject(seg, reason)
            else:
                kept.append(seg)
        self._quarantine = kept

    def _extract_clean_range(self, seg: _Segment, cur_w: int, milestone: str) -> Optional[RangeCommand]:
        """Apply trims, anti-35.21 contiguous-run filter, caps, and 20 s age gate."""
        if seg.cls == REST_CLASS or seg.cls not in ACTIVE_CLASSES:
            self._record_reject(seg, 'non_active')
            return None
        if seg.w_end is None:
            self._record_reject(seg, 'unclosed')
            return None

        # Optional arbitration-aware writeback gate (fail-closed: prevents high-alpha or missing-alpha poisoning)
        if self.cfg.max_alpha_for_writeback is not None:
            _, _, mean_a = self._seg_window_stats(seg)
            if mean_a is None or math.isnan(mean_a):
                self._record_reject(seg, 'missing_alpha_arbitration', milestone=milestone)
                return None
            if mean_a > self.cfg.max_alpha_for_writeback:
                self._record_reject(seg, 'high_alpha_arbitration', milestone=milestone)
                return None

        # Per-class confirmed event cap (MCU-verified + in-flight)
        if (self.confirmed_events_mcu[seg.cls] + self._inflight_per_cls[seg.cls]) >= self.cfg.max_events_per_class:
            seg.state = 'capped'
            self.capped_segments += 1
            return None

        head = self.cfg.grip_head_trim if seg.cls in GRIP_CLASSES else self.cfg.dir_head_trim
        tail = self.cfg.grip_tail_trim if seg.cls in GRIP_CLASSES else self.cfg.dir_tail_trim
        seg_len = u32_diff(seg.w_end, seg.w_start) + 1
        core_span = seg_len - head - tail
        if core_span < self.cfg.min_core:
            self._record_reject(seg, 'short_trim')
            return None
        w0 = (seg.w_start + head) & U32_MASK

        # Build contiguous clean runs: ungated AND (pred == seg.cls OR margin-rejected accepted == 0).
        # Splitting on any excluded window (different active class Y != cls or gated) ensures
        # RTL_LABEL_RANGE(first, last, cls) NEVER spans across a 35.21 pair-confusion window.
        # Also break at u32 wrap boundary because rt_lda.c compares w < first || w > last linearly.
        runs: List[Tuple[int, int, int]] = []  # (first_w, last_w, length)
        run_s: Optional[int] = None
        run_e: Optional[int] = None
        run_len = 0
        for off in range(core_span):
            w = (w0 + off) & U32_MASK
            if run_e is not None and w < run_e:
                # u32 wrap boundary: split so first_w <= last_w holds for firmware linear compare
                runs.append((run_s, run_e, run_len))
                run_s = run_e = None
                run_len = 0
            p = self._preds.get(w)
            if p is None:
                if run_s is not None and run_e is not None:
                    runs.append((run_s, run_e, run_len))
                    run_s = run_e = None
                    run_len = 0
                continue
            p_cls, p_acc, p_gated = p
            ok = (p_gated == 0) and (p_cls == seg.cls or p_acc == 0)
            if ok:
                if run_s is None:
                    run_s = run_e = w
                    run_len = 1
                else:
                    run_e = w
                    run_len += 1
            else:
                if run_s is not None and run_e is not None:
                    runs.append((run_s, run_e, run_len))
                    run_s = run_e = None
                    run_len = 0
        if run_s is not None and run_e is not None:
            runs.append((run_s, run_e, run_len))

        valid_runs = [(a, b, ln) for (a, b, ln) in runs if ln >= self.cfg.min_core]
        if not valid_runs:
            self._record_reject(seg, 'pair_confusion_or_gated')
            return None

        # Choose longest contiguous clean run (tie-break: smallest age -> freshest in RTL_HIST)
        best_a, best_b, best_ln = max(valid_runs, key=lambda item: (item[2], -u32_diff(cur_w, item[1])))

        # Per-segment window cap (take freshest tail of best_a..best_b to maximize RTL_HIST margin)
        if best_ln > self.cfg.max_seg_windows:
            best_a = (best_b - self.cfg.max_seg_windows + 1) & U32_MASK
            best_ln = self.cfg.max_seg_windows

        # Wrap-safe age gate: oldest window must be <= max_age_windows (200 = 20.0 s) old
        age = u32_diff(cur_w, best_a)
        if age > self.cfg.max_age_windows:
            seg.state = 'expired'
            self.host_expired += 1
            return None

        seg.state = 'sent'
        seg.w_sent = cur_w
        return RangeCommand(
            first_w=best_a, last_w=best_b, cls=seg.cls, seg_id=seg.seg_id,
            n_clean_est=best_ln, age_win=age, milestone=milestone,
        )

    def on_lowering_start(self, w: Optional[int] = None) -> None:
        """Close open grip_open (6) segment when automatic shelf lowering starts so trailing rest windows are excluded."""
        cur_w = self._cur_w if w is None else int(w)
        if cur_w is None:
            return
        if self._open_seg is not None and self._open_seg.cls == 6:
            self._close_open_segment(cur_w)

    def on_milestone(self, milestone: str, w_now: Optional[int] = None, is_undo: bool = False) -> List[RangeCommand]:
        """Dispatch eligible clean candidates at a robot task milestone.

        milestones:
          - 'pick_confirmed'    : verified non-empty grasp -> flushes 'approach' + 'grip_close'
          - 'place_confirmed'   : valid shelf put-down -> flushes 'carry' + 'grip_open' (skipped if is_undo)
          - 'retract_confirmed' : clean return to travel plane -> flushes 'retract' ('down')
        """
        cur_w = self._cur_w if w_now is None else int(w_now)
        if cur_w is None:
            return []
        self._cur_w = cur_w
        self._mature_quarantine(cur_w)

        if milestone == 'place_confirmed' and is_undo:
            # Conservative undo guard: discard carry + grip_open candidates from undone placement
            kept = []
            for seg in self._candidates:
                if seg.phase_tag in ('carry', 'grip_open'):
                    self._record_reject(seg, 'undo')
                else:
                    kept.append(seg)
            self._candidates = kept
            return []

        if milestone == 'pick_confirmed':
            allowed_tags = {'approach', 'grip_close'}
            # A verified non-empty grasp directly confirms the triggering grip_close segment
            if self._open_seg is not None and self._open_seg.cls == 7:
                self._close_open_segment(cur_w)
            promoted = []
            for seg in self._quarantine:
                if seg.cls == 7 and seg.state == 'quarantine':
                    seg.state = 'candidate'
                    self.candidate_segments += 1
                    self._candidates.append(seg)
                else:
                    promoted.append(seg)
            self._quarantine = promoted
        elif milestone == 'place_confirmed':
            allowed_tags = {'carry', 'grip_open'}
            # A verified shelf put-down directly confirms the triggering grip_open segment
            if self._open_seg is not None and self._open_seg.cls == 6:
                self._close_open_segment(cur_w)
            promoted = []
            for seg in self._quarantine:
                if seg.cls == 6 and seg.state == 'quarantine':
                    seg.state = 'candidate'
                    self.candidate_segments += 1
                    self._candidates.append(seg)
                else:
                    promoted.append(seg)
            self._quarantine = promoted
        elif milestone == 'retract_confirmed':
            allowed_tags = {'retract'}
        else:
            return []

        emitted: List[RangeCommand] = []
        remaining: List[_Segment] = []
        for seg in self._candidates:
            if seg.phase_tag not in allowed_tags:
                remaining.append(seg)
                continue
            rc = self._extract_clean_range(seg, cur_w, milestone)
            if rc is not None:
                emitted.append(rc)
                self._inflight.append((rc, seg.w_end if seg.w_end is not None else cur_w, cur_w))
                self._inflight_per_cls[rc.cls] += 1
                self.sent_ranges += 1
        self._candidates = remaining
        return emitted

    def on_mcu_range_ack(self, added_val: int, w_ack: Optional[int] = None, task_us: Optional[int] = None) -> None:
        """Consume MCU RTL_EV_RANGE status (FIFO) to update verified per-class caps & diagnostics."""
        if task_us is not None:
            self.task_us_list.append(int(task_us))
        if not self._inflight:
            return
        rc, seg_w_end, _w_sent = self._inflight.popleft()
        self._inflight_per_cls[rc.cls] = max(0, self._inflight_per_cls[rc.cls] - 1)
        if added_val > 0:
            self.confirmed_events_mcu[rc.cls] += 1
            self.confirmed_windows_mcu[rc.cls] += int(added_val)
            self.confirmed_segments_mcu += 1
            self._seen_active_mcu.add(rc.cls)
            ack_w = self._cur_w if w_ack is None else int(w_ack)
            if ack_w is not None:
                self.apply_latencies_s.append(u32_diff(ack_w, seg_w_end) * self.cfg.step_s)
        elif added_val == -1:
            self.mcu_expired += 1
        else:
            self.mcu_errors += 1

    def save_session_outputs(self, rejected_path: object) -> Dict[str, object]:
        """End of a live session: write rejected_windows.jsonl and return the manifest fields (PREREG_GATE3 2.2 item 6)."""
        n = self.save_rejected_jsonl(rejected_path)
        return {'rejected_windows_jsonl': str(rejected_path), 'rejected_windows_n': n,
                'yield_summary': self.yield_summary()}

    def save_rejected_jsonl(self, path: object) -> int:
        """Write all rejected segment records to JSONL for poisoning-condition analysis."""
        out_path = Path(str(path))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open('w', encoding='utf-8') as f:
            for rec in self.rejected_records:
                f.write(json.dumps(rec, sort_keys=True) + '\n')
        return len(self.rejected_records)

    def yield_summary(self) -> Dict[str, object]:
        """Return per-class confirmed yield and rejection rate for Gate-3 dose-response & safety reporting."""
        n_rej = len(self.rejected_records)
        n_conf = self.confirmed_segments_mcu
        return {
            'confirmed_events_mcu': dict(self.confirmed_events_mcu),
            'confirmed_windows_mcu': dict(self.confirmed_windows_mcu),
            'confirmed_windows_total': sum(self.confirmed_windows_mcu.values()),
            'confirmed_segments_mcu': n_conf,
            'rejected_segments': n_rej,
            'rejection_rate': round(n_rej / max(1, n_conf + n_rej), 4),
            'rejected_counts': dict(self.rejected_counts),
        }

    def reset_trial(self) -> None:
        """Clear unconfirmed segments between trials while preserving session MCU totals."""
        self._open_seg = None
        self._quarantine.clear()
        self._candidates.clear()
        self._phase = 'approach'

    def diagnostics(self) -> Dict[str, object]:
        """PREREG_R21 Section 2.4 required live diagnostics summary."""
        total_exp = self.host_expired + self.mcu_expired
        exp_rate = total_exp / max(1, self.candidate_segments)
        conf_rate = self.confirmed_segments_mcu / max(1, self.total_active_segments)
        fb_pct = 100.0 * self.fallback_windows / max(1, self.total_run_windows)
        seen_total = len(self._seen_active_mcu) + (1 if self._rest_seen_mcu else 0)
        return {
            'total_run_windows': self.total_run_windows,
            'total_active_segments': self.total_active_segments,
            'candidate_segments': self.candidate_segments,
            'sent_ranges': self.sent_ranges,
            'confirmed_segments_mcu': self.confirmed_segments_mcu,
            'conf_rate': round(conf_rate, 4),
            'host_expired': self.host_expired,
            'mcu_expired': self.mcu_expired,
            'expired_rate': round(exp_rate, 4),
            'expired_flagged': exp_rate > self.cfg.expired_flag_thr,
            'mcu_errors': self.mcu_errors,
            'mcu_ack_timeouts': self.mcu_ack_timeouts,
            'capped_segments': self.capped_segments,
            'rejected_counts': dict(self.rejected_counts),
            'confirmed_events_mcu': dict(self.confirmed_events_mcu),
            'confirmed_windows_mcu': dict(self.confirmed_windows_mcu),
            'seen_classes_est': seen_total,
            'fallback_windows': self.fallback_windows,
            'fallback_duration_pct': round(fb_pct, 2),
            'apply_latency_s_median': round(statistics.median(self.apply_latencies_s), 3) if self.apply_latencies_s else None,
            'apply_latency_s_max': round(max(self.apply_latencies_s), 3) if self.apply_latencies_s else None,
            'task_us_median': round(statistics.median(self.task_us_list), 1) if self.task_us_list else None,
        }
