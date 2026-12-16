# PREREG_GATE3_DRAFT (R22): Confirmatory Multi-Participant Cross-Day Closed-Loop Study on STM32H753ZI + Kinova Gen3

> **Correction 2026-12-17**: the 12/10 R21 scripts read the EMG frame counter as channel 1 and dropped sensor 4. T00 accuracy / FA figures quoted here (e.g. `83.01%` vs `83.87%`, `1.00/min` vs `1.33/min`, `-3.42 pp`) and the `298/300` board parity are superseded: see [CORRECTION_2026-12-17_EMG_COLUMNS.md](CORRECTION_2026-12-17_EMG_COLUMNS.md). Thresholds and plans below are unchanged.

- **Document Version & Changelog**: `v0.4 (2026-12-17)` — Closed Post-Probe Rest-prototype leakage gap (`rt_lda.c:835-840` requires frozen post-Trial-12 snapshot for both `ld_add` and `cble_update_proto(Rest)` during Post-Probe scoring), added zero-extra-human-time offline `Static + ~1 min Supervised Recalib` comparator (from Day-2 Pre-Probe), upgraded yield analysis to within-subject offline subsampling dose-response (`25% / 50% / 75% / 100%`), and locked `median / P99 / max (N)` + DWT WCET latency reporting strictly **prior to any Gate-3 multi-participant Day-2 data collection**; T1 confirmatory endpoints and alpha spending unchanged from `v0.1 (2026-12-13)`.
- **Document Status**: **DRAFT — TO BE TIMESTAMP-LOCKED AFTER GATE-2 (`T00_d3+`) AND STRICTLY PRIOR TO ENROLLING SUBJECT #1 OF THE CONFIRMATORY COHORT**
- **Lineage & Historical Preservation**: Supersedes `PREREG_R21.md` (commit `84eb62c`) and `PREREG_R21_ADDENDUM.md` strictly for the upcoming **Gate-3 / R22 post-IRB multi-participant confirmatory study**. Historical `PREREG_R21.md` and `PREREG_R21_ADDENDUM.md` remain completely untouched and archived verbatim.
- **Units Convention**: Strictly `1 KB = 1024 B`. All hardware metrics are measured directly from `arm-none-eabi-gcc` `.map` files and STM32H753ZI DWT cycle counters.

---

## 1. Study Design, Sample Size & Enrollment Rules

- **Task & Hardware Setup**: Healthy adults performing cross-day ($\ge 24\text{ h}$ apart, self re-donned 4-ch Delsys Trigno Avanti placed in a **90° equidistant circumferential ring at the proximal 1/3 forearm** [Ch1 dorsal 0°, Ch2 radial 90°, Ch3 ventral 180°, Ch4 ulnar 270°, arrows distal toward wrist; matching pre-locked `[0, 2, 4, 6]` ring-1 symmetric subset without muscle-belly hunting]) closed-loop Kinova Gen3 7-DoF + Robotiq 2F-85 pick-and-place on a **flat tabletop with symmetric flank layout** (`lab_kit/tabletop_scene.json`: 6 centered rigid everyday objects `4.0–6.5 cm` diameter at `x = 0.62 m, y = [+0.275, +0.165, +0.055, -0.055, -0.165, -0.275] m, z = 0.05 m`; 2 symmetric flank empty put-down zones at `[0.62, ±0.39, 0.00] m`, `0` intermediate shelf crossings, 50/50 left/right carry balance).
- **IRB Enrollment Ceiling & Target Completion (A3)**:
  - **IRB ceiling**: **$n = 15$** enrolled participants to absorb expected cross-day attrition (no-shows, electrode failure, or Day-2 withdrawal) and guarantee **$n = 12$ completed Day-1 + Day-2 pairs** (hard minimum $n = 10$ if unexpected recruitment halt occurs).
  - **Stopping rule**: Confirmatory analysis executes once exactly $n = 12$ completed pairs are collected (no interim peeking or optional stopping).
