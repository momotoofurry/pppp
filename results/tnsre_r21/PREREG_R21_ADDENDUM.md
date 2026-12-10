# PREREG_R21_ADDENDUM: Hardware Numerical Safeguards, Lock-Free Double Buffering & 2-Phase Day-1 Whitening

- **Addendum Date**: 2026-12-10
- **Amends**: `results/tnsre_r21/PREREG_R21.md` (locked at git commit `84eb62c`)
- **Review Trigger**: Post-implementation hardware audit by Claude Opus 5.5 (`collab-bridge`)
- **Timeline Disclosure**:
  1. `PREREG_R21.md` was locked at commit `84eb62c` prior to writing any C implementation or running `r21_t00_eval.py`.
  2. During C-vs-Python unit testing (`src/check_cble_c.py`, prior to running `r21_t00_eval.py`), absolute Jacobi tolerance (`1e-28`) and absolute `sym_log` floor (`1e-12`) were found to truncate microvolt-scale ($\sim 10^{-9}\,\text{V}^2$) Rest covariance eigenvalues.
  3. During Claude Opus 5.5 hardware audit, two firmware bugs were identified and fixed prior to finalizing board replay: (a) Day-1 `W_bb = I` vs whitened inference mismatch, and (b) in-place mutation torn-read risk between `rtl_idle` and `rtl_rx`.

---

## 1. Amendment to Section 2.3 (Jacobi Tolerance & Eigenvalue Floor)

| Parameter | Original `PREREG_R21.md` (`84eb62c`) | Amended (Locked in `src/c/cb_le.c`) | Rationale |
| :--- | :--- | :--- | :--- |
| Jacobi stopping tolerance | Absolute `off < 1e-28`, `|apq| < 1e-16` | Scale-invariant `off <= 1e-28 * tr^2`, `|apq| <= 1e-15 * tr` (`tr = max(sum|A_ii|, 1e-30)`) | Preserves exact `float64` diagonalization down to microvolt-squared (`1e-9 V^2`) Rest EMG; adds `jacobi_max_sweeps_hit` counter (verified = `0`). |
| Post-regularization `log` floor | `max(lambda, 1e-12)` | `max(lambda, 1e-30)` (after locked `1e-4*tr + 1e-15` ridge) | At `tr ~ 4e-9 V^2`, regularized min eigenvalue is `~4e-13 < 1e-12`; `1e-12` silently clipped valid Rest eigenvalues. |

### Sensitivity Analysis (`T00_d1_S -> T00_d2_S`, Same-Day 25-min Re-Donning, n=1, 4 Target Muscles, Natural 72.3% Rest)
- **Role Clarification**: `T00_d1_S/d2_S` was NOT used in R21 development (dev set was strictly GrabMyo N=43 + DB6 N=10); it serves strictly as `n=1` same-day re-donning engineering validation (descriptive stats + paired block-bootstrap 95% CIs + Poisson 95% CIs, NO subject-level p-values).
- **Primary Floor Designation**: `EIG_FLOOR = 1e-30` is designated as the primary analysis (explicitly disclosed as amended post-PREREG after `check_cble_c.py` detected microvolt-scale truncation under `1e-12`, with `1e-12` reported alongside as sensitivity).

| Protocol & Floor | `Static (d1_S LE)` ActBal% | `Naive-Online-LE` ActBal% | `CB-EA-Conf` ActBal% | `CB-LE-Conf` ActBal% | Paired Diff `CB-LE - Static` (95% Boot CI) | `CB-LE` vs `Static` S7 FA/min [Poisson 95% CI] |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Full-Day-1 `W_bb`, `1e-30` (Primary)** | 78.10% `[69.55, 85.79]` | 77.88% `[70.19, 85.26]` | 81.73% `[74.47, 88.14]` | **82.37%** `[75.00, 89.10]` | **+4.27 pp `[+0.64, +8.97]`** | point est. `1.33/min <= 2.0/min` (4/3.00m `[0.36, 3.42]`) vs `1.33/min` — **comparable** |
| Full-Day-1 `W_bb`, `1e-12` (Sensitivity) | 76.60% `[68.05, 84.29]` | 76.82% `[69.23, 84.29]` | 81.73% `[74.47, 88.14]` | **82.59%** `[75.21, 89.21]` | **+5.98 pp `[+1.92, +11.11]`** | point est. `1.00/min` (3/3.00m `[0.21, 2.92]`) vs `1.33/min` (4/3.00m `[0.36, 3.42]`) — **comparable** |
| **On-MCU 2-Phase Day-1 (`91` lock + `183` LDA), `1e-30`** | 64.42% | — | — | **81.52%** | +17.09 pp `[+9.19, +25.64]` *(reduced Day-1 LDA baseline)* | — |

