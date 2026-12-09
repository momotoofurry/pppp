"""Two-mode control for continuous pick-and-place with 4 wrist directions (report 35.63, 2026-11-19).

The user's design (2026-11-18): mode 1 = free control, mode 2 = W approaches / S backs out; switch to 2 when a target
is confirmed, back to 1 after backing out; plus a manual switch. Collision and placement rules were added after
discussing what happens on a real arm.

Commands every 100 ms: 'up' 'down' 'left' 'right' (W S A D) or None (rest / relaxed: the arm stops), plus toggle()
for the manual switch (E key here; on the EMG side a wrist co-contraction detected by amplitude, not built yet).

MODE 1 (free): W / S / A / D move up / down / left / right IN THE TRAVEL PLANE x = X_TRAVEL, 2 cm in front of the
  shallowest shelf front (shelves have different depths: moving sideways at the depth of a deeper shelf would sweep
  into a shallower one; found by modes_test.py). With an empty hand the assist bends the path (y, z only) toward the
  likely object inside its zone (assist.py blend + zone). Depth is only ever changed in mode 2.
  Stopping (relax) in front of an object (y-z within LOCK_ALIGN of its pre-grasp point, empty hand) -> MODE 2 'pick'.
  Stopping in front of a shelf while holding an object (object over the shelf width, its bottom from 2 cm below to
  10 cm above the shelf top: real stops are not precise) -> MODE 2 'place'; W first lifts the object to 1 cm above the
  top if it is lower, then goes in.
MODE 2 (depth): W = forward, S = back; A / D do nothing inside a shelf, and in front of it switch back to mode 1.
  'pick':  W goes to the locked object (corrects y, z on the way); relax 1 s at it = grasp (stays in mode 2, 'out').
           S backs out; at / behind the pre-grasp point -> mode 1 (that object is not re-locked until the tool moved).
  'place': W goes straight in (keeps y, z) up to 3 cm before the shelf's back edge; relax 1 s = put down IF the spot is
           valid: object centre >= EDGE from the shelf edges and >= GAP + diameter from other objects on that shelf.
           The arm then lowers the object onto the shelf top by itself and opens ('out'). An invalid spot gives a
           reason (too close to an edge / to object k) and nothing happens.
  'out':   after a grasp or a put-down, inside the shelf: S backs out (W lifts a held object at most 2 cm); back at
           the travel plane -> mode 1.
  Every mode-2 phase returns to mode 1 only at the travel plane (S); A / D and toggle() are refused elsewhere.
  'free':  entered with toggle() anywhere: W / S move forward / back freely.
toggle(): mode 1 -> 2 ('free' unless a pick / place lock applies); mode 2 -> 1 only when not inside a shelf.
Safety: inside a shelf or within SLOW_ZONE in front of it the speed is halved. Rest always stops.
"""
import numpy as np

import assist as A

V_MAX, DT = A.V_MAX, A.DT
PRE = A.PRE
LOCK_ALIGN = 0.05
CONFIRM_STEPS = A.CONFIRM_STEPS
GRASP_TOL = A.GRASP_TOL
OBJ_R, OBJ_H = 0.03, 0.10          # objects: cylinders, radius / height (m)
SHELF_HX, SHELF_HY = 0.10, 0.08    # shelf board half sizes in x / y (board 20 x 16 cm, 2 cm thick)
EDGE, GAP = 0.03, 0.02             # put-down: centre this far from the edges; this much free space to other objects
SLOW_ZONE, SLOW = 0.05, 0.5
LIFT_IN = 0.02                     # max lift of a held object while still inside a shelf
# mode-1 steering (35.67, from the literature):
#   rule 'mix'  - the assist heads along the probability- and zone-weighted mean of the directions to the candidate
#                 objects, m = sum_g P(g) zone_g unit(pre_g - x) (y, z); its share a = LEVEL * ramp(|m|, MIX_ON, MIX_FULL).
#                 One likely object: as before. Two likely objects in a similar direction: help along what they share.
#                 Two in opposite directions: m cancels, no help (cf. hindsight optimization, Javdani et al. 2018;
#                 confidence-scaled blending, Dragan & Srinivasa 2013).
#   rule 'lead' - 35.63: blend toward the single most likely object.
#   Exit (both rules): if for MISMATCH_STEPS steps in a row the command fits none of the candidate objects (cos below
#   MISMATCH_COS to each) or opposes the assist direction, the assist switches off until the user relaxes (cf. the
#   confidence-aware shared autonomy of Zurek et al. 2021: input matching no known goal).
#   'mix' never pushes against the command (the opposing part of its direction is dropped), and each object's pull
#   fades out within ARRIVE of its pre-grasp point (modes_test.py: at an object, W was cancelled by the pull back).
MIX_ON, MIX_FULL = 0.3, 0.8
# 35.86: explicit gripper commands (S7 Fist = close, HandOpen = open), only where they mean something: Fist at the
# locked object in mode 2 'pick' (within GRASP_TOL) grasps at once, HandOpen inside the shelf in 'place' puts down
# (same spot check as the relax); anywhere else they are a stop and are counted as refused. The 1 s relax still works.
GRIPS = ('grip_close', 'grip_open')
# 35.86: goal prior (speech / LLM): an object or shelf whose prior is below PRIOR_LOW is locked only after the user
# stays stopped CONFIRM_STEPS in front of it (a deliberate choice overrides the prior); the others lock at once
PRIOR_LOW = 0.2
# 35.88: lock dwell by context: an object (shelf) whose pre-grasp point (centre) has another one within NEAR_LOCK in
# y-z is crowded; there a stop locks only after CONFIRM_STEPS (35.87: the dwell removed most wrong locks in a crowded
# scene but cost 2-4 s per trial when applied everywhere)
NEAR_LOCK = 0.10
# 35.89: shelf locking while carrying (lock_rule). 35.88: 85-95 % of the wrong locks were shelves passed on the way
# (an L-shaped path: the user stops at the corner). 'room': only shelves with a free spot for the held object are
# candidates (cf. feasible goal sets); 'intent': a shelf locks at once only when it is the most likely one from the
# carry motion (same recursive goal scores as the objects, Jain & Argall 2020; Javdani et al. 2018) with P >= P_LOCK
# (0.8: passing a shelf on the way to the next one in line splits P about evenly), else only after a 1 s stop. SHELF_AIM: height above the shelf top the user lines the object up at.
SHELF_AIM = OBJ_H / 2 + 0.04
ARRIVE = 0.02
MISMATCH_STEPS, MISMATCH_COS = 10, -0.2
# Dual-rate semantic-neuromotor shared autonomy (C2: LLM conflict override + uncertainty-aware blending)
PRIOR_DECAY_RATE = 0.48             # confidence-gated semantic trust decay per conflicting step
PRIOR_RECOVER_RATE = 0.10           # mild trust recovery when agreeing before override latch
PRIOR_OVERRIDE_THR = 0.25           # tau <= this latches semantic prior as overridden (uniform)
CONF_GLIDE_MIN = 0.55               # min frontend sEMG confidence to permit ux_v3 predictive glide-in