- **Day-2 Session Timeline & Anti-Fatigue Hygiene**:
  1. Self re-donning + 2-second operator slot `1–4` & arrow-polarity check (`SOP_Kinova_R21.md` §3.1).
  2. **Day-2 Pre-Probe (Read-Only)**: `python3 src/pc/run_probe_cues.py --mode pre` (`6` active cues × `4.0 s` + **`2.0 min` Pure Tabletop Rest**). Strictly read-only (`run_probe_cues.py` never opens MCU serial/socket; physically cannot emit `RTL_LABEL_START`).
  3. **Live Closed-Loop Trials**: 2 warm-up practice trials (`--practice 2`) + 12 scored pick-and-place trials (mandatory mid-session rest break every `6` trials, `--break-every 6`; `inter_trial_hold` IRB safety lock active between trials; `reset,<tid>,force` Mode-2 recovery).
  4. **Mandatory 2-Minute Forearm Recovery Break**: Strictly enforced `120 s` forearm rest between Trial 12 and Post-Probe to decouple acute muscle fatigue from online adaptation.
  5. **Day-2 Post-Probe (Read-Only)**: `python3 src/pc/run_probe_cues.py --mode post` (`18` balanced randomized active cues = `3 reps × 6 active classes × 4.0 s` + **`3.0 min` Pure Tabletop Rest** [`rest_on`/`rest_off`, T1 co-primary], followed immediately by a separate **`1.0 min` Dynamic Arm-Posture Perturbation** secondary robustness block [`segment=posture_rest`, `event=posture_rest_on`/`posture_rest_off`; strictly excluded from T1 Pure Tabletop Rest; pass `--posture-sec 0` to skip]).

---

## 2. Locked Primary T1 Live Method & Secondary Mechanistic 2×2 Ablation (A2)

### 2.1 Primary T1 Live Method (MCU-Faithful Specification)
- **Primary Live Method (`Coupled Live-MCU`)**: Frozen STM32H753ZI firmware preset `s7_4ch_r21_k9` executing **Coupled `CB-LE` + Confirmed Hard-Range `OAS-LDA`** (`src/c/rt_lda.c` `range_update()` + `src/c/ldacal.c` `ld_add`/`ld_fit` + `src/c/cb_le.c` `cble_update_proto`):
  - **Feature pipeline**: `2000 Hz`, 4-ch `10–500 Hz` 4th-order Butterworth SOS + `60 Hz` mains notch, `400`-sample (`200 ms`) window / `200`-sample (`100 ms`) step, 512-pt Hamming FFT, `70-D AIRM-W + MB3-TS30-Iso` (`EIG_FLOOR = 1e-30`, scale-invariant Jacobi tolerance `off <= 1e-28 * tr^2`).
  - **Day-1 enrollment**: 2-phase enrollment (`RTL_FORGET` -> Phase-1 cues -> `RTL_CBLE_LOCK_W` -> Phase-2 cues -> `RTL_FIT` -> `RUN`), with firmware guard rejecting `RTL_LABEL_START` from `RUN` mode (`RTL_EV_FIT = -4`).
  - **Day-2 live updates (Zero Pseudo-Labels)**:
    - **Strict Live-Firmware Separation**: Frozen `s7_4ch_r21_k9` live firmware **does NOT use classifier pseudo-labels**; it updates strictly from physical robot-confirmed `RTL_LABEL_RANGE` active segments and activity-gated Rest windows.
    - Gated Rest windows update ONLY the `CB-LE` Rest prototype (never `ld_add`).
    - Confirmed active segments (`pick_confirmed`, `place_confirmed`, `retract_confirmed` via `ConfStateMachine` with `1.5 s` undo window, `on_lowering_start()` Rest-leakage cutoff, cap `8` events/class, zero Rest labels) filter out gated windows (`mav < gate_thr`) and jointly execute `ld_add()` + `cble_update_proto()` + `ld_fit()` behind lock-free double-buffered atomic publish.
  - **Transparent Rationale for Retaining `CB-LE` Alongside `OAS-LDA`**: In our offline 2×2 mechanistic ablation (`r21_2x2_ablation_results.json`), **`Coupled (CB-LE + OAS-LDA)` did NOT clearly outperform `Clf-Only (OAS-LDA)` on Active-class Balanced Accuracy** (`T00` `n=1`: `83.01%` vs `83.87%`; Kyranou `N=8` exploratory `AllPos`: `+0.32–0.42 pp`; `P5->P5`: `Clf-Only` higher by `3.6–3.9 pp`, with Kyranou `Coupled - Static` 95% CIs including `0`). The primary accuracy gain originates from confirmed `OAS-LDA` classifier adaptation, while `CB-LE` alignment is retained in the live MCU pipeline for Rest-imbalance/coordinate stability and lower `FA/min` (`T00` `1.00/min` vs `Clf-Only 1.33/min`, while `Align-Only` prevents `Naive-Online` collapse).