- **Honest Framing of 2-Phase Day-1 Row**: Because 2-phase enrollment reserves Phase-1 windows (`91`) to lock `W_bb`, only `183` windows remain for Day-1 LDA training, which degrades the `Static` baseline (`78.10% -> 64.42%`). The correct interpretation is that **`CB-LE-Conf` remains stable (`81.52%` vs `82.37%` full-Day-1) when Day-1 enrollment data is reduced**, NOT that `CB-LE` yields a +17 pp improvement over a full-data static baseline.
- Exact `ConfRate` = `80/84 (95.2%)`; exact `Fallback` = `4/170 segments (2.4%)`.
- Note on `FA/min`: Point estimates are `1.00–1.33/min <= 2.0/min`, but Poisson 95% CI upper bounds (`2.92–3.42/min`) exceed `2.0/min` due to the 3.00-minute duration on `n=1`; therefore `FA/min` is reported strictly as comparable point estimates, not statistical proof of `<= 2.0/min`.

---

## 2. Amendment to Section 2.2 / 4 (2-Phase Day-1 Whitening on MCU)

- **Issue Fixed**: Single-pass Day-1 `RTL_FIT` cannot retroactively whiten 480 raw 4x400 windows in 512 KB SRAM (`Log-40D` includes nonlinear time-domain features WL/ZC/SSC/MAV/SKW). Applying `W_bb` only after `RTL_FIT` caused a Day-1 train (`W_bb = I`) vs inference (`W_bb != I`) coordinate mismatch.
- **Locked On-MCU Solution (`RTL_CBLE_LOCK_W = 16`, status `RTL_EV_LOCK_W = 22`)**:
  - **Phase 1**: Collect 1 short cued pass (1 rep/active class) -> send `RTL_CBLE_LOCK_W (16)` -> MCU computes Day-1 class-balanced `W_bb = exp(-0.5 * L_bal)` in `rtl_idle()` and atomically locks it into the active snapshot.
  - **Phase 2**: Collect Day-1 training cues **with `W_bb` already active** -> send `RTL_FIT (4)` -> Day-1 OAS-LDA trains on exact `W_bb`-whitened `Log-40D` + 3-band `TS30-Iso` features, matching Day-1 inference and Day-2 `Static` fallback identically.
  - **1-Phase Guard**: If `RTL_FIT` is called without `RTL_CBLE_LOCK_W`, band-0 `W_bb` stays explicitly locked to `I_4` during Day-1 static and subsequent online updates (`keep_b0_identity = 1`) so train and inference never mismatch silently.
  - **Host-Protocol Precondition (Claude Opus 5.5 Sign-Off Condition)**: Every new enrollment session (re-enrolling after a completed session) MUST begin with `RTL_FORGET` before sending `RTL_LABEL_START`, enforced by the host. Adding a firmware-level guard that rejects `RTL_LABEL_START` directly from `RUN` mode without prior `RTL_FORGET` is deferred to R22.

---

## 3. Amendment to Section 4 (Lock-Free Double-Buffered Atomic Publish & Final Hardware Verification)