def temper_prior(prior, tau):
    """Exact log-prior tempering: tau=1 -> raw semantic prior; tau<=PRIOR_OVERRIDE_THR -> None (uniform/overridden)."""
    if prior is None:
        return None
    p = np.asarray(prior, dtype=float).reshape(-1)
    if len(p) == 0 or not np.isfinite(p).all() or p.sum() <= 0:
        return None
    if tau <= PRIOR_OVERRIDE_THR:
        return None
    p = np.clip(p / p.sum(), 1e-6, 1.0)
    e = np.power(p, float(np.clip(tau, 0.0, 1.0)))
    return e / e.sum()


def conf_scale(own, margin_x100, s_min=0.4, m_full=10.0, other=False):
    """35.94: speed factor from the decoder's confidence in the latched command: the newest 100 ms window's accepted
    top class is that command (own) and its LDA margin (board PK_PRED, x100) -> s_min + (1 - s_min) * clip(margin /
    m_full); a window of another class (the decoder is already leaving the command, before the k-window latch
    follows) -> s_min. 35.94: on recorded EMG the margin told right from wrong motion with AUC 0.83; 52 % of the wrong
    steps had a newest window of another class."""
    if m_full <= 0:                     # 35.94b 'switch': slow only when the newest window is accepted for another class
        return s_min if other else 1.0
    if not own:
        return s_min
    return s_min + (1.0 - s_min) * float(np.clip(margin_x100 / 100.0 / m_full, 0.0, 1.0))