- **Primary Comparator (`Static`)**: Identical Day-1 2-phase `s7_4ch_r21_k9` snapshot (`CB-LE` + `OAS-LDA`) held completely frozen on Day 2 (zero online updates), evaluated identically on the exact same Day-2 Post-Probe EMG stream.

### 2.2 Pre-Specified Secondary Mechanistic & Robustness Estimation Analyses (Zero Confirmatory Alpha Spending)
- All secondary estimation and robustness analyses below report effect sizes + 95% CIs only (**zero confirmatory alpha spending**, **zero change to T1 confirmatory endpoints**). Items 1–3 and 5 execute offline on identical recorded Day-2 continuous EMG + Post-Probe blocks (zero extra human time); Item 4 is a separate `1.0 min` post-probe robustness block strictly isolated from T1. All accuracy metrics below are strictly **Active-class Balanced Accuracy** (mean per-class recall over the `6` active gestures ONLY, excluding Rest — 6-class active uniform chance = `16.7%`, NOT raw overall accuracy where Rest dominates at `~70%`):
  1. **2×2 Factorial Decomposition & Key `Coupled` vs `Clf-Only` Check**:
     - `(0,0) Static`: Frozen Day-1 `CB-LE` + frozen Day-1 `OAS-LDA`
     - `(1,0) Align-Only (CB-LE-Conf)`: Updates `CB-LE` prototypes only; freezes Day-1 `OAS-LDA`
     - `(0,1) Classifier-Only (OAS-LDA-Conf)`: Freezes Day-1 `CB-LE`; updates `OAS-LDA` on confirmed active segments only
     - `(1,1) Coupled Live-MCU (CB-LE-Conf + OAS-LDA-Conf)`: Primary live MCU method (updates both `CB-LE` and `OAS-LDA` in whitened frame)
     - Reports main effect of Alignment, main effect of Classifier refitting, Interaction effect, and explicitly pre-specifies **`Coupled (1,1)` vs `Clf-Only (0,1)`** as a key secondary estimation / non-inferiority check on the live $n=12$ dataset (both Active-class Balanced Accuracy and pooled Pure Tabletop Rest `FA/min`).
  2. **Pseudo-Label Circularity Comparison (`CB-LE-Pseudo` — Offline Diagnostic Only)**:
     - Identical coupled `CB-LE + OAS-LDA` update driven strictly by high-confidence classifier pseudo-labels (Gaussian posterior $\ge 0.80$, zero robot confirmation). Prior offline testing (`T00 -3.42 pp`, Kyranou `asym_4ch P5->P5 -8.65 pp [-16.93, -0.38]`) established `CB-LE-Pseudo` as a **negative result** demonstrating pseudo-label circularity; live `s7_4ch_r21_k9` firmware never uses pseudo-labels.
  3. **Pre-Probe Baseline Drift ANCOVA**:
     - Secondary regression/ANCOVA using each participant's Day-2 Pre-Probe `Static` Active Balanced Accuracy (measured prior to any live adaptation) as a continuous baseline-drift covariate to explain inter-subject adaptation gain heterogeneity (`delta_T1 ~ baseline_drift`).
  4. **Separate 1.0-min Standardized Dynamic Arm-Posture Perturbation Block (`posture_rest`) — Secondary Estimation / Robustness Analysis**:
     - Collected immediately *after* Post-Probe's `3.0 min` Pure Tabletop Rest (`rest_on`/`rest_off`) via `run_probe_cues.py --mode post` (default `--posture-sec 60.0`, scripted as **4 standardized 15-s relaxed postures**: `Posture_ElbowFlex`, `Posture_Pronated`, `Posture_Supinated`, `Posture_Raised`; `assist_ros.py` stopped / Kinova disarmed so FA denotes MCU S7 `PK_COMMAND` decoder output; pass `--posture-sec 0` to skip).
     - **Strict Schema Isolation from T1**: Logged exclusively as `segment=posture_rest`, `event=posture_rest_on`/`posture_rest_off` (with sub-cues `posture_sub_on`/`posture_sub_off`, never `rest_on`/`rest_off`), plus a `meta/probe_config` header row recording resolved `posture_sec`. T1 pure-Rest parsers filter strictly on `segment=='task'` & `event in ('rest_on', 'rest_off')` and assert zero overlap with `posture_rest`.
     - **Metrics, Statistical Power & Limitations**: Because `1.0 min/subject` has a Rule-of-Three single-subject upper bound of `~3.0 FA/min`, primary reporting for this secondary block is **cohort-pooled** (`12.0 min` at $n = 12$) `FA/min` and `FA / 1,000 s` with exact Poisson 95% CIs (plus per-posture FA counts). Offline Kyranou `N=8` cross-posture (`P5->Corners`, static postures / classification accuracy) is cited strictly as a **contextual reference**, not a like-for-like dynamic FA comparison. Limitation explicitly disclosed: `posture_rest` always follows Pure Tabletop Rest in fixed order (time/fatigue confounded with posture), which is acceptable for a secondary robustness endpoint.
  5. **Trial-by-Trial Convergence Curve & Safety-First Empty-Handed Policy — Secondary Descriptive Analysis (Offline C-Exact Replay, Zero Extra Human Time)**:
     - **Chronological C-Exact Replay (`k = 0, 1, ..., 12`)**: Strictly **descriptive** (zero confirmatory alpha spending). Replays Day-2 `emg.csv` + `assist_labels.csv` in chronological order through the **exact compiled `s7_4ch_r21_k9` C library** (identical hyperparameters and floating-point arithmetic as the MCU) across cumulative confirmed pick-and-place cycles `k = 0, 1, ..., K_i`, where `k = 0` is identically the Day-1 `Static` baseline and each subject's curve **truncates at their actual completed confirmed cycle count `K_i <= 12`** (no extrapolation). Because Post-Probe occurs on the same Day-2 donning, this curve quantifies **within-session convergence speed** (cycles needed to exit `Static fallback` and stabilize accuracy), not cross-donning generalization.
     - **Safety-First Conservative Update Strategy & Class-Update Coverage**: Empty-handed / non-contact gestures intentionally trigger **no confirmed active write-back** (preserving `Static fallback` rather than risking unverified label poisoning). Rest prototypes still update continuously via activity-gated Rest windows (`mav < gate_thr`), while active grasp/release classes (`Fist`, `HandOpen`) update strictly on `pick_confirmed` / `place_confirmed` milestones.
  6. **Physically Grounded Confirmation & Rejected-Window Poisoning Analysis (`rejected_windows.jsonl`) — Secondary Mechanistic Analysis**:
     - `ConfStateMachine` is framed as a **physically grounded reward/label model** closing the bidirectional human-robot self-supervised loop. Every segment rejected by `ConfStateMachine` (`reversal`, `empty_grasp`, `short_trim`, `pair_confusion_or_gated`, `undo`, `abort`, etc.) is logged verbatim to `rejected_windows.jsonl` (`w0`, `w1`, `cls`, `reason`, `phase`, `mean_margin_x100`, `rest_ratio_est`, `n_windows`) for post-hoc poisoning-condition analysis (quantifying rejection rate and conditions under which naive pseudo-labeling would poison the decoder).
  7. **Linear Mixed-Effects Sensitivity, Cold-Start Window, Infrastructure-Yield Dose-Response & Stop-After-FA Safety Latency (`src/r21_gate3_stats.py`)**:
     - **Strictly Frozen Open-Loop Post-Probe (Zero Test-Time Leakage)**: Day-2 Post-Probe raw sEMG is recorded **once** per participant in strictly **open-loop** mode (`assist_ros.py` stopped, Kinova disarmed, zero decoder/robot feedback). Because live `s7_4ch_r21_k9` `RUN` mode updates the `CB-LE` Rest prototype on gated Rest windows (`src/c/rt_lda.c:835-840`), Post-Probe scoring evaluates the **exact post-Trial-12 frozen model snapshot** (with both `ld_add` and `cble_update_proto(Rest)` disabled) alongside frozen Day-1 `Static` on that identical Post-Probe raw EMG file via the C-exact reference binary, eliminating both human-learning and test-time Rest-update leakage.
     - **Mixed-Effects Sensitivity Analysis**: Alongside the fixed primary one-sided paired $t$-test (with Wilcoxon signed-rank reported as non-parametric sensitivity to avoid two-stage normality-peeking inflation), fit a random-intercept LMM (`accuracy ~ condition + (1 | subject_id)`, finite-sample $t(n-1)$ reference). In a balanced 2-condition design its fixed effect matches the paired $t$-test; its primary role is quantifying subject-level random-intercept variance / ICC and extending cleanly to multi-covariate models.
     - **Cold-Start Safety & Accuracy Breakdown (Exploratory)**: Report accuracy and Rest `FA/min` specifically during the cold-start period (before the first confirmed grasp / during `Static fallback`) separately from full-session averages.
     - **Within-Subject Causal Dose-Response (Offline Subsampling Replay, Exploratory)**: Instead of confounded cross-subject correlation, randomly subsample each participant's own confirmed windows at `25% / 50% / 75% / 100%` (multi-seed C-exact replay) and evaluate Post-Probe Active-BA gain to isolate within-subject causal dose-response (while also reporting per-subject / per-class confirmed window counts).
     - **Standalone Safety Latency Report**: Alongside `FA/min` and `FA / 1,000 s Rest`, report **stop-after-false-activation latency** (`t_arm_stop - t_fa_cmd`, median & P95) and overall `ConfStateMachine` rejection rate.
  8. **Real-Stream Offline `Naive Online RA` Replay (Exploratory, Zero Extra Human Time)**:
     - Replay each participant's recorded continuous Day-2 Kinova `emg.csv` stream offline through standard unlabeled `Naive Online RA` to verify whether double-imbalance collapse reproduces on real closed-loop robot streams (not only public offline datasets).
  9. **Offline `Static + ~1 min Supervised Recalibration` Practical Comparator (Exploratory, Zero Extra Human Time)**:
     - Using each participant's Day-2 Pre-Probe recording (`6 active cues × 4.0 s + Rest`, strictly never fed to the live MCU), build an offline `Static + ~1 min Supervised Recalib` decoder and score it on the identical frozen Post-Probe raw EMG file to benchmark re-enrollment-free `CB-LE-Conf` against a practical brief supervised recalibration alternative.

