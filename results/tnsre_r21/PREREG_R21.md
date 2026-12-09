# PREREG_R21: 4-Channel Cross-Day sEMG Class-Balanced Log-Euclidean Online Alignment (`CB-LE-Conf`) on STM32H753 + Kinova Gen3

- **Pre-registration Date**: 2026-12-10
- **Authors / Review**: Antigravity + Claude Opus 5.5 (3-round adversarial consensus via `collab-bridge`)
- **Status**: LOCKED BEFORE ANY CONFIRMATORY EVALUATION OR EXTERNAL CONSISTENCY SCORING ON KYRANOU / T00 / LIVE BOARD
- **Units Convention**: Strictly `1 KB = 1024 B`. No unmeasured RAM or latency estimates are asserted as facts; all hardware figures will be measured from `arm-none-eabi-gcc` `.map` files and on-board STM32H753 DWT cycle counters.

---

## 1. Scientific Problem & Honest Literature Positioning

1. **Core Failure Mode (Double Imbalance under Realistic Continuous sEMG)**:
   - In continuous assistive-arm operation, Rest dominates (`T00` measured task segments: `T00_d1_S` 65.7%, `T00_d2_S` 68.7%, `T00_d1_G` 70.3%, `T00_d2_G` 67.6% Rest), and 4-channel inter-class covariance trace ratios span orders of magnitude (dev median: GrabMyo 192.4x all-class / 17.9x active-only; DB6 14.2x all-class / 5.7x active-only).
   - Standard batch or online Riemannian alignment (`Naive-AIRM`) assumes class-balanced streams. Under 30%->85% Rest label shift on dev sets, `Naive-Batch` Rest false-alarm rate increases monotonically to 73.1%-83.0% (GrabMyo) and 76.7%-80.6% (DB6).
   - Euclidean class-balanced alignment (`CB-EA`) corrects frequency skew but remains dominated by high-force gestures and intra-class eigenvalue anisotropy; trace-normalized Euclidean (`CB-EA-TN`) partially compensates total power but not eigenvalue anisotropy.
2. **Honest Novelty Positioning**:
   - Individual building blocks are established prior art: Riemannian alignment / RPA (Barachant 2012, Rodrigues et al. IEEE TSP 2019), Rest-reference alignment (Zanini et al. IEEE TBME 2018), Euclidean Alignment (He & Wu IEEE TBME 2020), embedded multiband Riemannian EEG inference on MCUs (ETH Zurich Wang/Hersche et al.), and label-shift SPD failure in EEG neural networks (SPDIM, ICLR).
   - This study's contribution is **not** a new mathematical theorem, but a principled applied/systems contribution for resource-constrained 4-ch sEMG robotics: (i) exposing and quantifying the Rest-dominated double-imbalance collapse on continuous 4-ch sEMG, (ii) coupling an exact closed-form, iteration-free, $O(1)$-RAM Class-Balanced Log-Euclidean reference tracker (`CB-LE`) with real robot task-completion confirmation events (`Conf`) to break pseudo-label circularity, and (iii) delivering measured STM32H753 hard-real-time deployment and physical Kinova Gen3 cross-day human validation.

---

## 2. Locked Method Specification (`CB-LE-Conf`)

### 2.1 Main Method Choice
- **Main method**: **`CB-LE-Conf`** (Class-Balanced Log-Euclidean Online Alignment driven by confirmed robot hindsight labels, paired with `AIRM-W + MB3-TS30-Iso` 70D OAS-LDA).
- **Rationale**: On dev sets (Appendix A), `CB-LE-Conf` achieved performance comparable to iterative Karcher `CB-ORA-Conf` (GrabMyo 91.29% vs 91.25%; DB6 38.94% vs 38.94%) and is selected strictly for being **exact closed-form, iteration-free, and deterministic-latency** on Cortex-M7.

