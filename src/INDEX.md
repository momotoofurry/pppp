# src/ 檔案索引（自動產生，請勿手改）

由 `python3 tools/gen_src_index.py` 產生。檔案一律不搬動（腳本彼此 import，`report.md` 也引用這些路徑）；
這份索引只標出哪些屬於現行 R21 主線。

- **R21 主線**：檔名含 `r21`，或在 `README.md`、`ARCHITECTURE.md`、`docs/design/PROBLEM_DEFINITION_R21.md`、`results/tnsre_r21/*.md`、`lab_kit/SOP_Kinova_R21.md` 中被提到，以及它們的測試檔與 `.c` 對應的 `.h`。
- **R21 依賴的模組**：主線程式 import（遞移）的模組與其測試，例如 `profile_guard.py`、`scenes.py` 與部分早期分析模組；刪掉或改動會影響主線。
- **歷史／其他**：早期隨機森林、收縮 LDA、S7／R20 自我測試、模擬與探索腳本；保留供重現 `report.md` 的結果。
- 共 347 個檔案：R21 主線 55、R21 依賴 37、歷史／其他 255。同一資料夾內依最後修改日期由新到舊。

## R21 主線

### `src/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `board_replay_s7_r21.py` | 2026-12-17 | PREREG_R21 2 kHz Real-Time STM32H753ZI Board Replay & Timing Verification (s7_4ch_r21_k9, 70-D CB-LE). |
| `r21_coupled_2x2_ablation.py` | 2026-12-17 | Mechanistic 2x2 Coupled Ablation + CB-LE-Pseudo Comparison (Phase 2: A2 / B2). |
| `r21_gate3_stats.py` | 2026-12-17 | Gate-3 / R22 Statistical & Safety Evaluation Suite (PREREG_GATE3_DRAFT v0.3). |
| `r21_score_session.py` | 2026-12-17 | PREREG_GATE3 T1 scoring of ONE subject: Day-1 + Day-2 lab files -> the per-subject T1 record (Static vs Cou... |
| `r21_t00_eval.py` | 2026-12-17 | PREREG_R21 Engineering Validation on Real 4-Muscle Continuous Stream: T00_d1_S -> T00_d2_S. |
| `test_r21_score_session.py` | 2026-12-17 | src/r21_score_session.py: window rules on a synthetic clock, then the whole chain on the author's real 11/23 |
| `check_cble_c.py` | 2026-12-10 | PREREG_R21 PC C-vs-Python Numerical Tolerance & Decision Agreement Verification. |
| `dev_cb_ora_diag.py` | 2026-12-10 | DEV-ONLY Diagnostic Suite (Claude Opus 5.5 Round-2 Requirements) on GrabMyo (N=43) & DB6 (N=10). |
| `dev_cb_ora_pilot.py` | 2026-12-10 | DEV-ONLY Exploratory Pilot on GrabMyo (N=43, Days 1/8/29, 4-ch [0,2,4,6], G7). |
| `r21_kyranou_eval.py` | 2026-12-10 | PREREG_R21 Section 3.1 Pre-Locked External Consistency Check: Kyranou (N=8, Sci Data 2025). |
| `tnsre_algo_bench.py` | 2026-12-10 | IEEE TNSRE MCU-Deployable Cross-Day 4-ch sEMG Algorithm Benchmark. |

### `src/assist/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `audit_r21_s3_details.py` | 2026-12-17 | Claude Review Audits #7 & #9: |
| `conf_sm.py` | 2026-12-17 | Segment-level Confirmed Robot Hindsight (Conf) State Machine for PREREG_R21 (CB-LE-Conf). |
| `test_conf_sm.py` | 2026-12-17 | S1 Go/No-Go property & unit tests for src/assist/conf_sm.py. |
| `verify_r21_closed_loop.py` | 2026-12-17 | Stage S3 Go/No-Go Closed-Loop Real-EMG Verification (s7_4ch_r21_k9 + conf_sm + ModeAssist crowded12). |
| `closed_loop_fw.py` | 2026-12-10 | Closed-loop pick-and-place with the REAL firmware and hindsight labels (report 35.83): the simulated user of |
| `modes.py` | 2026-12-09 | Two-mode control for continuous pick-and-place with 4 wrist directions (report 35.63, 2026-11-19). |
| `kin.py` | 2026-11-28 | Kinova Gen3 7-DoF kinematics from the URDF that ros2_kortex ships (kortex_description/robots/gen3_2f85.urdf; |
| `modes_test.py` | 2026-11-25 | Scripted scenario for modes.py (report 35.63): every step checks the mode / phase it should be in, and the ... |
| `labeler.py` | 2026-11-19 | Online hindsight task labels for the two-mode assist (report 35.71): the 35.70 rule agree2_t6, run while th... |
| `labeler_test.py` | 2026-11-19 | labeler.py (online, 35.71) must give exactly the labels of label_sim2.agree2 with N = 6 (offline, 35.70) on... |
| `modes_assist_test.py` | 2026-11-19 | Checks of the 35.67 mode-1 steering (modes.py rule 'mix' and the assist exit), in a scene built for each case. |

### `src/c/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `cb_le.c` | 2026-12-17 | PREREG_R21 (+ Addendum): Class-Balanced Log-Euclidean Online Alignment (CB-LE) implementation. See cb_le.h. |
| `cb_le.h` | 2026-12-17 | PREREG_R21 (+ Addendum): Class-Balanced Log-Euclidean Online Alignment (CB-LE) for 4-ch MCU sEMG. |
| `app_rt_lda.c` | 2026-12-13 | LDA main line on the board (exploratory, report 35.14; NOT the frozen firmware): rt_lda.c on the HAL board ... |
| `app_rt_rtos.c` | 2026-12-13 | LDA main line on FreeRTOS (report 35.36; exploratory, NOT the frozen firmware): rt_lda.c on the HAL board l... |
| `rt_lda.c` | 2026-12-13 | Real-time loop of the LDA main line. See rt_lda.h. |
| `cble_preempt_test.c` | 2026-12-10 | Preemption / Torn-Read & Session-Reset Test for PREREG_R21 CB-LE (cb_le.c). |
| `decision.c` | 2026-12-10 | Low-confidence rejection + k-window agreement. See decision.h. |
| `features.c` | 2026-12-10 | Streaming EMG feature extraction, float32, static memory only. See features.h. |
| `features.h` | 2026-12-10 | Streaming EMG feature extraction for the MCU (8 channels, 2 kHz), float32, static memory only. |
| `rt_lda.h` | 2026-12-10 | Real-time loop of the LDA main line for route B (samples arrive over the serial link), portable C. |
| `ldacal.c` | 2026-12-05 | Per-session LDA re-calibration, static memory only. See ldacal.h. |
| `ldacal.h` | 2026-12-05 | Per-session LDA re-calibration from labelled windows, static memory only (exploratory, report 35.10; NOT part |
| `riemann4.c` | 2026-12-05 | 4x4 SPD Riemannian geometry for MCU. See riemann4.h. |
| `riemann4.h` | 2026-12-05 | 4x4 SPD Riemannian geometry (AIRM geometric mean + tangent space log map) for MCU, static/stack only (Repor... |
| `decision.h` | 2026-11-25 | From RF votes to robot commands: low-confidence rejection + k-window agreement (portable C, no state but |
| `ldacal_preempt_test.c` | 2026-11-25 | report 35.103: does a reader that preempts ld_fit see a whole model? |

### `src/pc/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `day2_reload.py` | 2026-12-17 | Day-2 Zero-Flash Exact Model Reload & Option (b) Fingerprint Verification (PREREG_R21). |
| `test_day2_reload_live.py` | 2026-12-17 | day2_reload.py live path without hardware: a fake MCU on a fake serial port (SOP_Kinova_R21.md 2.5 / 3.2). |
| `test_sop_commands.py` | 2026-12-17 | Every command in lab_kit/SOP_Kinova_R21.md must still match the code: the scripts exist, every --flag the SOP |
| `run_probe_cues.py` | 2026-12-15 | 100% Read-Only Day-2 Pre-Probe / Post-Probe Cue Timer (PREREG_R21 / Gate-3). |
| `test_protocol_r21.py` | 2026-12-13 | S0 Go/No-Go unit test for src/pc/protocol.py against real C firmware (s7_4ch_r21_k9). |
| `TrignoBridge.cs` | 2026-12-10 | Route B on the lab PC without installing anything: one .exe built with the C# compiler that ships with Windows |
| `protocol.py` | 2026-12-10 | PC side of the serial protocol of src/c/protocol.h, src/c/rt.h, and src/c/rt_lda.h (standard library only). |
| `TaskScreen.cs` | 2026-11-24 | Cue screen of PROTOCOL.md sections 4.1, 5 and 6 for one condition (subject x day x condition), built like |
| `udp_tcp_relay.py` | 2026-11-24 | Board commands from TrignoBridge (Windows) to src/pc/sim/assist_ros.py board (WSL), report 35.82. |

### `src/pc/s7_test/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `loop_jitter.py` | 2026-12-17 | Control-computer timing check (reports 35.92-35.93): a 100 Hz sleep loop for N s, on two clocks: |
| `r21_mock_driver.py` | 2026-12-10 | Stage S4 mock board+user driver for assist_ros.py board --profile t1_r21 + kinova_trials.py --profile t1_r21. |
| `r21_mock_rehearsal.sh` | 2026-12-10 | Stage S4 headless ROS 2 rehearsal: kortex_bringup fake hardware + assist_ros.py board --profile t1_r21 |

### `src/pc/sim/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `assist_ros.py` | 2026-12-17 | Assist demo on the simulated Gen3 in RViz (report 35.57): wrist-direction commands + assist.py drive the arm. |
| `kinova_trials.py` | 2026-12-17 | Trial logger for the real-arm study (report 35.101; lab_kit/legacy/r20_kinova/實驗設計_Kinova實機.md; current: la... |
| `kinova_trials_test.py` | 2026-12-17 | 35.101: kinova_trials.py logic without ROS: a scripted fake assist_ros answers the resets and plays task ev... |
| `mujoco_r21_demo.py` | 2026-12-16 | MuJoCo R21 sEMG Shared-Autonomy Tabletop Demo (Kinova Gen3 7-DoF + Robotiq 2F-85). |
| `vision_depth_cluster_ros.py` | 2026-12-11 | Tag-free wrist RGB-D pure-depth object pose publisher for Kinova Gen3 shared autonomy. |

## R21 依賴的模組

### `src/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `selftest_analysis.py` | 2026-12-17 | Self-test analysis (report 35.35): do task labels help LATER commands of the SAME donning when the gestures... |
| `selftest9_analysis.py` | 2026-11-24 | Self-test with the 9 directional gestures (report 35.45, 35.48, 35.49; 2026-11-17): how many gestures can 4... |
| `lda_context2.py` | 2026-11-13 | How good does the task's feedback have to be? Robustness of the labels from the interaction (report 35.16). |
| `lda_robust.py` | 2026-11-13 | A learning rule that tolerates wrong labels from the interaction (report 35.17). PC only, exploratory. |
| `task_sim.py` | 2026-11-13 | Closed-loop pick-and-place simulation: the labels come from the TASK, not from an oracle (report 35.17). |
| `task_sim2.py` | 2026-11-13 | Proposed method on the closed-loop task simulation (report 35.18): task-guided intent inference with soft |
| `check_rt_lda.py` | 2026-11-12 | Real-time loop of the LDA main line (src/c/rt_lda.c) on the PC, driven with recorded raw EMG through the se... |
| `lda_anchor.py` | 2026-11-12 | LDA comparators for the per-session update (report 35.9): what does the classic short re-calibration of an ... |
| `leaf_external.py` | 2026-11-12 | Leaf refresh and anchor counters on the Kyranou 2025 recordings (external_check.py): a real re-donning (day... |
| `leaf_guard.py` | 2026-11-12 | Protection for the anchor counters (report 35.8): can the worst case right after learning the start-up sequ... |
| `leaf_sweep.py` | 2026-11-12 | Leaf refresh: label-free adaptation of the forest WITHOUT a sample buffer, K-Means or new trees, and a star... |
| `external_check.py` | 2026-11-02 | External validation on Kyranou, Szymaniak, Nazarpour, Sci Data 2025 (Dryad doi:10.5061/dryad.8sf7m0czv), as |
| `stress_check.py` | 2026-10-30 | Test B (VALIDATION_PLAN.md 4B): the firmware under stress on the development data (arm_position, 20 subject... |
| `check_adapt_c.py` | 2026-10-27 | PC check of the new firmware chain against Python: start-up alignment + class-balanced z-score update |
| `check_selfcal_c.py` | 2026-10-27 | End-to-end check of the on-device self-calibration firmware logic (src/c/selfcal.c) on the PC. |
| `zscore_sweep.py` | 2026-10-27 | Online update of the z-score statistics (label-free feature-statistics alignment) with and without self-cal... |
| `shift_sweep.py` | 2026-10-25 | Electrode rotation by one position (45 degrees on an 8-electrode ring): does self-calibration recover, and ... |
| `c_tsne.py` | 2026-10-24 | ctypes wrapper for the C Barnes-Hut t-SNE (src/c/tsne.c), a drop-in for sklearn TSNE in manifold_clustering. |
| `c_train.py` | 2026-10-19 | ctypes wrappers for the C tree trainer (src/c/rf_train.c) and K-Means (src/c/kmeans.c). |
| `check_features_c.py` | 2026-10-19 | C feature extraction (src/c/features.c, float32, streaming) vs the upstream features, on the raw EMG. |
| `export_c.py` | 2026-10-19 | Stage 3.1: export candidate RF configurations to C headers, plus test data and Python references. |
| `pipeline.py` | 2026-10-19 | Fast re-implementation of the upstream one-shot pipeline (prune + append, no self-calibration). |
| `selfcal_sweep.py` | 2026-10-19 | Self-calibration accuracy of compressed RF configurations (arm_position, 20 subjects x 11 blocks). |
| `rf_size.py` | 2026-10-17 | Shared helpers: flat tree representation, depth truncation, compaction and byte-size model. |

### `src/assist/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `scenes.py` | 2026-12-17 | Task scenes for the arm (report 35.101): object centres and shelf-top centres in the robot base frame (m). |
| `test_profile_guard.py` | 2026-12-17 | Unit tests for src/assist/profile_guard.py (t1_r21 SHA-256, CLI guard, ROS 2 start/end node/topic audit). |
| `profile_guard.py` | 2026-12-11 | Frozen profile loader, SHA-256 manifest builder, git clean-tree guard, and ROS 2 graph auditor. |
| `grasp_pose.py` | 2026-12-09 | 3D PCA object orientation & automatic upright/lying grasp pose selector for Kinova Gen3 + Robotiq 2F-85. |
| `manual.py` | 2026-11-28 | Standard manual mode-switching baseline for RQ4 (no auto-lock, no alignment, no steering assist). |
| `smoother.py` | 2026-11-28 | Cartesian velocity smoother (trapezoidal acceleration / stop-deceleration limiter) for smooth real-arm motion. |
| `assist.py` | 2026-11-24 | Shared-autonomy assist for wrist-only EMG control of an assistive arm (report 35.57 / 35.58, 2026-11-18; pr... |
| `label_sim.py` | 2026-11-19 | Task labels from the two-mode assist, in simulation (report 35.65). |
| `label_sim2.py` | 2026-11-19 | Hindsight task labels under harder user behaviour, and a stricter rule (report 35.70). |
| `modes_sim.py` | 2026-11-19 | Pick-and-place with the two-mode control (modes.py) under classifier errors (report 35.63). |
| `natural_start.py` | 2026-11-19 | A natural start posture for the assist demo (report 35.72). |
| `assist_sim.py` | 2026-11-18 | Does the assist help when the classifier makes mistakes? A simulated user picks one of 3 objects on a table |

### `src/pc/sim/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `grip_check.py` | 2026-11-25 | Gripper feedback for the real arm (report 35.107): did the Robotiq 2F-85 close on an object, or on air? |

## 歷史／其他

### `src/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `selftest_fake.py` | 2026-12-17 | Synthetic self-test sessions for a dry run of src/selftest_analysis.py (report 35.35). NOT data of a person... |
| `plot_feature_space_slide.py` | 2026-12-07 | Publication-grade 4ch sEMG feature-space distribution figure for NYCU Progress Report slide. |
| `check_firmware_v2.py` | 2026-12-05 | Comprehensive C99 vs Python verification for Firmware v2 upgrades: |
| `zero_cue_continual_db6.py` | 2026-12-05 | 10x Research Experiment: Zero-Cue Lifetime On-Device Self-Healing sEMG Interface |
| `zero_cue_continual_db6_strict.py` | 2026-12-05 | Reviewer-Proof Strict Benchmark on NinaPro DB6 (10 subj x 10 sessions, 4ch [0,2,4,6], 8 classes): |
| `zero_cue_continual_grabmyo.py` | 2026-12-05 | Multi-Dataset Replication: Zero-Cue Lifetime Continual sEMG (AR-RHCL) on GRABMyo |
| `cnn1d_compare_4ch.py` | 2026-12-04 | 4-channel raw-waveform 1D-CNN (TinyML scale, ~11.2K params) vs s7_4ch_r20 (Log40D+TS10 + AIRM + OAS-LDA) |
| `board_replay_s7_r20.py` | 2026-12-03 | 2 kHz real-time STM32H753 board replay & timing verification for s7_4ch_r20 (50-D). |
| `check_rt_s7_r20.py` | 2026-12-02 | PC bit-exact verification of the next-gen 4ch+R16+R20 firmware (preset s7_4ch_r20: |
| `gate_hysteresis_explore.py` | 2026-11-28 | Exploratory Schmitt-trigger (hysteresis) activity gate sweep on 11/23 S7 recordings (T00_d1_G, T00_d2_G). |
| `riemann_grabmyo.py` | 2026-11-28 | Cross-day public dataset validation on GrabMyo (43 participants, Days 1 / 8 / 29, G7 = 7 classes, 4 channels). |
| `riemann_r20.py` | 2026-11-28 | Report 35.110, R20 pre-registered evaluation (results/riemann_110/PREREG_R20.md): |
| `check_ldacal_preempt.sh` | 2026-11-25 | report 35.103: readers (the classifier) running in the middle of ld_fit must see a whole model, and a faile... |
| `check_rt_s7.py` | 2026-11-25 | The S7 firmware rule (report 35.78: RTL_SET_CLASSES 0x1CF, RTL_SET_GATE 50 mode 2, k 5; |
| `hum_abs.py` | 2026-11-25 | Report 35.106: the absolute 60 Hz hum estimate the MCU can compute from features.c's PSD, in uV. |
| `hum_combo_106.py` | 2026-11-25 | Report 35.106: R19's label-gate rule on the 11/23 days (development, sets nothing new): flag a window if on... |
| `hum_explore_105.py` | 2026-11-25 | Report 35.105, EXPLORATORY (after R18 failed; not a decision): an absolute hum estimate from the same PSD. |
| `hum_gate_r18.py` | 2026-11-25 | Report 35.105, rule R18 (results/hum_105/PREREG_R18.md): can the MCU flag 60 Hz hum from the PSD it already... |
| `hum_gate_r19.py` | 2026-11-25 | Report 35.106, rule R19 (results/hum_106/PREREG_R19.md): the absolute 60 Hz gate, judged on the S7 days. |
| `hum_levels_106.py` | 2026-11-25 | Report 35.106: hum levels (calibrated estimate, fundamental) on the 11/23 days, to set R19's threshold. |
| `structure_r16.py` | 2026-11-25 | Report 35.97, rule R16 (results/structure_97/PREREG_R16.md): front-end changes derived from the structure o... |
| `structure_r16_db6.py` | 2026-11-25 | Report 35.97, R16b (results/structure_97/PREREG_R16.md addendum): log of the amplitude features on NinaPro ... |
| `structure_r17.py` | 2026-11-25 | Report 35.98, rule R17 (results/structure_97/PREREG_R17.md): OAS shrinkage with the Kish effective sample size |
| `selftest_quality.py` | 2026-11-24 | Data quality of one self-test recording (6- or 9-gesture), run right after copying it (report 35.53, 2026-1... |
| `selftest_s7_decide.py` | 2026-11-24 | S7 decision-rule sweep on the two self-test donnings (offline, cue model = cued pass only, never updated). |
| `selftest_s7_prereg.py` | 2026-11-24 | S7 confirmation recordings (report 35.81; rules FROZEN on 2026-11-24, report 35.86: the user asked Claude t... |
| `grabmyo_coupled.py` | 2026-11-20 | Hindsight labels coupled to the decoder's own errors, GrabMyo days 1 / 8 / 29, 43 people, G5 (report 35.73 B). |
| `ldacal_precision.sh` | 2026-11-20 | Build and run the float32 accumulation check (report 35.73). Run from the repo root (WSL). |
| `grabmyo_simlabels.py` | 2026-11-19 | Do the assist's hindsight task labels help the board's cross-day accumulation? GrabMyo days 1 / 8 / 29, 43 ... |
| `latency_stop.py` | 2026-11-19 | How fast can the arm start and STOP? Ozdemir 2022, 40 people, 4 sensors on targeted muscles (report 35.69). |
| `grabmyo_labels.py` | 2026-11-18 | Which labels of use add to the board's per-donning accumulation, across days? GrabMyo days 1 / 8 / 29, 43 p... |
| `latency_sweep.py` | 2026-11-18 | Accuracy vs latency of the board's real-time decision (report 35.54, 2026-11-18). |
| `db2_soft_sim.py` | 2026-11-17 | NinaPro DB2 Exercise B: do task soft labels help the 9 directional gestures after a short cued pass? |
| `db2_wrist_sim.py` | 2026-11-17 | NinaPro DB2 Exercise B (file S<s>_E1_A1.mat) as a stand-in for the 9-gesture self-test (report 35.46, 2026-... |
| `grabmyo_combine.py` | 2026-11-17 | combine the per-subject lines of the 4 GrabMyo runs: mean per condition and day, and paired differences on ... |
| `grabmyo_crossday.py` | 2026-11-17 | GrabMyo (PhysioNet 1.1.0): per-donning short calibration, accumulation across donnings and task soft labels |
| `ozdemir_sim.py` | 2026-11-17 | Ozdemir et al. 2022 (Data in Brief 41:107921; Mendeley 10.17632/ckwc76xr2z.2): 4 sensors on targeted forear... |
| `task_sim7.py` | 2026-11-15 | Soft-label forms on the closed-loop task simulation (report 35.41). PC only. |
| `board_replay_lda.py` | 2026-11-14 | LDA main line on the board (report 35.14): recorded raw EMG streamed to the NUCLEO-H753ZI over the ST-LINK |
| `check_mlp_bench.py` | 2026-11-14 | PC side of the on-board MLP vs LDA timing (src/c/mlp_bench.c, src/c/mlp.c; report 35.39). Exploratory. |
| `nn_compare.py` | 2026-11-14 | A small neural network against the shrinkage LDA on real cross-session data (NinaPro DB6), report 35.38. |
| `check_rt_gate.py` | 2026-11-13 | Activity gate in the real-time loop (RTL_SET_GATE in src/c/rt_lda.c) against a float64 re-statement. |
| `check_rt_task.py` | 2026-11-13 | Task labels in the real-time loop (RTL_TASK_LABEL in src/c/rt_lda.c) on the PC, against a float64 re-statem... |
| `check_soft_c.py` | 2026-11-13 | Soft task labels in the C LDA module (ld_soft_q, ld_decay, ld_add_soft in src/c/ldacal.c) against the float64 |
| `db6_adj.py` | 2026-11-13 | Is the task-label gain on NinaPro DB6 only time adjacency? (report 35.32). PC only, exploratory. |
| `db6_features.py` | 2026-11-13 | NinaPro DB6 (Palermo et al. 2017): C features of the first electrode ring, streamed over each whole session... |
| `db6_sim.py` | 2026-11-13 | Real re-donning on public data: NinaPro DB6 (Palermo et al. 2017), report 35.31. PC only, exploratory. |
| `lda_context.py` | 2026-11-13 | Labels from the interaction instead of a cued start-up sequence (report 35.15): a first look, PC only. |
| `task_sim3.py` | 2026-11-13 | Does the task-label method only work in the task it was designed for? Weaker task structure (report 35.19). |
| `task_sim4.py` | 2026-11-13 | CIIL comparators and wrong task labels on the closed-loop task simulation (report 35.20). PC only, explorat... |
| `task_sim5.py` | 2026-11-13 | Two follow-ups of task_sim4.py (report 35.20): wrong labels that CONFIRM a wrong action, and the activity-gate |
| `task_sim6.py` | 2026-11-13 | Published baselines from the papers themselves (report 35.30). PC only, exploratory. |
| `check_lda_bench.py` | 2026-11-12 | PC reference for the on-board timing of the LDA re-calibration (src/c/lda_bench.c; exploratory, report 35.10). |
| `check_ldacal_c.py` | 2026-11-12 | C LDA re-calibration (src/c/ldacal.c, float32) against its float64 reference (lda_anchor.OasLDA): predictio... |
| `check_leaf_bench.py` | 2026-11-12 | Data and PC reference for the on-board timing of the leaf counters (src/c/leaf_bench.c; exploratory, report... |
| `lda_main.py` | 2026-11-12 | Settings of the LDA main line (report 35.11): which start-up sequence, which z-score, and can it reject? |
| `lda_reject.py` | 2026-11-12 | Rejection rule for the LDA main line (report 35.12). PC only; model = the MCU form (ldacal.c math), setting |
| `leaf_prior.py` | 2026-11-12 | Prior strength of the anchor counters (leafcal.c rule): which prior r, and how bad is the worst case? (repo... |
| `check_leafcal_c.py` | 2026-11-11 | C leaf counters (src/c/leafcal.c) against the Python prototype (leaf_sweep.py, LAonly_a8_za and its _k vari... |
| `check_decision_robot_map.py` | 2026-11-09 | Check for decision_robot_map.py. |
| `decision_robot_map.py` | 2026-11-09 | Proposed robot gesture map (PC-side remap, firmware unchanged): command-level offline replay. |
| `check_rejection_summary.py` | 2026-11-08 | Check src/rejection_summary.py on a hand-made session whose answers are known (no hardware, standard library). |
| `rejection_summary.py` | 2026-11-08 | Rejection and accuracy per condition from one session's board log and its TaskScreen files (T00, pilot, stu... |
| `check_decision_props.py` | 2026-11-07 | The proved properties of decision.c (thesis 3.8, report 29) checked on the C implementation with recorded v... |
| `param_math.py` | 2026-11-07 | Numbers behind the parameter derivations of thesis 3.11 (report 30). Recorded votes / closed forms only, no... |
| `power_sim.py` | 2026-11-07 | Power of the two candidate primary endpoints (report 31; for the sample-size talk with the advisor), simula... |
| `update_gate.py` | 2026-11-07 | Label-free update gate: can the board tell, without labels, that it should NOT self-calibrate now? (report 32) |
| `vote_margin.py` | 2026-11-07 | Vote margins of the 100-tree forest (thesis 3.6.5, report 30): how many predictions one self-calibration ca... |
| `check_commands_board.py` | 2026-11-06 | Board vs PC commands for a board replay (pilot-freeze-5: Lateral = home). |
| `check_decision_home.py` | 2026-11-06 | pilot-freeze-5 check: Lateral = home in decision.c (dc_class_command) against the Python re-implementation. |
| `decision_home_rate.py` | 2026-11-06 | How well each gesture produces its own command at the firmware setting (tau 0.6, k 3), Lateral = home inclu... |
| `eval_decision.py` | 2026-11-06 | Majority smoothing + low-confidence rejection (src/c/decision.c), replayed on the 20 recorded subjects. |
| `channel_nested.py` | 2026-11-05 | Nested re-test of "6 channels are as good as 8" (report 27.2). |
| `plot_pareto.py` | 2026-11-05 | Thesis figure (report 27.4): why 100 trees / depth 10 / int16 and a 375-row buffer with <= 32-leaf new trees. |
| `pseudo_quality.py` | 2026-11-05 | Pseudo-label quality vs. what the next update brings (pilot-freeze-4 C code, PC build with -DSC_DIAG=1). |
| `task_summary.py` | 2026-11-05 | Endpoints of one or more TaskScreen task.csv files (PROTOCOL.md sections 2, 5, 6), standard library only. |
| `align_margin.py` | 2026-11-02 | Start-up alignment confidence on the development data (arm_position, 20 subjects): for the 6-gesture start-up |
| `causal_check.py` | 2026-11-02 | Two validity checks of the firmware v2 evaluation (advisor review, 2026-10-30), C code as in check_adapt_c.py. |
| `check_align_rt.py` | 2026-11-02 | Start-up alignment and the R3 block end through the real-time loop (rt.c over the serial protocol, PC build), |
| `external_channels.py` | 2026-11-02 | Label-free channel layout check for the Kyranou 2025 data (src/external_check.py): correlation of the 50 ms |
| `external_posthoc.py` | 2026-11-02 | Post-hoc diagnostics of the external validation (NOT pre-registered; EXTERNAL_PLAN.md is reported as planne... |
| `board_replay.py` | 2026-10-30 | Route B on the board: recorded raw EMG streamed to the NUCLEO-H753ZI over the ST-LINK virtual COM port in real |
| `check_load_rt.py` | 2026-10-30 | Reboot and power-loss behaviour of the route-B firmware (PC build of rt.c, as board_replay.py; report 23). |
| `power_calc.py` | 2026-10-30 | Sample size for the pilot / main study (PROTOCOL.md section 7): paired design, one primary endpoint. |
| `ram_history.py` | 2026-10-30 | RAM of the full device build (variant 'board', from v2 'board2', -Os: one-shot + self-calibration + feature... |
| `verify_check.py` | 2026-10-30 | Day-1 calibration check (VALIDATION_PLAN.md, report 22): right after the one-shot calibration the user does... |
| `check_bench.py` | 2026-10-29 | PC reference for the on-board bench (src/c/bench.c + bench_pc.c): build with gcc and run; the board must print |
| `export_stm32.py` | 2026-10-29 | Copy the bench firmware into a STM32CubeMX CMake project (NUCLEO-H753ZI) and make its linker script fit it. |
| `aug_sweep.py` | 2026-10-27 | Rotation augmentation of the day-1 calibration: does training on simulated strap offsets help at half a pos... |
| `build_arm_selfcal.py` | 2026-10-27 | Cross-compile the on-device self-calibration firmware for Cortex-M7 (STM32H743) and measure Flash / RAM. |
| `check_oneshot_c.py` | 2026-10-27 | On-device one-shot calibration (src/c/oneshot.c) vs the upstream Python, on the PC. |
| `check_rt.py` | 2026-10-27 | Route B on the PC: serial protocol (protocol.c) and real-time loop (rt.c) driven with recorded raw EMG. |
| `decision_v2.py` | 2026-10-27 | Decision module on the firmware v2 votes: rejection threshold tau x smoothing rule, chosen across subjects. |
| `embed_sweep.py` | 2026-10-27 | Can a cheap linear projection replace t-SNE before K-Means in the self-calibration pseudo-labelling? |
| `filt_sweep.py` | 2026-10-27 | Pseudo-label filtering: train the new trees only on buffer rows where the K-Means label agrees with the for... |
| `pca_baseline.py` | 2026-10-27 | Baseline [8] (Zanghieri et al., BioCAS 2023): label-free PCA alignment of the input, classifier unchanged. |
| `pool_sweep.py` | 2026-10-27 | Larger pre-trained pool: keep more pre-trained trees in Flash and pick the 50 that suit the user at one-sho... |
| `channel_order.py` | 2026-10-25 | Can the order of the authors' channels 1-8 be read from the signals? Two questions, on dataset_arm_position: |
| `channel_sweep.py` | 2026-10-24 | How many EMG channels does the self-calibrating RF need? 2-fold cross-validation on the arm_position data. |
| `build_arm.py` | 2026-10-23 | Stage 3.4: cross-compile the candidate models for Cortex-M7 (STM32H743) and report sizes. |
| `diag_oneshot.py` | 2026-10-23 | Where does the one-shot accuracy of the on-device calibration differ from the sklearn pipeline? (ablation) |
| `analyze_c_impl.py` | 2026-10-19 | Summary of the C implementations (pre-board work): self-calibration accuracy of every C variant vs the |
| `check_tsne_c.py` | 2026-10-19 | C Barnes-Hut t-SNE (src/c/tsne.c) vs sklearn TSNE on real self-calibration buffers, PC, single thread. |
| `confusion_oneshot.py` | 2026-10-19 | One-shot confusion matrix (window level, no self-calibration, no rejection) of the recommended model |
| `analyze_leaf_buffer.py` | 2026-10-18 | Tree-size limits (selfcal_sweep.py ... --suffix _leaf), buffer size / int16 buffer (--suffix _buffer) and |
| `analyze_pseudo.py` | 2026-10-18 | Compare pseudo-labelling methods for self-calibration (results of selfcal_sweep.py --pseudo, Docker runs). |
| `analyze_tsne_iter.py` | 2026-10-18 | Fewer t-SNE iterations (selfcal_sweep.py ... --tsne-iter 250 500 1000 --suffix _iter, then |
| `analyze_tsne_px.py` | 2026-10-18 | Lower t-SNE perplexity (selfcal_sweep.py ... --tsne-iter 500 1000 --tsne-perplexity 3 5 7 --suffix _px), Do... |
| `ram_estimate.py` | 2026-10-18 | Stage 4: RAM estimate for on-MCU feature extraction and self-calibration (a design calculation). |
| `tsne_cost.py` | 2026-10-18 | Cost of the t-SNE step of self-calibration vs. buffer size, measured on the PC (single thread). |
| `check_c.py` | 2026-10-17 | Stage 3.3: compile the C models with the PC gcc and check predictions against Python. |
| `compare_features.py` | 2026-10-17 | Compare re-extracted features with a reference copy (e.g. the Windows features), file by file. |
| `compare_paper.py` | 2026-10-17 | Compare reproduced arm-position accuracies with numbers reported in the paper. |
| `compare_selfcal_platform.py` | 2026-10-17 | Paired comparison of the self-calibration validation run: Windows (results/selfcal_sweep.csv) |
| `compression_sweep.py` | 2026-10-17 | Stage 2.3: compression sweep on the arm_position dataset (one-shot calibration, fixed model). |
| `make_baseline.py` | 2026-10-17 | Collect upstream replay accuracies into results/baseline.csv and plot them. |
| `model_stats.py` | 2026-10-17 | Stage 2.1/2.2: structure and raw byte size of the two pre-trained RF models. |
| `plot_sweep.py` | 2026-10-17 | Stage 2.3 plot: model size (KB) vs one-shot accuracy, with Flash 512 KB / 1 MB reference lines. |
| `run_upstream.py` | 2026-10-17 | Run one of the upstream self-calibrating-rf scripts with a fixed random seed. |
| `verify_platform.py` | 2026-10-17 | Cross-platform check: rerun a small slice of the experiments and compare with the committed results. |

### `src/assist/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `dual_rate_bench.py` | 2026-12-09 | Dual-Rate Semantic-Neuromotor Shared Autonomy (C2) unit tests & Exp 2/3/4 benchmark. |
| `carry_test.py` | 2026-11-28 | offline check of the blend mode with keep=True and the W / S lock (35.62), no ROS: |
| `dbg_as.py` | 2026-11-28 |  |
| `ik_loop_check.py` | 2026-11-28 | reproduce the RViz loop without ROS: ModeAssist + kin.ik_step with the position hold, as assist_ros.py; pri... |
| `ik_test.py` | 2026-11-28 |  |
| `manual_compare.py` | 2026-11-28 | Paired simulation comparing ManualControl (manual mode-switch baseline) vs ModeAssist (two-mode + auto inte... |
| `path_check.py` | 2026-11-28 | follow the travel plane x = 0.58 with the IK alone (as assist_ros.py): right to y -0.25, then down to z 0.10; |
| `conf_analysis.py` | 2026-11-25 | 35.94: does the board's own confidence tell a right direction command from a wrong one? |
| `kinova_power.py` | 2026-11-25 | 35.99: how detectable is the steering assist (level 0.6 vs 0) in the planned real-arm design? |
| `label_buffer_check.py` | 2026-11-25 | 35.104: how many labels does the 20 s buffer cost? closed_loop_fw with labeler.BUF unlimited (the MCU ring ... |
| `closed_loop_paired.py` | 2026-11-24 | 35.88-35.89: per-session mean of a trial measure, difference vs a base run, paired by session seed |
| `lock_diag.py` | 2026-11-24 | Why the EMG-driven sim locks the wrong object/shelf (report 35.78 follow-up). Same loop as modes_sim.trial,... |
| `lock_fix.py` | 2026-11-24 | Wrong locks (35.78 follow-up): two candidate causes tested in the EMG-driven pick-and-place. |
| `lockrule_test.py` | 2026-11-24 | 35.89: shelf lock rule while carrying (modes.py lock_rule), crowded scene of 35.87. |
| `modes_sim_emg.py` | 2026-11-24 | Pick-and-place with the two-mode control (modes_sim.py, report 35.63) driven by the user's own recorded EMG |
| `drift_check.py` | 2026-11-19 | tool drift while standing still with the posture task: without and with the position hold (35.63) |
| `rd_check.py` | 2026-11-19 | finger direction of the two candidate tool orientations, and joint margins along the task with the new one ... |
| `posture_check.py` | 2026-11-18 | joint angles and joint-limit margins of the IK along the demo task (start, every pre-grasp and grasp point,... |
| `start_check.py` | 2026-11-18 | joint-limit margin of candidate start points (tool horizontal, forward), best over seeds, with the posture ... |

### `src/c/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `energy_bench.c` | 2026-12-13 | Energy measurement firmware (report 35.33; exploratory, NOT the frozen firmware). Takes the place of bench.... |
| `safety_guard.c` | 2026-12-05 | Hardware-safe real-time EMG fault guard. See safety_guard.h. |
| `safety_guard.h` | 2026-12-05 | Hardware-safe real-time EMG fault guard for physical robotic arm control (2026-12). |
| `protocol.h` | 2026-11-28 | Serial protocol between the PC (route B: Trigno samples forwarded from the lab PC) and the MCU. Portable C. |
| `ldacal_precision.c` | 2026-11-20 | float32 accumulation precision of ldacal.c over many sessions (report 35.73). |
| `FreeRTOSConfig.h` | 2026-11-14 | FreeRTOS V10.6.2 configuration for the LDA main line on FreeRTOS (app_rt_rtos.c, report 35.36; exploratory,... |
| `build_mlp_bench_stm32.sh` | 2026-11-14 | board build of the MLP vs LDA bench (report 35.39): emg_lda_soft's board layer + build/mlp_bench (check_mlp... |
| `build_rtos_stm32.sh` | 2026-11-14 | FreeRTOS build of the LDA main line (report 35.36): emg_rtl_task (the 35.33 sources) with app_rt_rtos.c in ... |
| `mlp.c` | 2026-11-14 | Small MLP for the MCU (report 35.39): see mlp.h. |
| `mlp.h` | 2026-11-14 | Small MLP for the MCU (report 35.39; exploratory, the comparison model of nn_compare.py, NOT used by the fi... |
| `mlp_bench.c` | 2026-11-14 | On-board timing: the small MLP of nn_compare.py against the shrinkage LDA, same rows, same MCU (report 35.39; |
| `lda_bench.c` | 2026-11-13 | On-board timing of the LDA re-calibration (ldacal.c; exploratory, report 35.10 - NOT the frozen firmware). |
| `leaf_bench.c` | 2026-11-12 | On-board timing of the leaf counters (leafcal.c; exploratory, report 35 - NOT the frozen firmware). |
| `leafcal.c` | 2026-11-11 | Leaf counters, static memory only. See leafcal.h. |
| `leafcal.h` | 2026-11-11 | Leaf counters: labelled windows of a start-up sequence update the forest without retraining (exploratory, |
| `selfcal.c` | 2026-11-05 | On-device self-calibration, static memory only. See selfcal.h. |
| `selfcal.h` | 2026-11-05 | On-device self-calibration of the RF (Cortex-M7), static memory only: the whole upstream loop of |
| `adapt.c` | 2026-11-02 | Start-up channel alignment and class-balanced z-score update, static memory only. See adapt.h. |
| `adapt.h` | 2026-11-02 | Label-free input adaptation on the MCU, static memory only: start-up channel alignment and the class-balanced |
| `rt.c` | 2026-11-02 | Real-time loop for route B. See rt.h. |
| `rt.h` | 2026-11-02 | Real-time loop of the MCU for route B (samples arrive over the serial link), portable C. |
| `app_rt.c` | 2026-10-30 | Route-B firmware on the board (as main_rt.c, on the HAL board layer): the PC forwards samples over USART3 at |
| `app_rt.h` | 2026-10-30 | Route-B firmware for the CubeMX / HAL project (app_rt.c): the real-time loop rt.c on the board, samples fro... |
| `board_hal.c` | 2026-10-30 | Board layer on ST's HAL for a STM32CubeMX project (NUCLEO-H753ZI): the clocks, caches and USART3 are set up by |
| `oneshot.c` | 2026-10-30 | One-shot calibration on the MCU: z-score, pruning (upstream emg_functions.prune), new trees, Flash image. |
| `oneshot.h` | 2026-10-30 | One-shot calibration on the MCU (Cortex-M7): a new user records one trial per gesture, and the MCU builds the |
| `bench.c` | 2026-10-29 | First on-board timing of the firmware v2 chain, the same steps as rt.c in the order a user goes through them: |
| `bench.h` | 2026-10-29 | First on-board timing of the firmware v2 chain (bench.c), portable: the platform layer is board_hal.c on the |
| `bench_pc.c` | 2026-10-29 | PC run of bench.c: the board layer with the Flash sector as a RAM array (erase = 0xFF, programming can only |
| `board_h7.c` | 2026-10-29 | Board layer for NUCLEO-H753ZI (STM32H753ZI; also H743ZI2, same MB1364 board), register level on the CMSIS |
| `kmeans.c` | 2026-10-27 | K-Means (Lloyd) on the standardised t-SNE embedding or on the int16 buffer rows, static memory only. See km... |
| `kmeans.h` | 2026-10-27 | K-Means for the pseudo-labelling step, static memory only: on the 3-D t-SNE embedding (km_fit) or directly on |
| `tsne.c` | 2026-10-24 | Barnes-Hut t-SNE (3-D), static memory only. See tsne.h for what is mirrored from scikit-learn. |
| `tsne.h` | 2026-10-24 | Barnes-Hut t-SNE (3-D) for the self-calibration buffer, written for a Cortex-M7 MCU. |
| `board.h` | 2026-10-23 | Board layer (STM32H7) used by the portable firmware. The real implementation is board_h7.c (hardware layer, |
| `board_stub.c` | 2026-10-23 | Placeholder board layer: links the firmware without the hardware layer. Every call fails (-1), so a |
| `main_rt.c` | 2026-10-23 | Firmware for route B (STM32H7): the PC forwards Trigno samples over the UART, the MCU does everything else. |
| `main_selfcal.c` | 2026-10-23 | Cortex-M7 (STM32H743) benchmark firmware for on-device self-calibration (src/c/selfcal.c). |
| `protocol.c` | 2026-10-23 | Serial packet parser / builder. See protocol.h. |
| `rf_train.h` | 2026-10-23 | CART tree training for on-device self-calibration (Cortex-M7), static memory only. |
| `startup_h7.c` | 2026-10-23 | Startup for STM32H753 / H743 with the full vector table (16 core exceptions + 150 interrupts, numbers from |
| `rf_train.c` | 2026-10-19 | CART training (best-first, gini, bootstrap), static memory only. See rf_train.h. |
| `main.c` | 2026-10-17 | Minimal Cortex-M7 (STM32H743) program: one feature vector -> rf_predict(). |
| `rf_predict.c` | 2026-10-17 | include "rf_predict.h" |
| `rf_predict.h` | 2026-10-17 | Random-forest inference over the flat tables generated by src/export_c.py (rf_model.h). |
| `sample_input.h` | 2026-10-17 | Generated by src/export_c.py: subject 0, testing block 0, window 0. |
| `startup_h743.c` | 2026-10-17 | Minimal startup for STM32H743 (Cortex-M7): vector table, .data copy, .bss clear, FPU on. |
| `test_pc.c` | 2026-10-17 | PC correctness harness: read float32 features (n x 80), predict each row, write int32 labels. |

### `src/pc/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `trigno_bridge.py` | 2026-12-10 | Route B, lab PC: read EMG from the Trigno Control Utility (TCU) over TCP, log it to CSV and forward it to the |
| `ExperimentPanel.cs` | 2026-11-25 | ExperimentPanel: buttons for the self-test procedure (SOP_自我測試.md). It only starts the existing tools in the |
| `fake_tcu_s7.py` | 2026-11-25 | Fake TCU for the S7 end-to-end test of TrignoBridge (report 35.80): streams a recorded self-test day in rea... |
| `board_cmp_s7.py` | 2026-11-24 | Board (rtl_task_s7b on the NUCLEO-H753ZI) vs the PC build of the same firmware, on the same bytes (bridge_o... |
| `check_bridge_s7.py` | 2026-11-24 | Check what TrignoBridge.exe --firmware lda --classes 9 --preset s7 sent (report 35.80): parse every packet,... |
| `check_bridge_lda.py` | 2026-11-13 | Check what TrignoBridge.exe --firmware lda sent (run --port file:<bytes>, against fake_tcu.py; report 35.29... |
| `kinova_bridge.py` | 2026-11-13 | Kinova Gen3 bridge for the study (PROTOCOL.md 5, 8, 11): board commands -> discrete robot actions -> robot.... |
| `task_labels.py` | 2026-11-13 | Task labels for the LDA main line (report 35.26): the robot side's half of RTL_TASK_LABEL (src/c/rt_lda.h). |
| `test_task_labels.py` | 2026-11-13 | Tests of the robot side of task labels (report 35.26). Run in the container from the repository root: |
| `fake_tcu.py` | 2026-11-08 | Stand-in for the Trigno Control Utility, to test TrignoBridge.exe on this PC (numpy only). |
| `check_bridge.py` | 2026-10-30 | Check what TrignoBridge.exe sent (run --port file:<bytes>, against fake_tcu.py): parse every packet, feed t... |
| `serial_replay.ps1` | 2026-10-30 | Real-time replay of a packet stream to the MCU (route B) with Windows' own System.IO.Ports (no pyserial nee... |
| `mcu_logger.py` | 2026-10-23 | Log what the MCU sends (PK_COMMAND / PK_PRED / PK_STATUS) to a CSV, with the PC receive time. |
| `test_pc_tools.py` | 2026-10-23 | Integration test of the PC tools without hardware (in the container): |

### `src/pc/s7_test/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `flash_s7_4ch_r20.ps1` | 2026-12-03 | Report 35.112 (2026-12-02): Safe backup & flash script for s7_4ch_r20 (4ch + R16 log + R20 4x4 Riemannian T... |
| `analyze_dry.sh` | 2026-11-25 | 35.96: the post-recording analysis chain on the dry-run files (as on next week's T00_d1_S / T00_d2_S) |
| `dry_run.ps1` | 2026-11-25 | 2026-11-25 dry run of next week's S7 recording (report 35.96): deployed TrignoBridge / TaskScreen (copies),... |
| `gz_lock.sh` | 2026-11-25 | report 35.90 (2026-11-25). Usage: bash src/pc/s7_test/gz_lock.sh none\|room\|intent <outdir> |
| `gz_scene.py` | 2026-11-25 | 35.101 Gazebo rehearsal helper (the helper's job in the real study): where did the previous trial's object ... |
| `gz_trials.sh` | 2026-11-25 | report 35.101: Gazebo rehearsal of a real-arm session: kinova_trials.py (logger, --auto) + assist_ros.py board |
| `kortex_mock.sh` | 2026-11-25 | 35.92: assist_ros.py board against the Kortex driver's own launch (kortex_bringup gen3.launch.py, fake hard... |
| `lock_driver.py` | 2026-11-25 | 35.89 Gazebo rehearsal: a scripted closed-loop user in place of udp_tcp_relay.py. Reads the tool position a... |
| `pause_probe.py` | 2026-11-25 | WSL pause probe (35.93): 100 Hz loop for N s under a load; every iteration step > 0.08 s on the monotonic c... |
| `rebase_test.py` | 2026-11-25 | 35.92 unit check of assist_ros.rebase: the sent continuous-joint targets stay within half a turn of the mea... |
| `tick_watch.py` | 2026-11-25 | 35.109: watch the kernel tick / freq (adjtimex, read-only) and the monotonic rate vs the raw clock, every 2 s |
| `trial_driver.py` | 2026-11-25 | 35.101 Gazebo rehearsal of the real-arm trials: a scripted user in place of udp_tcp_relay.py (as lock_drive... |
| `ack_server.py` | 2026-11-24 | WSL side of the relay round-trip test: accept one connection, ack every command line, send one range label. |
| `ack_test.ps1` | 2026-11-24 | report 35.85 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `board_send_s7.ps1` | 2026-11-24 | report 35.80 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `crowded_check.py` | 2026-11-24 | Is the crowded scene (35.87) feasible? modes_sim.trial with the random decoder (e 0 and 0.1), 3-object vs c... |
| `e2e_bridge_s7.ps1` | 2026-11-24 | report 35.80 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `flash_rtl.ps1` | 2026-11-24 | report 35.82-35.83 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `flash_s7b.ps1` | 2026-11-24 | report 35.80 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `gz_board.sh` | 2026-11-24 | report 35.82 (2026-11-24): the WSL side of rehearsal.ps1 |
| `latency_parts.py` | 2026-11-24 | Latency parts from the two donnings (rtl_task_s7 rule, check_rt_s7 labels): per S7 probe cue, cue_on -> motor |
| `m2_estimate.py` | 2026-11-24 | What M2 (commands in the task rest periods, rest_on..rest_off as TaskScreen counts them) would the S7 firmw... |
| `make_loss_stream.py` | 2026-11-24 | run_loss/bridge_out.bin (report 35.85): the stop-event stream (run_stop) with packets 19920-19924 (5 sample... |
| `make_range_stream.py` | 2026-11-24 | run_range/bridge_out.bin (report 35.83): the stop-event stream (run_stop) with two RTL_LABEL_RANGE packets ... |
| `make_stop_stream.py` | 2026-11-24 | run_stop/bridge_out.bin = run/bridge_out.bin with SET_REPORT 1 -> 3 (stop events on, report 35.82); same se... |
| `reh_analysis.py` | 2026-11-24 | Rehearsal (report 35.82): did every board command reach the arm, how late, and does the arm stop on 'none'? |
| `rehearsal.ps1` | 2026-11-24 | report 35.82-35.83 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `rehearsal_fault2.ps1` | 2026-11-24 | report 35.85 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `s7_rest_posture.py` | 2026-11-24 | Would calibrating Rest in the arm postures help? (report 35.85, offline, the firmware's rule in Python) |
| `test_boardreader.sh` | 2026-11-24 | report 35.86 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `test_guard.sh` | 2026-11-24 | report 35.85 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |
| `test_loss_stop.py` | 2026-11-24 | Fault injection (report 35.85): packets lost while a direction is held. The PC build of rt_lda.c on the sto... |
| `uia_panel_s7.ps1` | 2026-11-24 | report 35.80 (2026-11-24). Paths point to the working folder of that day; change them before reuse. |

### `src/pc/sim/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `imu_mouse_pad.py` | 2026-12-09 | Interactive Mouse-as-Forearm-IMU + Pinch Clutch controller for assist_ros.py board --imu-clutch. |
| `llm_prior_node.py` | 2026-12-08 | High-level semantic goal prior node powered by Gemini API (Structured JSON Output). |
| `make_world.py` | 2026-12-08 | writes src/pc/sim/assist_world.world: the assist demo's scene (assist_ros.py OBJECTS / SHELVES) as Gazebo C... |
| `gen3_gazebo.launch.py` | 2026-12-07 | Gen3 7-DoF + Robotiq 2F-85 in Gazebo Classic (gazebo11 + gazebo_ros2_control), with the assist demo's shelv... |
| `vision_yolo_ros.py` | 2026-12-04 | Wrist RGB-D AI object perception node (YOLO-World / YOLOv8-seg + aligned depth) -> /assist_world/objects. |
| `vision_objects_ros.py` | 2026-12-03 | Wrist RGB-D AprilTag object pose publisher for Kinova Gen3 shared autonomy. |
| `gz_attach.py` | 2026-11-25 | Simulated grasp for Gazebo Classic (report 35.64): Gazebo cannot hold an object reliably with the 2F-85, whose |
| `gz_objects.py` | 2026-11-25 | print where the objects really are in Gazebo (gazebo_ros_state /gazebo/get_entity_state): position and tilt |
| `gen3_gazebo.sh` | 2026-11-19 | Gen3 + 2F-85 in Gazebo Classic with the assist scene (report 35.64). Same robotiq_description overlay as ge... |
| `gz_latency.py` | 2026-11-19 | PC-side latency in Gazebo (report 35.69): key -> the simulated arm starts moving, space (relax) -> it stops. |
| `gz_test.sh` | 2026-11-19 | Gazebo check of the two-mode keys control (report 35.64), WSL:  bash src/pc/sim/gz_test.sh [runs] |
| `modes_keytest.py` | 2026-11-19 | Usage (WSL, sim up, no other keys / demo session running): python3 src/pc/sim/modes_keytest.py |
| `assist_keytest.py` | 2026-11-18 | Usage (WSL, sim up, no other keys / demo session running): python3 src/pc/sim/assist_keytest.py |
| `ros_home.py` | 2026-11-13 | Test helper: arm to the 'home' pose of poses_sim.json and gripper open, through ros_relay.py, before a run. |
| `ros_task_check.py` | 2026-11-13 | Replay the robot actions of one simulated session (results/task_sim_trace.csv, src/task_sim.py) on the simu... |
| `task_label_ros.sh` | 2026-11-13 | Task-label chain on the simulated Gen3 in RViz (report 35.27). WSL, from the repository root: |
| `tcp_fwd.py` | 2026-11-13 | TCP forwarder for the test only: <listen host>:<port> -> 127.0.0.1:<target> (both directions). Lets the |
| `gen3_sim.sh` | 2026-11-06 | Simulated Kinova Gen3 (7 DoF) + Robotiq 2F-85 in RViz, ros2_control mock hardware (no robot), ROS 2 Humble ... |
| `ros_relay.py` | 2026-11-06 | ROS 2 relay for kinova_bridge.py --ros: discrete robot actions -> the simulated Gen3 in RViz (gen3_sim.sh). |

### `src/pc/task_manager/`

| 檔案 | 最後修改 | 說明（檔頭第一行） |
| :--- | :---: | :--- |
| `check_task_manager.py` | 2026-11-09 | Check for fsm.py: scripted sessions with known answers. Usage: python src/pc/task_manager/check_task_manage... |
| `fsm.py` | 2026-11-09 | Task manager for the proposed Kinova extension (2026-11-09 proposal; report.md section 34). Pure logic, no ... |