---

## 3. Single Primary Confirmatory Test (T1) & Pooled Pure Rest Safety Gate (A3)

T1 (`Coupled Live-MCU` vs `Static`, $n = 12$ completed pairs) passes **if and only if BOTH** the primary efficacy criterion AND the co-primary safety non-inferiority gate pass:

1. **Primary Efficacy Endpoint (Post-Probe Active-Class Balanced Accuracy)**:
   - Evaluated on the `18` Post-Probe active cues (`3 reps × 6 active classes × 4.0 s`).
   - Pass iff cohort mean gain $\overline{\Delta}_{\text{ActBal}} = \text{mean}(\text{ActBal}_{\text{Coupled}} - \text{ActBal}_{\text{Static}}) \ge +2.0\text{ pp}$ **AND** one-sided paired $t$-test (or Wilcoxon signed-rank if Shapiro-Wilk normality test $p < 0.05$) yields $p < 0.05$.
2. **Co-Primary Safety Non-Inferiority Gate (Pooled Day-2 Pure Tabletop Rest)**:
   - **Evaluation Window**: Strictly **pooled Day-2 Pure Tabletop Rest = Pre-Probe `2.0 min` + Post-Probe `3.0 min` = `5.0 min/subject`** (`60.0 min` total across $n = 12$, cutting single-event Poisson quantization from `0.33/min` to `0.20/min` per subject and `0.017/min` cohort-wide).
   - **Strict Exclusion of Posture Perturbation**: Voluntary arm-posture perturbation / arm lifting is **strictly excluded** from primary Pure Tabletop Rest (subjects rest forearm neutrally on the tabletop throughout both `rest_on`/`rest_off` blocks; the separate `1.0 min` Post-Probe posture perturbation block is logged exclusively as `segment=posture_rest`, `event=posture_rest_on`/`posture_rest_off` and analyzed strictly as a Secondary Robustness Analysis in §2.2 item 4).
   - **Locked Cohort-Mean Point Rule** (after frozen S7 post-processing: activity gate + `k_act = 5` latch + `k_rest = 2` stop):
     $$\text{mean}(\text{FA}_{\text{Coupled}} - \text{FA}_{\text{Static}}) \le +0.50\text{ /min} \quad \mathbf{AND} \quad \text{mean}(\text{FA}_{\text{Coupled}}) \le \max\!\left(2.00\text{ /min},\ \text{mean}(\text{FA}_{\text{Static}})\right)$$
   - **Mandatory Companion Safety Reporting**: Alongside `FA/min`, every cohort and per-subject table reports **`FA / 1,000 s Rest`** (`= FA/min × 1000 / 60`, aligning directly with IROS 2026 `NeuroCommitSSM`) plus paired bootstrap 95% CIs and pooled exact Poisson 95% CIs.