### 2.2 Locked Signal Processing & Feature Pipeline (MCU-Exact)
- Sampling rate: `2000 Hz`, 4-ch bandpass `10-500 Hz` (4th-order Butterworth SOS), mains notch matched to recording country (`60 Hz` for Taiwan lab / GrabMyo / DB6; **`50 Hz` for UK Kyranou** — locked prior to scoring).
- Window `400` samples (`200 ms`), step `200` samples (`100 ms`), Hamming 512-pt real FFT (`df = 3.90625 Hz`).
- **Four 4x4 SPD matrices per window** (reusing existing 512-pt FFT; zero extra IIR filter banks):
  - Broadband time-domain covariance $C_{\text{bb}}$ (`10-500 Hz`),
  - Three Cross-Spectral Density real-part matrices $C^{(b)} = \mathrm{Re}(\frac{1}{|\Omega_b|}\sum_{f\in\Omega_b} \mathbf{X}(f)\mathbf{X}(f)^H)$ for `Low [10, 90) Hz`, `Mid [90, 200) Hz`, `High [200, 450] Hz`.
- **Feature vector (70D)**:
  - Apply broadband whitening $\tilde{\mathbf{x}} = R_{\text{bb}}^{-1/2}\mathbf{x}$ to raw 4-ch window -> extract `Log-40D` (log on RMS, WL, MAV) -> class-balanced z-score.
  - Project each band $C^{(b)}$ onto tangent space at $R^{(b)}$ -> per-band isotropic Riemannian dispersion scaling (`RPA-2`, 3 x 10D = 30D).
- **Classifier**: Linear OAS-Shrinkage LDA (`70D`, closed-form Chen et al. 2010).

### 2.3 Locked `CB-LE` Online Update & Numerical Safeguards
- Maintain per-class running log-SPD prototypes $\bar{L}_c^{(m)} \in \mathrm{Sym}_4$ ($m \in \{\text{bb}, 0, 1, 2\}$, 10 upper-tri `double` values per matrix) and sample count $n_c$.
- Update step on assigned class $c$: $n_c \leftarrow n_c + 1$, $\eta_c = \max(1/n_c, 0.15)$, $\bar{L}_c^{(m)} \leftarrow (1 - \eta_c)\bar{L}_c^{(m)} + \eta_c \log(C^{(m)})$.
- Balanced reference (strictly closed-form, zero Karcher iterations): over the set $\mathcal{S} = \{c : n_c \ge 1\}$ of seen classes,
  $$\bar{L}_{\text{bal}}^{(m)} = \frac{1}{|\mathcal{S}|}\sum_{c \in \mathcal{S}} \bar{L}_c^{(m)}, \qquad (R_{\text{bal}}^{(m)})^{-1/2} = \exp\!\left(-\tfrac{1}{2}\bar{L}_{\text{bal}}^{(m)}\right).$$
- **Source-Target Symmetry**: Source (Day-1) references are computed with the **exact same class-balanced Log-Euclidean formula** across all $K$ Day-1 classes.
- **Unseen-Class & Cold-Start Fallback**: Classes with $n_c = 0$ are excluded from $\mathcal{S}$. While $|\mathcal{S}| < 3$ (or when zero confirmed updates occur), the pipeline strictly falls back to the `Static` Day-1 reference.
- **Numerical Safeguards (Locked for Both PC & STM32H753 `double` FPU)**:
  - SPD regularization before `log`: $C_{\text{reg}} = C + (\epsilon_{\text{rel}}\,\mathrm{tr}(C) + \epsilon_{\text{abs}}) I_4$ with $\epsilon_{\text{rel}} = 10^{-4}$, $\epsilon_{\text{abs}} = 10^{-15}$.
  - Eigenvalue floor inside `sym_func`: $\lambda_i \leftarrow \max(\lambda_i, 10^{-12})$.
  - 4x4 cyclic Jacobi: `double` precision, max sweeps = `32`, stopping threshold $\sum_{p<q} A_{pq}^2 < 10^{-28}$.
  - Matrix exponential clamp: exponents clamped to `[-40.0, 40.0]`.

### 2.4 Operational Definition of `"Conf"` in Live Robot Closed Loop
- Rest windows are identified by the activity gate (MAV sum threshold; online adaptive `30th percentile * 1.45` after $\ge 5$ blocks, Day-1 gate prior to 5 blocks) and update Rest prototype $c = \text{Rest}$ directly.
- Active gesture segments receive a confirmed label (`RTL_LABEL_RANGE` / `labeler.py`) **iff ALL hold**:
  1. Frozen S7 decision chain (activity gate + margin/latch) emitted a non-Rest robot command;
  2. The robot task primitive (approach/pick/place step) completed without user undo, abort, or opposite-direction override;
  3. The segment windows remain inside the `RTL_HIST` hindsight ring buffer (`25.6 s` at `RTL_HIST=256`, `60 s` at `RTL_HIST=600`).