def unit(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else np.zeros_like(v)


class ImuClutch:
    """Relative-zero forearm IMU clutch (no magnetometer needed): snapshots (pitch, yaw) on clutch rising edge
    and outputs a proportional 360-deg direction vector u_vec = (0, u_y, u_z) in the Mode-1 travel plane."""
    def __init__(self, deadzone_deg=6.0, full_deg=25.0):
        self.deadzone_deg = float(deadzone_deg)
        self.full_deg = float(full_deg)
        self.active = False
        self.p0 = 0.0
        self.y0 = 0.0
        self.dp = 0.0
        self.dy = 0.0

    def reset(self):
        self.active = False
        self.dp = self.dy = 0.0

    def update(self, clutch_on, pitch_deg, yaw_deg):
        """Returns (u_vec (3,) with ||u_vec|| in [0, 1], dp_deg)."""
        if not clutch_on:
            self.active = False
            self.dp = self.dy = 0.0
            return np.zeros(3, dtype=float), 0.0
        if not self.active:
            self.active = True
            self.p0 = float(pitch_deg)
            self.y0 = float(yaw_deg)
        dp = float(pitch_deg) - self.p0
        dy = (float(yaw_deg) - self.y0 + 180.0) % 360.0 - 180.0
        self.dp, self.dy = dp, dy
        ang = float(np.hypot(dy, dp))
        if ang <= self.deadzone_deg:
            return np.zeros(3, dtype=float), dp
        mag = float(np.clip((ang - self.deadzone_deg) / max(self.full_deg - self.deadzone_deg, 1e-3), 0.0, 1.0))
        return np.array([0.0, (dy / ang) * mag, (dp / ang) * mag], dtype=float), dp


class ModeAssist:
    def __init__(self, objects, shelves, level=0.6, zone=0.12, rule='mix', grip_cmds=False, lock_dwell='none',
                 lock_rule='none', ux_v2=False, ux_v3=False, dual_rate=False):
        """objects: (n, 3) object centres; shelves: (m, 3) centres of the shelf tops; rule: 'mix' | 'lead' (mode-1
        steering, see MIX_ON); grip_cmds: explicit gripper commands (35.86, see GRIPS);
        dual_rate: enable conflict-driven LLM prior override + frontend sEMG uncertainty coupling (C2)."""
        self.grip_cmds = grip_cmds
        self.lock_dwell = lock_dwell                # 35.88: 'none' | 'context' | 'place' | 'all'
        self.lock_rule = lock_rule                  # 35.89: 'none' | 'room' | 'intent' (shelves while carrying)
        self.ss = np.zeros(len(shelves))            # 35.89: shelf goal scores while carrying
        self.n_no_room = 0                          # 35.89: stops at a full shelf (refused locks)
        self.conf = 1.0                             # 35.94c: weight of this step's command in the goal scores
        self.speed_scale = 1.0                      # proportional speed factor (0.25..1.0, default 1.0)
        self.n_grip_ok = self.n_grip_refused = 0
        self.dual_rate = bool(dual_rate)
        self.ux_v3 = bool(ux_v3)
        self.ux_v2 = bool(ux_v2) or self.ux_v3
        self.prior_tau_obj = 1.0                    # live semantic trust in object LLM prior [0..1]
        self.prior_tau_shelf = 1.0                  # live semantic trust in shelf LLM prior [0..1]
        self.prior_overridden_obj = False
        self.prior_overridden_shelf = False
        self._conflict_start_obj = None
        self._conflict_start_shelf = None
        self.override_latency_obj = None            # steps (0.1 s) from first conflict to override latch
        self.override_latency_shelf = None
        self.n_override_obj = 0
        self.n_override_shelf = 0
        self._step_i = 0
        self._last_obj_prior_ref = None
        self._last_shelf_prior_ref = None
        self.place_y = None
        self._v_prev = np.zeros(3)
        self._blend_n = 0
        self._auto_switched = False
        self._glide_cmd = None                      # command held at the instant ux_v3 auto-glided into Mode 2
        self._glide_grace = 0                       # steps remaining to ignore stale carried-over _glide_cmd
        self._prev_cmd = None                       # 35.86: a held Fist / HandOpen counts once
        self.shelf_prior = None                     # 35.86: prior over the shelves (None: off); objects: self.base.prior
        self.base = A.Assist(objects, mode='blend', level=level, zone=zone)   # steering assist (mode 1, empty hand)
        self.rule, self.level = rule, level
        self.assist_off = False                     # switched off by mismatching input until the next relax
        self.mis_n = 0
        self.a_last, self.dir_last = 0.0, np.zeros(3)   # last assist share / direction (hints, tests)
        self.n_off = 0                              # how often the assist was switched off (tests)
        self.switches = 0                           # mode changes (1 <-> 2), for the experiment log
        self.wait_release = False                   # after a switch made while W / S was held: no motion until a relax
        self.obj = self.base.obj                    # shared array: positions update in place
        self.shelves = np.asarray(shelves, float)
        self.m = 1
        self.phase = None                           # mode 2: 'pick' | 'place' | 'out' | 'free'
        self.goal = None                            # pick: target object
        self.held = None                            # object in the gripper
        self.shelf = None                           # place: shelf index
        self.rest_n = 0
        self.armed = True
        self.block = None                           # object not to re-lock until the tool moved away
        self.block_shelf = None                     # (shelf, y, z) not to re-lock until the tool moved away (35.68)
        self.last_put = None                        # object put down in this 'out' phase (blocked on return, 35.68)
        self.lowering = None                        # (shelf top + half height) while putting down
        self.released = None                        # object just put down (the open gripper is still around it)
        self.msg = ''                               # last refusal / reason (for the hints)
        self.lift_from = None
        self.x_travel = float(min(sh[0] for sh in self.shelves) - SHELF_HX - 0.02)

    # ------------------------------------------------------------------ geometry
    def at_travel(self, x):
        return x[0] <= self.x_travel + 0.005
    def front(self, k):
        return self.shelves[k][0] - SHELF_HX

    def shelf_of(self, x):
        """index of the shelf whose width (y) and height band the tool is in, or None"""
        for k, sh in enumerate(self.shelves):
            if abs(x[1] - sh[1]) < SHELF_HY + 0.04 and sh[2] - 0.03 < x[2] < sh[2] + 0.17:
                return k
        return None

    def inside(self, x):
        k = self.shelf_of(x)
        return k is not None and x[0] > self.front(k) + 0.01

    def near_shelf(self, x):
        k = self.shelf_of(x)
        return k is not None and x[0] > self.front(k) - SLOW_ZONE

    def z_max_in(self, k):
        """highest centre of a held object going into shelf k: its top 1 cm under the board (2 cm thick) of any
        shelf above k in the same lane (modes_sim, 35.67: a stop high in the place band hit the board above)"""
        sh = self.shelves[k]
        z = np.inf
        for j, o in enumerate(self.shelves):
            if j != k and o[2] > sh[2] and abs(o[1] - sh[1]) < 2 * SHELF_HY and abs(o[0] - sh[0]) < 2 * SHELF_HX:
                z = min(z, o[2] - 0.02 - OBJ_H / 2 - 0.01)
        return z

    def has_room(self, k):
        """35.89: is there a spot on shelf k where the held object may be put down (spot_ok over the shelf)"""
        sh = self.shelves[k]
        # 1 mm inside the edge limit: exactly on it, rounding made spot_ok refuse (Gazebo rehearsal 35.89: a shelf
        # with one object in the middle came out full although its corners fit another one)
        for dy in np.linspace(-(SHELF_HY - EDGE - 0.001), SHELF_HY - EDGE - 0.001, 9):
            for dx in np.linspace(-(SHELF_HX - EDGE - 0.001), SHELF_HX - EDGE - 0.001, 5):
                if self.spot_ok(np.array([sh[0] + dx, sh[1] + dy, sh[2] + OBJ_H / 2]), k)[0]:
                    return True
        return False

    def best_spot(self, k, y_pref):
        """UX v2: nearest valid put-down spot (x, y) on shelf k to user's y_pref, maximizing clearance."""
        sh = self.shelves[k]
        best = None
        best_cost = 1e9
        for dy in np.linspace(-(SHELF_HY - EDGE - 0.006), SHELF_HY - EDGE - 0.006, 11):
            for dx in np.linspace(-(SHELF_HX - EDGE - 0.006), SHELF_HX - EDGE - 0.006, 5):
                cand = np.array([sh[0] + dx, sh[1] + dy, sh[2] + OBJ_H / 2])
                if self.spot_ok(cand, k)[0]:
                    # Prefer closest to user's current y, gently prefer middle depth dx ~ 0
                    cost = abs(cand[1] - y_pref) + 0.15 * abs(dx)
                    if cost < best_cost:
                        best_cost = cost
                        best = cand
        return best

    def _sync_priors(self):
        """Detect newly assigned raw object/shelf priors (direct attribute set or set_prior) and reset semantic trust."""
        po = getattr(self.base, 'prior', None)
        if po is not self._last_obj_prior_ref:
            self._last_obj_prior_ref = po
            self.prior_tau_obj = 1.0
            self.prior_overridden_obj = False
            self._conflict_start_obj = None
            self.override_latency_obj = None
        ps = self.shelf_prior
        if ps is not self._last_shelf_prior_ref:
            self._last_shelf_prior_ref = ps
            self.prior_tau_shelf = 1.0
            self.prior_overridden_shelf = False
            self._conflict_start_shelf = None
            self.override_latency_shelf = None

    def set_prior(self, obj=None, shelf=None):
        """Set fresh semantic priors from the slow LLM loop and restore semantic trust."""
        if obj is not None:
            self.base.prior = np.asarray(obj, dtype=float)
            self._last_obj_prior_ref = self.base.prior
            self.prior_tau_obj = 1.0
            self.prior_overridden_obj = False
            self._conflict_start_obj = None
            self.override_latency_obj = None
        if shelf is not None:
            self.shelf_prior = np.asarray(shelf, dtype=float)
            self._last_shelf_prior_ref = self.shelf_prior
            self.prior_tau_shelf = 1.0
            self.prior_overridden_shelf = False
            self._conflict_start_shelf = None
            self.override_latency_shelf = None

    def _eff_obj_prior(self):
        self._sync_priors()
        raw = getattr(self.base, 'prior', None)
        if not self.dual_rate:
            return raw
        return temper_prior(raw, self.prior_tau_obj)

    def _eff_shelf_prior(self):
        self._sync_priors()
        raw = self.shelf_prior
        if not self.dual_rate:
            return raw
        return temper_prior(raw, self.prior_tau_shelf)

    def _semantic_top_set(self, raw, valid_idx):
        """Indices of candidates in the semantic prior's top support (>= 50% of max valid prior)."""
        if raw is None or len(valid_idx) < 2:
            return []
        p = np.asarray(raw, dtype=float).reshape(-1)
        if len(p) <= max(valid_idx) or not np.isfinite(p[valid_idx]).all():
            return []
        pv = p[valid_idx]
        s = float(pv.sum())
        if s <= 0:
            return []
        pv = pv / s
        mx = float(pv.max())
        if mx <= (1.0 / len(valid_idx)) + 0.05:
            return []
        sem = [int(valid_idx[i]) for i, val in enumerate(pv) if val >= 0.5 * mx]
        return sem if 0 < len(sem) < len(valid_idx) else []

    def _update_prior_trust(self, kind, u, x):
        """Confidence-gated semantic trust decay when fast sEMG conflicts with the slow LLM prior."""
        if not self.dual_rate:
            return
        self._sync_priors()
        if kind == 'obj':
            raw = getattr(self.base, 'prior', None)
            if raw is None or self.prior_overridden_obj:
                return
            valid = [g for g in range(len(self.obj)) if not self._on_hold(g)]
            targets = self.obj + PRE
            tau = self.prior_tau_obj
            start = self._conflict_start_obj
        else:
            raw = self.shelf_prior
            if raw is None or self.prior_overridden_shelf:
                return
            valid = [k for k in range(len(self.shelves)) if self.has_room(k)]
            targets = self.shelves + np.array([0.0, 0.0, SHELF_AIM])
            tau = self.prior_tau_shelf
            start = self._conflict_start_shelf
        sem = self._semantic_top_set(raw, valid)
        if not sem:
            return
        alt = [i for i in valid if i not in sem]
        dv = targets[:, 1:] - x[1:]
        dn = np.linalg.norm(dv, axis=1)
        dots = {i: float(u[1:] @ (dv[i] / max(float(dn[i]), ARRIVE))) for i in valid}
        rho_sem = max(dots[i] for i in sem)
        rho_alt = max(dots[i] for i in alt)
        # Avoid false decay when already aligned on top of a semantic candidate unless pushing directly away
        if min(float(dn[i]) for i in sem) < 0.035 and rho_sem >= -0.2:
            return
        c = float(np.clip(self.conf, 0.0, 1.0))
        conflict = (rho_sem < -0.15) or (rho_alt - rho_sem > 0.35 and rho_sem < 0.45)
        if conflict:
            if start is None:
                start = self._step_i
            psi = float(np.clip(max(0.35 - rho_sem, rho_alt - rho_sem), 0.0, 1.25))
            tau = max(0.0, tau - PRIOR_DECAY_RATE * c * psi)
            if tau <= PRIOR_OVERRIDE_THR:
                tau = 0.0
                lat = self._step_i - start + 1
                if kind == 'obj':
                    self.prior_tau_obj, self.prior_overridden_obj = 0.0, True
                    self._conflict_start_obj, self.override_latency_obj = start, lat
                    self.n_override_obj += 1
                    for g in sem:
                        self.base.s[g] = min(self.base.s[g], 0.0)
                else:
                    self.prior_tau_shelf, self.prior_overridden_shelf = 0.0, True
                    self._conflict_start_shelf, self.override_latency_shelf = start, lat
                    self.n_override_shelf += 1
                    for k in sem:
                        self.ss[k] = min(self.ss[k], 0.0)
                return
        elif rho_sem > 0.60 and c >= 0.50:
            tau = min(1.0, tau + PRIOR_RECOVER_RATE * c)
        if kind == 'obj':
            self.prior_tau_obj, self._conflict_start_obj = tau, start
        else:
            self.prior_tau_shelf, self._conflict_start_shelf = tau, start

    def shelf_probs(self):
        """35.89: P(shelf) from the carry motion (softmax of the decayed scores), full shelves excluded, x prior"""
        ok = np.array([self.has_room(k) for k in range(len(self.shelves))])
        e = np.where(ok, np.exp(A.BETA * (self.ss - self.ss.max())), 0.0)
        pr = self._eff_shelf_prior()
        if pr is not None:
            e = e * np.asarray(pr, float)
        return e / e.sum() if e.sum() > 0 else e

    def spot_ok(self, x, k):
        """(ok, reason) for putting the held object down with its centre at x on shelf k"""
        sh = self.shelves[k]
        if abs(x[0] - sh[0]) > SHELF_HX - EDGE or abs(x[1] - sh[1]) > SHELF_HY - EDGE:
            return False, '太靠架子邊緣'
        for i, o in enumerate(self.obj):
            if i == self.held:
                continue
            on_shelf = abs(o[2] - (sh[2] + OBJ_H / 2)) < 0.03
            if on_shelf and np.linalg.norm(o[:2] - x[:2]) < 2 * OBJ_R + GAP:
                return False, f'太靠近物體 {i}'
        return True, ''

    # ------------------------------------------------------------------ manual switch
    def toggle(self, x):
        x = np.asarray(x, float)
        if self.lowering is not None:
            return '正在放下，稍等'
        if self.m == 1:
            self._lock(x, manual=True)
            if self.m == 1:
                self.m, self.phase = 2, 'free'
            return f'切到模式 2（{self.phase}）'
        if not self.at_travel(x):
            return '不在前方平面上，不能切回模式 1：先按 S 退回'
        self._to_mode1(x)
        return '切到模式 1'

    def _to_mode1(self, x=None):
        if self.phase == 'pick':
            self.block = self.goal
            if self.dual_rate and self.goal is not None and not self.prior_overridden_obj:
                valid = [g for g in range(len(self.obj)) if not self._on_hold(g)]
                sem = self._semantic_top_set(getattr(self.base, 'prior', None), valid)
                if self.goal in sem:
                    self.prior_tau_obj, self.prior_overridden_obj = 0.0, True
                    self.n_override_obj += 1
                    self.override_latency_obj = (self._step_i - self._conflict_start_obj + 1
                                                 if self._conflict_start_obj is not None else 1)
                    self.base.s[self.goal] = min(self.base.s[self.goal], -1.5)
        if self.phase == 'place' and self.held is not None and self.shelf is not None:
            if self.dual_rate and not self.prior_overridden_shelf:
                valid = [k for k in range(len(self.shelves)) if self.has_room(k)]
                sem = self._semantic_top_set(self.shelf_prior, valid)
                if self.shelf in sem:
                    self.prior_tau_shelf, self.prior_overridden_shelf = 0.0, True
                    self.n_override_shelf += 1
                    self.override_latency_shelf = (self._step_i - self._conflict_start_shelf + 1
                                                   if self._conflict_start_shelf is not None else 1)
                    self.ss[self.shelf] = min(self.ss[self.shelf], -1.5)
        # 35.68: after backing out, the user must relax once (wait_release); relaxing right there must not lock the
        # shelf just left, or the object just put down, again (it looped: lock, S, relax, lock...)
        if x is not None and self.phase in ('out', 'place'):
            k = self.shelf if self.phase == 'place' else self.shelf_of(x)
            if k is not None:
                self.block_shelf = (k, x[1], x[2])
            if self.last_put is not None:
                self.block = self.last_put
            self.last_put = None
        self.m, self.phase, self.goal, self.shelf = 1, None, None, None
        self._glide_cmd, self._glide_grace = None, 0

    def _grip(self, cmd, x):
        """35.86: Fist / HandOpen as gripper commands where they mean something, else a stop (counted as refused)"""
        if (cmd == 'grip_close' and self.m == 2 and self.phase == 'pick' and self.armed and self.goal is not None
                and np.linalg.norm(self.obj[self.goal] - x) < GRASP_TOL):
            self.held, self.phase, self.lift_from, self.rest_n, self.armed = self.goal, 'out', x[2], 0, False
            self.goal = None
            self.n_grip_ok += 1
        elif cmd == 'grip_open' and self.m == 2 and self.phase == 'place' and self.armed and self.inside(x):
            self.rest_n = 0
            ok, why = self.spot_ok(x, self.shelf)
            if ok:
                self.lowering = self.shelves[self.shelf][2] + OBJ_H / 2
                self.n_grip_ok += 1
            else:
                self.msg, self.armed = why, False
                if self._prev_cmd != cmd:
                    self.n_grip_refused += 1
        else:
            if self._prev_cmd != cmd:                   # a held Fist / HandOpen counts once
                self.n_grip_refused += 1
            return self._rest(x)                        # a stop, as a relax (the relax rules still apply)
        return np.zeros(3)

    def _prior_ok(self, prior, k, pts=None, shelf=False):
        """lock k now? 35.86: with a prior, a low-prior target needs a deliberate 1 s stop. 35.88: lock_dwell 'all'
        needs it everywhere, 'context' only where another candidate (pts) is within NEAR_LOCK in y-z"""
        crowded = shelf and self.lock_dwell == 'place'     # 'place': every shelf lock dwells (35.88: most wrong locks)
        if pts is not None and self.lock_dwell in ('context', 'place'):
            d = np.linalg.norm((pts - pts[k])[:, 1:], axis=1)
            d[k] = np.inf
            crowded = crowded or bool((d < NEAR_LOCK).any())
        if prior is not None:
            low_thr = min(PRIOR_LOW, 0.6 / len(prior)) if self.dual_rate else PRIOR_LOW
            need = prior[k] < low_thr and (self.lock_dwell not in ('context', 'place') or crowded)
        else:
            need = self.lock_dwell == 'all' or crowded
        return not need or self.rest_n >= CONFIRM_STEPS

    def _lock(self, x, manual=False):
        """mode 1 -> 2 when stopped in front of an object (empty hand) or a shelf (holding)"""
        if self.held is None:
            pre = self.obj + PRE
            d = np.linalg.norm((pre - x)[:, 1:], axis=1)
            prior = self._eff_obj_prior()
            for g in np.argsort(d):
                if d[g] < LOCK_ALIGN and self.at_travel(x) and g != self.block and not self._on_hold(g):
                    if not self._prior_ok(prior, g, pre):
                        return                          # wait: a longer stop locks it anyway
                    self.m, self.phase, self.goal = 2, 'pick', int(g)
                    return
        else:
            k = self.shelf_of(x)
            if k is not None and self.block_shelf is not None and k == self.block_shelf[0]:
                return
            if k is not None and self.at_travel(x):
                bottom = x[2] - OBJ_H / 2 - self.shelves[k][2]
                if abs(x[1] - self.shelves[k][1]) <= SHELF_HY - EDGE and -0.02 <= bottom <= 0.10:
                    if self.lock_rule in ('room', 'intent') and not self.has_room(k):
                        if self.rest_n == 1:
                            self.n_no_room += 1
                        self.msg = '這個架子沒有空位'
                        return
                    if self.lock_rule == 'intent':
                        P = self.shelf_probs()
                        if P[k] < A.P_LOCK and self.rest_n < CONFIRM_STEPS:
                            return                      # not clearly this shelf: a 1 s stop locks it
                    elif not self._prior_ok(self._eff_shelf_prior(), k, self.shelves, shelf=True):
                        return
                    self.m, self.phase, self.shelf = 2, 'place', k
                    if self.ux_v2:
                        sp = self.best_spot(k, x[1])
                        self.place_y = float(sp[1]) if sp is not None else None
                    return
                if True:
                    self.msg = ('高度不對：物體底部要在架面下 2 公分到架面上 10 公分之間' if not -0.02 <= bottom <= 0.10
                                else '左右要在架子寬度內')

    def _on_hold(self, g):
        return g == self.held

    # ------------------------------------------------------------------ step
    def step(self, cmd, x, u_vec=None):
        self._step_i += 1
        self._sync_priors()
        m0, ph0 = self.m, self.phase
        self._auto_switched = False
        v = self._step(cmd, x, u_vec=u_vec)
        if self.lowering is None and self.speed_scale != 1.0:
            v = v * float(np.clip(self.speed_scale, 0.25, 1.0))
        self._prev_cmd = cmd
        if self.m != m0:
            self.switches += 1
            self.assist_off, self.mis_n = False, 0
            if self.ux_v3:
                self._blend_n = 3
            # 35.68 (user): S backs out, the mode switches to 1 at the travel plane, and the same held S would now mean
            # DOWN and drop the arm at once. In ux_v3, auto-retract and predictive glide-in skip wait_release so motion
            # stays continuous; manual S back-out still protects against accidental downward drop.
            if cmd in ('up', 'down') and not (self.ux_v3 and self._auto_switched):
                self.wait_release = True
        elif self.ux_v3 and self.phase != ph0:
            self._blend_n = 3
        # ux_v3 velocity slew blending during mode/phase transitions (instantaneous on stop, zero lateral inside shelf)
        if self.ux_v3:
            if self._blend_n > 0 and np.linalg.norm(v) > 1e-6:
                v = 0.60 * v + 0.40 * self._v_prev
                if self.inside(np.asarray(x, float)):
                    v[1] = 0.0
                self._blend_n -= 1
            else:
                self._blend_n = 0
            self._v_prev = v.copy()
        return v

    def _step(self, cmd, x, u_vec=None):
        x = np.asarray(x, float)
        # Explicit abort/veto gesture (e.g. WristExt "Stop!"): instant LLM override in Mode 1 or safe back-out in Mode 2
        if cmd == 'abort':
            self._glide_cmd, self._glide_grace = None, 0
            if self.m == 1:
                if self.dual_rate:
                    if self.held is None and getattr(self.base, 'prior', None) is not None and not self.prior_overridden_obj:
                        self.prior_tau_obj, self.prior_overridden_obj = 0.0, True
                        self.n_override_obj += 1
                        self.override_latency_obj = (self._step_i - self._conflict_start_obj + 1
                                                     if self._conflict_start_obj is not None else 1)
                    elif self.held is not None and self.shelf_prior is not None and not self.prior_overridden_shelf:
                        self.prior_tau_shelf, self.prior_overridden_shelf = 0.0, True
                        self.n_override_shelf += 1
                        self.override_latency_shelf = (self._step_i - self._conflict_start_shelf + 1
                                                       if self._conflict_start_shelf is not None else 1)
                self.assist_off = True
                return np.zeros(3)
            # Mode 2: immediate safe back-out / cancel
            cmd = 'down'
            u_vec = None
        if self.wait_release:
            if cmd in A.DIRS and cmd not in ('left', 'right'):
                return np.zeros(3)                      # W / S: hold still until a relax
            self.wait_release = False                   # a relax, or A / D (35.91)
        u_mag = 1.0
        if cmd == 'clutch':
            if u_vec is not None:
                uv = np.asarray(u_vec, float).reshape(3)
                uv[0] = 0.0
                n_uv = float(np.linalg.norm(uv))
                if n_uv > 1e-6:
                    u = uv / n_uv
                    u_mag = float(np.clip(n_uv, 0.25, 1.0))
                else:
                    u = np.zeros(3)
                    u_mag = 0.0
            else:
                u = np.zeros(3)
                u_mag = 0.0
            # In Mode 2 pick/place, holding clutch advances along +X even when IMU is near center (deadzone)
            moving = (u_mag > 0.0) or (self.m == 2 and self.phase in ('pick', 'place'))
        else:
            u = np.array(A.DIRS[cmd], float) if cmd in A.DIRS else np.zeros(3)
            moving = np.linalg.norm(u) > 0
        slow = SLOW if (self.near_shelf(x) or self.inside(x)) else 1.0
        if self.held is not None:
            self.obj[self.held] = x
        if self.released is not None and np.linalg.norm(self.obj[self.released][:2] - x[:2]) > 0.07:
            self.released = None
        if self.block is not None and np.linalg.norm((self.obj[self.block] + PRE - x)[1:]) > 1.5 * LOCK_ALIGN:
            self.block = None
        if self.block_shelf is not None and np.linalg.norm(np.array(self.block_shelf[1:]) - x[1:]) > LOCK_ALIGN:
            self.block_shelf = None
        # automatic lowering after a valid put-down
        if self.lowering is not None:
            if x[2] - self.lowering > 0.002:
                return np.array([0, 0, -min(V_MAX * 0.5, (x[2] - self.lowering) / DT)])
            self.obj[self.held] = [x[0], x[1], self.lowering]
            self.released = self.last_put = self.held
            self.held, self.lowering, self.phase, self.armed = None, None, 'out', False
            self.ss[:] = 0.0
            return np.zeros(3)
        if self.grip_cmds and cmd in GRIPS:
            return self._grip(cmd, x)
        if self.ux_v3 and self.m == 2 and self.phase == 'out':
            # AI auto-retract: smoothly withdraw from shelf back to x_travel without forcing user to hold S
            if self.at_travel(x):
                self._to_mode1(x)
                self._auto_switched = True
                if moving and cmd in ('left', 'right'):
                    pass  # fall through seamlessly into Mode 1 lateral motion on this very step!
                else:
                    return np.zeros(3)
            else:
                if moving and cmd == 'up' and self.held is not None and x[2] - self.lift_from < LIFT_IN:
                    return np.array([0.0, 0.0, V_MAX * slow])
                v_ret = V_MAX * 1.65 * slow
                return np.array([-min(v_ret, (x[0] - self.x_travel) / DT), 0.0, 0.0])
        if not moving:
            self._glide_cmd, self._glide_grace = None, 0
            if cmd == 'clutch' and self.m == 1:
                self.armed = True
                return np.zeros(3)                      # clutch held in IMU deadzone: hold still without premature rest-lock
            return self._rest(x)
        self.rest_n, self.armed = 0, True
        self.msg = ''
        if self.m == 1:
            cruise = 1.0
            conf_k = float(np.clip(self.conf, 0.0, 1.0)) if self.dual_rate else 1.0
            if self.held is None:
                self._update_prior_trust('obj', u, x)
                v = self._steer(cmd, u, x)
                if self.ux_v2 and not self.assist_off:
                    d_min = float(np.min(np.linalg.norm(((self.obj + PRE) - x)[:, 1:], axis=1)))
                    # Smoothly boost speed up to 1.85x in open space (>10 cm from any target), taper to 1.0x near target
                    cruise = 1.0 + 0.85 * conf_k * float(np.clip((d_min - 0.06) / 0.14, 0.0, 1.0))
            else:
                self._update_prior_trust('shelf', u, x)
                # 35.89: shelf goal scores from the carry motion (y, z), as Assist._score does for the objects
                aim = self.shelves + np.array([0.0, 0.0, SHELF_AIM]) - x
                aim[:, 0] = 0.0
                self.ss = A.LAMBDA * self.ss + self.conf * np.array([u @ unit(p) for p in aim])
                if self.ux_v2 and self.level > 0.0:
                    # UX v2 carry_assist: non-fighting 'mix' blend toward feasible shelves' best free spot
                    P_sh = self.shelf_probs()
                    m_vec = np.zeros(3)
                    d_min = 1.0
                    for k_s, p_k in enumerate(P_sh):
                        if p_k < 1e-3:
                            continue
                        sp = self.best_spot(k_s, x[1])
                        ty = sp[1] if sp is not None else self.shelves[k_s][1]
                        tz = self.shelves[k_s][2] + SHELF_AIM
                        dv = np.array([0.0, ty - x[1], tz - x[2]])
                        dn = float(np.linalg.norm(dv))
                        d_min = min(d_min, dn)
                        if dn > ARRIVE:
                            m_vec += p_k * (dv / dn)
                    mn = float(np.linalg.norm(m_vec))
                    if mn > MIX_ON:
                        d_h = m_vec / mn
                        # Drop any component opposing user command u (never fights the user)
                        if float(d_h @ u) < 0.0:
                            d_h = d_h - float(d_h @ u) * u
                            d_h = unit(d_h)
                        a_sh = self.level * float(np.clip((mn - MIX_ON) / (MIX_FULL - MIX_ON), 0.0, 1.0))
                        v = V_MAX * unit((1.0 - a_sh) * u + a_sh * d_h)
                    else:
                        v = V_MAX * u
                    cruise = 1.0 + 0.85 * conf_k * float(np.clip((d_min - 0.06) / 0.14, 0.0, 1.0))
                else:
                    v = V_MAX * u
            v = v * cruise * u_mag
            v[0] = (self.x_travel - x[0]) / DT if abs(self.x_travel - x[0]) > 1e-4 else 0.0   # stay in the plane
            v_out = v * slow
            # ux_v3: seamless predictive glide-in to Mode 2 when high-confidence goal is already aligned in y-z
            glide_conf_ok = (not self.dual_rate) or (self.conf >= CONF_GLIDE_MIN)
            if self.ux_v3 and glide_conf_ok and not self.assist_off and self.at_travel(x):
                if self.held is None:
                    P = self.probs()
                    g = int(np.argmax(P))
                    pre = self.obj + PRE
                    dv_g = (pre[g] - x)[1:]
                    d_yz = float(np.linalg.norm(dv_g))
                    heading_ok = (not self.dual_rate) or d_yz < 0.022 or float(u[1:] @ unit(dv_g)) >= -0.15
                    prior = self._eff_obj_prior()
                    if (P[g] >= 0.72 and d_yz < 0.032 and heading_ok and g != self.block and not self._on_hold(g)
                            and self._prior_ok(prior, g, pre)):
                        self.m, self.phase, self.goal = 2, 'pick', g
                        self._auto_switched = True
                        if self.dual_rate and cmd in ('down', 'left', 'right'):
                            self._glide_cmd, self._glide_grace = cmd, 4
                else:
                    k = self.shelf_of(x)
                    if k is not None and (self.block_shelf is None or k != self.block_shelf[0]):
                        bottom = x[2] - OBJ_H / 2 - self.shelves[k][2]
                        P_sh = self.shelf_probs()
                        sp = self.best_spot(k, x[1])
                        if (sp is not None and P_sh[k] >= 0.65 and -0.02 <= bottom <= 0.10
                                and abs(x[1] - float(sp[1])) < 0.035 and self.has_room(k)):
                            self.m, self.phase, self.shelf = 2, 'place', k
                            self.place_y = float(sp[1])
                            self._auto_switched = True
                            if self.dual_rate and cmd in ('down', 'left', 'right'):
                                self._glide_cmd, self._glide_grace = cmd, 4
            return v_out
        # mode 2
        if self._glide_grace > 0:
            if cmd == self._glide_cmd:
                self._glide_grace -= 1
                return np.zeros(3)                  # wait out human reaction delay on stale glide-in command
            self._glide_cmd, self._glide_grace = None, 0
        ins = self.inside(x)
        if cmd in ('left', 'right'):
            if not self.at_travel(x):
                self.msg = ('在架子裡：A／D 不能動，先按 S 退出' if ins else '先按 S 退回前方平面，A／D 才能動')
                return np.zeros(3)
            self._to_mode1(x)
            return self._step(cmd, x)
        fwd = (cmd == 'up') or (cmd == 'clutch' and (u_vec is None or float(u_vec[2]) >= -0.65))
        if self.phase == 'pick':
            g = self.goal
            if fwd:
                d = self.obj[g] - x
                k = self.shelf_of(self.obj[g])
                front = self.front(k) if k is not None else self.obj[g][0] + PRE[0]
                if self.inside(x):
                    d = np.array([d[0], 0.0, 0.0])        # inside the shelf: straight in only (lined up before)
                elif np.linalg.norm(d[1:]) > 0.002 and x[0] >= front - 0.01:
                    d = np.array([0.0, d[1], d[2]])       # line up first: no sideways move inside the shelf
                return min(V_MAX * slow, np.linalg.norm(d) / DT) * unit(d)
            if self.at_travel(x):
                self._to_mode1(x)
                return np.zeros(3)
            return np.array([-min(V_MAX * slow, (x[0] - self.x_travel) / DT), 0, 0])
        if self.phase == 'place':
            k = self.shelf
            if fwd:
                z_min = self.shelves[k][2] + OBJ_H / 2 + 0.01      # object bottom 1 cm above the top
                if x[2] < z_min - 0.001:
                    return np.array([0, 0, min(V_MAX * slow, (z_min - x[2]) / DT)])   # lift first (before going in)
                z_max = self.z_max_in(k)                           # object top 1 cm under a board above (35.67)
                if x[2] > z_max + 0.001:
                    return np.array([0, 0, -min(V_MAX * slow, (x[2] - z_max) / DT)])  # lower first
                if self.ux_v2 and self.place_y is not None and not self.inside(x):
                    dy = self.place_y - x[1]
                    if abs(dy) > 0.001:
                        return np.array([0, np.sign(dy) * min(V_MAX * slow, abs(dy) / DT), 0])
                lim = self.shelves[k][0] + SHELF_HX - EDGE - 0.002
                for i, o in enumerate(self.obj):
                    if i != self.held and abs(o[2] - x[2]) < OBJ_H and abs(o[1] - x[1]) < 2 * OBJ_R + GAP and o[0] > x[0]:
                        lim = min(lim, o[0] - (2 * OBJ_R + GAP))      # an object in the lane: stop before it
                return np.array([min(V_MAX * slow, max(lim - x[0], 0) / DT), 0, 0])
            if self.at_travel(x):
                self._to_mode1(x)
                return np.zeros(3)
            return np.array([-min(V_MAX * slow, (x[0] - self.x_travel) / DT), 0, 0])
        if self.phase == 'out':
            if fwd:
                if self.held is not None and x[2] - self.lift_from < LIFT_IN:
                    return np.array([0, 0, V_MAX * slow])
                return np.zeros(3)
            if self.at_travel(x):
                self._to_mode1(x)
                return np.zeros(3)
            v_ret = V_MAX * (1.5 if self.ux_v2 else 1.0) * slow
            return np.array([-min(v_ret, (x[0] - self.x_travel) / DT), 0, 0])
        # 'free': forward stops at the front of a shelf in line (going in is for pick / place only)
        if fwd:
            k = self.shelf_of(x)
            lim = self.front(k) - 0.005 if k is not None else np.inf
            return np.array([min(V_MAX * slow, max(lim - x[0], 0) / DT), 0, 0])
        return np.array([-V_MAX * slow, 0, 0])

    def _steer(self, cmd, u, x):
        """mode 1, empty hand: the user's direction blended with the assist's (y, z only; depth stays in the plane)"""
        pre = self.obj + PRE
        P = self.probs()
        zones = np.array([self.base.zone(g, x) for g in range(len(self.obj))])
        D = pre - x
        D[:, 0] = 0.0
        # pull per object: unit direction, fading out within ARRIVE of its pre-grasp point (no jitter on arrival)
        D = np.array([d / max(np.linalg.norm(d), ARRIVE) for d in D])
        if self.rule == 'lead':
            v = self.base.step(cmd, x)                  # 35.63: blend + zone toward the most likely object
            self.base.state = 'steer'
            g = int(np.argmax(P))
            a = self.level * np.clip((P[g] - A.P_ON) / (A.P_FINAL - A.P_ON), 0, 1) * zones[g]
            dirn = D[g]
        else:
            self.base._score(u * self.conf, x)          # 35.94c: a low-confidence command counts less
            P = self.probs()
            w = P * zones
            m = (w[:, None] * D).sum(0)
            a = self.level * float(np.clip((np.linalg.norm(m) - MIX_ON) / (MIX_FULL - MIX_ON), 0, 1))
            dirn = unit(m)
        # exit: the command fits none of the candidates, or opposes where the assist is heading
        w_cand = P * zones
        cand = [g for g in range(len(self.obj)) if w_cand[g] > 0.05]
        if cand:
            fits = any(u @ D[g] > MISMATCH_COS for g in cand)
            against = a > 0 and u @ dirn < -0.5
            self.mis_n = self.mis_n + 1 if (not fits or against) else 0
            if self.mis_n >= MISMATCH_STEPS and not self.assist_off:
                self.assist_off = True
                self.n_off += 1
        else:
            self.mis_n = 0
        if self.assist_off:
            a = 0.0
        if self.rule == 'mix' and u @ dirn < 0:
            dirn = dirn - (u @ dirn) * u                # never push against the user's command: keep only the sideways part
        self.a_last, self.dir_last = a, dirn
        if self.rule == 'lead' and not self.assist_off:
            vyz = np.array([0.0, v[1], v[2]])
            return np.linalg.norm(v) * unit(vyz)
        return V_MAX * unit((1 - a) * u + a * dirn)

    def _rest(self, x):
        if self.m == 1:
            self.assist_off, self.mis_n = False, 0      # relaxing gives the assist back
            self.rest_n += 1
            if self.rest_n >= CONFIRM_STEPS and (self.block is not None or self.block_shelf is not None):
                # 35.68: staying stopped 1 s in front of the object / shelf just left is a deliberate choice: lock it
                # again (a short relax after backing out does not; modes_sim: users stuck after an accidental S)
                self.block, self.block_shelf, self.armed = None, None, True
            if self.armed:
                self._lock(x)
            return np.zeros(3)
        if not self.grip_cmds and self.phase == 'pick' and self.armed and np.linalg.norm(self.obj[self.goal] - x) < GRASP_TOL:
            self.rest_n += 1
            need_c = 5 if self.ux_v2 else CONFIRM_STEPS
            if self.rest_n >= need_c:
                self.held, self.phase, self.lift_from, self.rest_n, self.armed = self.goal, 'out', x[2], 0, False
                self.goal = None
            return np.zeros(3)
        if not self.grip_cmds and self.phase == 'place' and self.armed and self.inside(x):
            self.rest_n += 1
            need_c = 5 if self.ux_v2 else CONFIRM_STEPS
            if self.rest_n >= need_c:
                self.rest_n = 0
                ok, why = self.spot_ok(x, self.shelf)
                if ok:
                    self.lowering = self.shelves[self.shelf][2] + OBJ_H / 2
                else:
                    self.msg, self.armed = why, False
            return np.zeros(3)
        self.rest_n = 0
        return np.zeros(3)

    lock_cmd = None

    def probs(self):
        if not self.dual_rate:
            return self.base.probs()
        e = np.exp(A.BETA * (self.base.s - self.base.s.max()))
        pr = self._eff_obj_prior()
        if pr is not None:
            e = e * pr
        return e / e.sum()

    @property
    def state(self):
        return f'mode{self.m}' + (f'-{self.phase}' if self.m == 2 else '')

    @property
    def grip(self):
        return 1.0 if self.held is not None else 0.0

    def describe(self, x):
        """(code, short English text for RViz, Chinese hint, object index for the marker) of the current state"""
        x = np.asarray(x, float)
        if self.wait_release:
            return ('wait', 'RELAX first', f'已切到模式 {self.m}：W／S 要先放鬆（空白鍵）再出力；A／D 可以直接動',
                    self.held if self.held is not None else self.goal)
        if self.msg:
            return 'msg', 'X', self.msg, self.held if self.held is not None else self.goal
        if self.lowering is not None:
            return 'lower', 'putting down', '正在把物體放到架面上', self.held
        if self.m == 1:
            if self.held is not None:
                return 'carry', 'MODE 1', f'模式 1：夾著物體 {self.held}，自由移動；在架子前方停下就切到模式 2 放置', self.held
            if self.assist_off:
                return 'off', 'MODE 1  assist off', '模式 1：輔助暫停（你的方向和系統猜的不同），放鬆一下就恢復', None
            P = self.probs()
            g = int(np.argmax(P))
            if P[g] >= A.P_ON and self.base.zone(g, x) > 0:
                return 'lead', f'MODE 1  {g}?', f'模式 1：系統猜是物體 {g}，在它前面停下就切到模式 2', g
            return 'free1', 'MODE 1', '模式 1：自由控制（W／S／A／D 上下左右）', None
        if self.phase == 'pick':
            if np.linalg.norm(self.obj[self.goal] - x) < GRASP_TOL:
                if self.grip_cmds:
                    return 'grasp', 'MODE 2  FIST: grasp', f'模式 2：到了物體 {self.goal}，握拳夾起（放鬆僅停止）', self.goal
                return 'grasp', 'MODE 2  SPACE 1s: grasp', f'模式 2：到了物體 {self.goal}，空白鍵放鬆 1 秒夾起', self.goal
            return 'pick', 'MODE 2  W: in / S: out', f'模式 2：鎖定物體 {self.goal}，W 接近、S 退出', self.goal
        if self.phase == 'place':
            if self.inside(x):
                if self.grip_cmds:
                    return 'place', 'MODE 2  OPEN: put down', '模式 2：W／S 調整深度，張開放下（放鬆僅停止）', self.held
                return 'place', 'MODE 2  SPACE 1s: put down', '模式 2：W／S 調整深度，空白鍵放鬆 1 秒放下', self.held
            return 'place_in', 'MODE 2  W: in / S: out', f'模式 2：放到架子 {self.shelf}，W 放進去、S 退出', self.held
        if self.phase == 'out':
            if self.ux_v3:
                return 'out', 'AI auto-retract...', 'AI 輔助：正在平滑退回安全平面，完成後自動切回模式 1', self.held
            return 'out', 'MODE 2  S: back out', '模式 2：按 S 退回前方平面，退回後自動回模式 1', self.held
        return 'free2', 'MODE 2  W/S', '模式 2（手動）：W 前進、S 後退，E 切回模式 1', None


class Collisions:
    """counts contacts the controller should never cause: the held object or the gripper inside a shelf board or
    another object, and sideways moves inside a shelf (sweeping)"""
    def __init__(self, ma):
        self.ma = ma
        self.n = 0
        self.kinds = {}

    def hit(self, kind):
        self.n += 1
        self.kinds[kind] = self.kinds.get(kind, 0) + 1

    def check(self, x, x_prev):
        ma = self.ma
        held = ma.held
        for k, sh in enumerate(ma.shelves):
            in_xy = abs(x[0] - sh[0]) < SHELF_HX and abs(x[1] - sh[1]) < SHELF_HY
            overlap = x[2] - OBJ_H / 2 < sh[2] - 0.002 and x[2] + OBJ_H / 2 > sh[2] - 0.02
            if held is not None and in_xy and overlap and ma.lowering is None:
                self.hit('held object into a shelf board')
            if in_xy and sh[2] - 0.02 < x[2] < sh[2] - 0.002:
                self.hit('gripper into a shelf board')
        for i, o in enumerate(ma.obj):
            if i == held or i == ma.goal or i == ma.released:
                continue
            d = np.linalg.norm(o[:2] - x[:2])
            if d < 2 * OBJ_R - 0.005 and abs(o[2] - x[2]) < OBJ_H:
                self.hit(f'touches object {i}')
        if ma.inside(x_prev) and ma.inside(x) and abs(x[1] - x_prev[1]) > 1e-4:
            self.hit('sideways inside a shelf')