3. **Null-Result Commitment**: If either efficacy or safety fails at $n = 12$, report the null result verbatim without post-hoc threshold tuning or re-testing.

---

## 4. Two-Tier STM32H753ZI Board-vs-PC Reference Specification (B3)

To eliminate the cross-ISA FMA contraction ambiguity observed in `PREREG_R21_ADDENDUM.md` §3 (`298/300 = 99.333%` vs non-FMA x86_64 vs `300/300 = 100.000%` vs FMA-matched x86_64), Gate-3 / R22 locks a **two-tier hardware-parity acceptance spec**:

| Tier | PC Reference Compilation | Required Acceptance Criteria vs Live STM32H753ZI `rx.bin` | Purpose |
| :--- | :--- | :--- | :--- |
| **Tier 1 (Primary)** | **ISA-FMA-Matched C99** (`gcc -Os -mfma -ffp-contract=fast`, matching Cortex-M7 `vfma.f32`) | S7 output command match **`= 100.0%`**, window class agreement **`>= 99.9%`**, continuous margin discrepancy **`max_m100_diff <= 1`** | Verifies zero firmware, concurrency, DMA, or ring-buffer bugs against an IEEE-754 FMA-matched reference. |
| **Tier 2 (Secondary)** | **Cross-ISA Non-FMA C99** (`gcc -O2 -mno-fma -ffp-contract=off`) | S7 output command match **`= 100.0%`**, continuous margin bounds **`median |Δm100| <= 5` AND `P99 |Δm100| <= 50`** *(anchored to measured `T00` 300-window cross-ISA baseline: `298/300 = 99.33%`, `med |Δm100| = 2.0`, `P99 |Δm100| = 37.0`, `max = 98`, `18/18` S7 cmds; 1-ULP near-zero rounding can flip integer ZC/SSC counts by ±1 on isolated windows without altering S7 commands)* | Quantifies cross-ISA rounding sensitivity across non-FMA host architectures without fragile argmax discretization artifacts. |