- **MNAR Fidelity**: Active user attempts misclassified or gated as Rest trigger no robot command and therefore receive **no** confirmed active label.
- **Required Live Diagnostics**: Report actual confirmation rate (% of intended active attempts confirmed), confirmation apply latency (s), and fallback duration (% of session in `Static` fallback).

---

## 3. Dataset Hierarchy, Hypotheses & Statistical Rules

### 3.1 Strict Separation of Data Roles (Zero Contamination)
1. **Development Set (SEALED — No Further Tuning)**: GrabMyo (`N=43`, Days 1/8/29) and NinaPro DB6 (`N=10`, 5 days x 2 sessions). All hyperparameters above were locked here; all explored variants are disclosed in Appendix A.
2. **External Consistency Check (Disclosed Prior Use in Reports 24-27)**: Kyranou (`N=8` intact subjects, 2 days x 2 sessions x 5 arm postures, Delsys Trigno 2 kHz, 6 grasps). Previously used for 8-ch LDA/leaf checks in reports 24-27 (never for Riemannian/MB3/CB-LE).
   - **Pre-locked protocol**: 50 Hz mains notch; natural session Rest proportion (no artificial Rest resampling); primary 4-ch subset `[0, 2, 4, 6]` (ring-1 symmetric) + single pre-locked asymmetric 4-ch subset `[0, 1, 4, 5]`; cross-day evaluation strictly controls posture (same-posture cross-day `Day 1 -> Day 2` averaged across all 5 postures P1-P5, plus cross-posture descriptive breakdown).
   - **Reporting**: Effect sizes and 95% CIs only (consistency & direction check, NOT confirmatory p-values).