- All active `CB-LE` inference parameters (`cble_active_t`: `ref_inv_sqrt[4][16]`, `mu[40]`, `inv_sd[40]`, `inv_disp[3]`) are double-buffered in `active[2]` with `volatile uint32_t active_idx`.
- `rtl_idle()` writes `active[active_idx ^ 1]`, issues `__atomic_thread_fence(__ATOMIC_RELEASE)` (`__DMB`), and atomically flips `active_idx`.
- `on_samples()` acquires one immutable `const cble_active_t *snap = cble_acquire_active(&s_cble)` per window and passes `snap->ref_inv_sqrt[0]` directly to `fe_push_w()` and `snap` to `on_window(snap)`.
- **Concurrency & Joint Publish Guarantees**:
  1. Reader (`rtl_rx -> on_samples -> on_window`) runs in TIM6 ISR (bare-metal `app_rt_lda.c`) or FreeRTOS `rx` task (`src/c/app_rt_rtos.c` L7–10, L14–15, L42–43: `RX_PRIO = 3` vs `LEARN_PRIO = 1`, where `rx` directly runs `rtl_rx` including features, LDA scores, votes, commands, and PRED packets), so the writer (`rtl_idle`) can NEVER preempt the reader. *(Deployment note: if porting R21 to `app_rt_rtos.c`, raise `RX_STACK_WORDS` from `512u` [2 KB] to `>= 1024u` [4 KB] since bare-metal R21 `DIAG_STACK` peak is `2,560 B`.)*
  2. Every write to background slot `active[active_idx ^ 1]` rewrites 100% of `cble_active_t` fields (no stale leftovers).
  3. Under `#if RTL_CB_LE`, the SPSC `range_update` queue pairs `__atomic_store_n(&s_range_head, ..., RELEASE)` in `on_control()` with `__atomic_load_n(&s_range_head, ACQUIRE)` in `rtl_idle()`/`range_update()`, and `on_window()` skips classification while `s_range_head != s_range_done`, with `s_range_done` released via `__atomic_store_n(..., RELEASE)` strictly AFTER both `cble_update_proto()` and `ld_fit()` publish — guaranteeing joint consistency between `cble_active_t` and `ldacal` weights without altering a single byte of frozen `s7_4ch_r20`.
  4. Runtime prototype resets in `rtl_idle()` (`RTL_CBLE_LOCK_W` and 1-phase `RTL_FIT`) call `cble_reset_protos()` (resetting only prototype accumulators and `static_snap`, NEVER touching `active[]` or `active_idx`), eliminating the `cble_init` torn-read race caught during Claude Opus 5.5 audit.
  5. `RTL_FORGET` under `#if RTL_CB_LE` sets an atomic release flag (`s_forget_cble_req`) handled in `rtl_idle()` via `cble_reset_identity_atomic()` (atomically publishing an identity snapshot, resetting prototypes, and clearing `s_cble_w_locked` and `s_rest_cble_req`) while gating `RTL_LABEL_START` and `on_window()` until reset completes; `s_rest_cble_req` also uses atomic acquire/release for LTO safety.
  6. In 1-phase Day-1 fallback (when `RTL_FIT` is invoked without `RTL_CBLE_LOCK_W`), `s_cble.keep_b0_identity = 1` keeps band-0 whitening locked to `I_4` even across subsequent online updates (`seen_classes >= 3`) so unwhitened Day-1 Log-40D features never mismatch online inference while bands 1–3 continue full Class-Balanced Log-Euclidean adaptation.
  7. Per-sample filtering in `fe_push_w()` (`src/c/features.c` L351–370) buffers unwhitened SOS-filtered samples into `s_ring` and applies `W16 = snap->ref_inv_sqrt[0]` atomically across all 400 samples at the window boundary (`extract_mb3_window`), so a window can never mix old and new whitening matrices across a publish.

### Final ARM Cortex-M7 Firmware Builds (`arm-none-eabi-gcc 14.3.1`, `-Os`, 0 warnings; `1 KB = 1024 B`)

| Preset | FLASH | AXI RAM (`512 KB`) | DTCMRAM (`128 KB`) | `blink.bin` MD5 | `blink.bin` SHA-256 |
| :--- | :---: | :---: | :---: | :--- | :--- |
| `s7_4ch_r20` *(frozen check)* | `35,160 B` (34.34 KB) | `320,152 B` (312.65 KB, 61.06%) | `4,608 B` (4.50 KB) | `a621698bd66f9563357e468d78c5fb7a` *(bit-exact unchanged)* | `cd286b3a66e0db70b465d0e18b89807e20efa4379381b35e81d114ac9eb77d8f` |
| `s7_4ch_r21_k7` *(native 7-cl)* | `39,616 B` (38.69 KB) | `431,228 B` (421.12 KB, 82.25%) | `4,608 B` (4.50 KB) | `ec546cf53d8ac87709f2f175039f795b` | `bd4a98ae018f26d47bab0b2f00c8e34bbe0db9b2f25142d240b42d8e9f8c9a06` |
| `s7_4ch_r21_k9` *(live-tested)* | `39,632 B` (38.70 KB) | `435,940 B` (425.72 KB, 83.15%) | `4,608 B` (4.50 KB) | `21a2d7a6c9347cdbaa6bcff2974c31a2` | `1d4c97fe2d703d21fbe31b12c1aab6d427832b3890c61d1ce61e666c03032d1a` |

- `s7_4ch_r21_k7` `blink.elf` SHA-256: `7a76165fd2509ed6277b69b1ef63d190ba54b0aabcb60aeb386bdbca828d38e5`
- `s7_4ch_r21_k9` `blink.elf` SHA-256: `e937dbeac8c5ba120d3b9da94fcdc32d655d3135addad4f91b7df02d3ef22609`