- **Additional Hardware Regression Checks**: Frozen baseline `s7_4ch_r20` remains bit-exact (`MD5 = a621698bd66f9563357e468d78c5fb7a`); `cble_preempt_test` (51 hooks) and `ldacal_preempt_test` (17 hooks) pass with `0` torn reads; `jacobi_max_sweeps_hit == 0`; FreeRTOS `uxTaskGetStackHighWaterMark` and 7-state `IDD` power/energy (`mW`, `uJ/window`) measured on NUCLEO-H753ZI prior to Gate-3 freeze.

---

## 5. Pre-Session Vision Quality Check (`C'` Guard)

To guarantee zero visual contamination of the sEMG closed-loop decoder while preventing tabletop object misalignment between Day 1 and Day 2:

1. **Strict Pre-Session Execution**: `vision_depth_cluster_ros.py --verify-scene` executes **strictly before** `assist_ros.py` starts, compares the wrist-camera tabletop snapshot against `lab_kit/tabletop_scene.json`, verifies object positions within tolerance, writes the scene verification stamp + `scene_sha256`, and **exits completely**.
2. **Hard Runtime Enforcement**: Throughout all live trials, practice trials, Pre-Probe, and Post-Probe:
   - `vision_enabled: false` is enforced and audited in `assist_ros.py` / `t1_r21.yaml` (`ros_audit_count` verifies zero camera/vision topic subscribers or publishers active during EMG trials).
   - `scene_sha256` of `lab_kit/tabletop_scene.json` is recorded in every trial manifest to guarantee bit-exact tabletop geometry parity across sessions and participants.