3. **Engineering Validation (`n=1`, Descriptive Only)**:
   - Existing `T00_d1_S/d2_S` (same-day 25-min re-donning, 4 target muscles, `n=1`; explicitly labeled same-day re-donning, NOT cross-day).
   - Upcoming `T00_d3+` (author's new real cross-day recordings $\ge 24\text{ h}$ apart with live STM32H753 + Kinova Gen3 closed loop, `n=1`).
   - **Reporting**: Descriptive Active Balanced Accuracy, real frozen-S7 `FA/min`, and block-bootstrap 95% CIs (zero subject-level p-values).
4. **Confirmatory Hypothesis-Testing Dataset (Future Post-IRB Real-Hardware Multi-Participant Study)**:
   - Healthy adults performing real cross-day ($\ge 24\text{ h}$, self re-donned 4-ch Delsys Avanti on 4 target forearm muscles) closed-loop Kinova Gen3 pick-and-place under natural Rest proportion (no resampling; actual Rest % reported).
   - **Sample size**: Target **$n = 12$** (minimum $n = 10$). Single primary one-sided paired test at $\alpha = 0.05$: at dev $d_z = 0.75$ (GrabMyo), $n = 12$ provides ~80% power ($n = 10$ provides ~72% power; if shrunk to $d_z = 0.65$, power at $n=12$ is ~68% and will be reported honestly).

### 3.2 Confirmatory Test (T1) & Secondary Estimation Analyses (Post-IRB Study Only)
- **Single Primary Confirmatory Test (T1: `CB-LE-Conf` vs `Static`)**:
  - **Primary efficacy endpoint**: Active-class Balanced Accuracy (Day 2 held-out / closed-loop test). Pass iff point estimate $\ge +2.0\text{ pp}$ **AND** one-sided paired $t$-test (or Wilcoxon if Shapiro-Wilk $p < 0.05$) $p < 0.05$.
  - **Co-primary safety non-inferiority gate**: After frozen S7 post-processing (`gate + k5 + stop k2`), `FA/min` worsening (`CB-LE-Conf - Static`) $\le +0.5\text{ /min}$ **AND** absolute `FA/min` $\le 2.0\text{ /min}$ (matching frozen 11/24 S7 rule).
  - **Both** efficacy and safety non-inferiority must pass for T1 to pass.
- **Secondary Estimation-Only Analyses (No Confirmatory Alpha Spending; Effect Size + 95% CI Only)**:
  - `CB-LE-Conf` vs `CB-EA-Conf` (2x2 matched-label geometry comparison), `CB-EA-TN-Conf`, `CB-ORA-Conf` (Karcher $L=5$), `Rest-Ref-Z`, `AR-ORA`, `Naive-Batch/Online`.
  - Representation check: `70D (AIRM-W + MB3-TS30-Iso)` vs `50D (R20)` (plus TOST equivalence bounds $\pm 1.0\text{ pp}$).
  - Coupled closed loop: `CB-LE-Conf` + existing `SoftBayes OAS-LDA` update under 35.21 confirm-error & systematic pair-confusion stress test.
- **Null-Result Commitment**: If T1 fails on the confirmatory dataset, report the null result verbatim; no post-hoc variants will be tuned or re-tested on the confirmation set.

---

## 4. STM32H753 Hardware Verification & Safety Protocol

- **Frozen Firmware Protection**: Frozen tag `rtl_task_s7f` (commit `37ac42a`, `26,056 B`, md5 `4d60a4f38b54c83d341f5f33c355bd9e`) and `s7_4ch_r20` are NEVER modified. All new code lives strictly behind opt-in compile flag `-DRTL_CB_LE=1` (preset `s7_4ch_r21`).
- **Required Measurements (Measured, Never Estimated)**:
  1. Exact Flash & AXI SRAM from `blink.map` (`1 KB = 1024 B`) for both `K=7` and `K=9`.
  2. On-board STM32H753 DWT CPU cycle count and microsecond latency for: (a) per-window inference (4-ch whitening + FFT 3-band CSD + 3x 4x4 tangent + 70D OAS-LDA), (b) single `CB-LE` prototype update + reference recomputation.
  3. **Board-vs-PC Acceptance**: Window-level prediction agreement $\ge 99.5\%$ AND S7 output command event agreement $= 100\%$ (plus report max numerical discrepancy).
  4. FreeRTOS preemption / latency invariance test (`ldacal_preempt_test`).
- **Board Restoration Rule**: Record current firmware state before flashing `s7_4ch_r21` benchmark build; after completing measurements, **reflash frozen `rtl_task_s7f` and verify image MD5 matches `4d60a4f38b54c83d341f5f33c355bd9e`**.

---

## Appendix A: Complete Disclosure of Exploratory Development Variants (GrabMyo N=43, DB6 N=10)

All variants tested during exploratory development (`src/tnsre_algo_bench.py`, `src/dev_cb_ora_pilot.py`, `src/dev_cb_ora_diag.py`) prior to locking this pre-registration:
1. Feature/classifier sweep (18 variants): `Base-40D`, `Log-40D(R16)`, `Log40D+LogC(R4)`, `EA-Log40D`, `AIRM-W-Log40D`, `TS-10D(AIRM)`, `R20:Log40+TS10`, `R20-Iso(RPA2)`, `AIRM-W+TS10`, `MB2-TS20(CSD)`, `MB3-TS30(CSD)`, `MB3-TS30-Iso`, `MB2-Herm32`, `AIRM-W+MB3-Iso`, `MB3+O4-Proc`, `MB3+Tan-Proc`, `MB3-CosLDA`, `MB3-RDA(0.2)`, `AIRM-W+MB3-RDA(0.2)`.
2. Online alignment & label-shift sweep (14 variants): `Static`, `Naive-Batch70`, `Naive-Online70`, `Rest-Ref`, `Rest-Ref-Z`, `AR-ORA`, `CB-EA-Pseudo`, `CB-EA-TN-Pseudo`, `CB-LE-Pseudo`, `CB-ORA-Pseudo`, `CB-EA-Conf`, `CB-EA-TN-Conf`, `CB-LE-Conf`, `CB-ORA-Conf`, `Oracle-CB-ORA`.
3. Hindsight anti-poisoning sweep (exploratory, NOT promoted to confirmatory T1): `Unsup-TTA`, `Hindsight-Naive`, `Hindsight-SoftBayes`, `Hindsight-DualGate`, `Hindsight-AdaptGate`.