### Final Host Preemption & Live NUCLEO-H753ZI Verification (`s7_4ch_r21_k9`, `blink.bin MD5 = 21a2d7a6c9347cdbaa6bcff2974c31a2`)
- **Host Preemption & Math Parity**:
  - `src/c/cble_preempt_test.c`: `51` hook points across `LOCK_W`, 2× `RTL_FORGET` (`cble_reset_identity_atomic`), 1-phase fit + online `keep_b0_identity` check, and 4× 2-phase online updates -> `0` torn reads before publish, `0` mismatches after publish (`seen_new = 9`), `jacobi_max_sweeps_hit = 0`.
  - `src/c/ldacal_preempt_test.c` (`70D, K=9`): `17` hook points inside `ld_fit`, `0` mismatches. *(Host-side simulation; live MCU run exercised 4 concurrent updates.)*
  - `src/check_cble_c.py`: `200` SPDs (`1e-9..1e-3`) `max_log_err = 1.066e-13`, `max_exp_rel_err = 0.000e+00`, `max_tan_err = 4.796e-14`; `FE_MB3` `max_logamp_err = 4.637e-6`, `max_mnf_err = 9.024e-4 Hz`, `max_csd_rel_err = 8.755e-6`; `1,232` real EMG windows `100.000%` C-vs-Python agreement.
- **Live 2 kHz UART 921600 Board Replay (`COM6`, `6,011` packets = `1,977,894 B`)**:
  - `RTL_EV_LOCK_W = [88]`, `FIT = 0`, `FIT_US = 33,065 us (33.06 ms)`
  - 4× live `RTL_LABEL_RANGE` `CB-LE + 70x70 OAS-LDA` updates: `RTL_EV_RANGE = [21, 21, 21, 21]`, `TASK_US = [5088, 5074, 5233, 5226] us` (`5.07–5.23 ms`)
  - `DIAG_STACK = 2,560 B`, `RX_HW = 92 B`, `CRC = 0`, `OVF = 0`, `ERR = 0`
  - E2E Window Latency (`n = 300`): **`median = 6.31 ms`, `P95 = 6.76 ms`, `P99 = 6.88 ms`, `max = 6.98 ms`** (every single window below `10.0 ms` PREREG target)
- **Honest Board-vs-PC Acceptance Verdict & Post-Hoc FMA Diagnostic**:
  - **Primary Criterion Verdict (`>= 99.5%` vs non-FMA x86_64 `-O2`/`-Os` PC reference): NOT MET** — Window class agreement = **`298/300 (99.333%)`**, missing the pre-registered `>= 99.5%` window-agreement threshold by 1 window (`w=447`, `w=526`). Secondary agreement checks passed: `300/300` gate, `300/300` accept, and **`18/18 (100.0%)` S7 output commands exact match**. The primary R21 criterion is recorded as **not met** without moving goalposts.
  - **Post-Hoc FMA Diagnostic (does NOT replace the primary result or alter the R21 verdict)**: Compiling the identical PC reference library with hardware FMA matching Cortex-M7 `vfma.f32` (`gcc -Os -mfma -ffp-contract=fast` and `gcc -O2 -mfma -ffp-contract=fast`) yields **`300/300 (100.000%)` window class agreement and `0/300` margin differences (`max_m100_diff = 0`)** against the live STM32H753ZI `rx.bin`. This post-hoc diagnostic attributes the 2 near-zero-margin misses (`w=447, w=526`) to single-precision FMA contraction differences between Cortex-M7 and non-FMA x86_64 rather than MCU concurrency or firmware errors. Making an FMA-matched PC reference the primary acceptance criterion would require a separate pre-registration (e.g., R22), not R21.
- **Board Restoration (Disclosed Deviation from `PREREG_R21` §4)**: `PREREG_R21` §4 specified reflashing `rtl_task_s7f` (`4d60a4f3...`), assuming the board held `rtl_task_s7f`. Pre-test dump revealed the user's board already held a pre-existing image (first `26,056 B` MD5 = `7d36e1eb43b70ab40cb6d483d324dd6b`, full 1 MB Bank-1 MD5 = `78cbc6f9c624c7ab50e8779567f46ddc`). To avoid overwriting the user's existing board firmware, we restored the exact pre-test 1 MB (`1,048,576 B`) Bank-1 backup and verified bit-for-bit readback (`MD5 = 78CBC6F9C624C7AB50E8779567F46DDC`, `Match = True`).
