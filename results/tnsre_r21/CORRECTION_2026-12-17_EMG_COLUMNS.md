# CORRECTION 2026-12-17: R21 scripts read the EMG frame counter as channel 1

- **Correction date**: 2026-12-17 (before any Gate-2 / confirmatory data exists; no PREREG threshold is changed here)
- **Applies to**: `PREREG_R21_ADDENDUM.md` (2026-12-10) and every R21 document that quotes the numbers below.
  The locked documents (`PREREG_R21.md`, `PREREG_R21_ADDENDUM.md`) are left untouched; this file supersedes the
  affected numbers. Fixed in the commit that adds this file.

## 1. The error

TrignoBridge writes `<name>_emg.csv` as `unix_ms, frame, ch1_V, ..., ch8_V`. Five R21 scripts written on 2026-12-10
sliced the channels as `arr[:, 1:9]` (or `arr[:, 1:5]`), so:

- "channel 1" was the frame counter (0, 1, 2, ...). Quantised it clips to a constant; after the 10-500 Hz filter it is
  ~0: a dead channel.
- channels 2-4 were sensors 1-3; **sensor 4 (ulnar quadrant) was dropped**.

Every R21 result on the author's T00 recordings therefore used **3 real channels + 1 dead one**, not 4.

| Script | Role | Fixed |
| :--- | :--- | :--- |
| `src/pc/day2_reload.py` | builds the board's Day-1 model on Day 1 / Day 2 | 2026-12-17 (`emg_ch1_col`, header lookup) |
| `src/r21_t00_eval.py` (+ `r21_coupled_2x2_ablation.py`, which imports its loader) | T00 engineering validation, 2x2 ablation | 2026-12-17 |
| `src/board_replay_s7_r21.py` | 2 kHz board replay stream | 2026-12-17 |
| `src/assist/verify_r21_closed_loop.py` | S3 closed-loop C-library simulation | 2026-12-17 |
| `src/assist/audit_r21_s3_details.py` | S3 audit | 2026-12-17 |

**Not affected**: Kyranou N=8 external check and GrabMyo / DB6 development sets (other file formats), and the
self-test analyses before R21 (`selftest_analysis.load_emg` reads the columns by name; e.g. S7 82.6 %). Firmware is
unchanged.

**Why it was missed**: `test_day2_reload_live.py` replaces the CSV loader with a fake; no test read a real bridge
file. `src/test_r21_score_session.py` now checks that both loaders return ch1..ch8 from the real layout.

**Impact on the experiment if unfixed**: on Gate-2 Day 1 / Day 2 the board would have been given a model built from
[counter, s1, s2, s3] while TrignoBridge streams [s1, s2, s3, s4] live. On T00, scoring that mismatch gave 1.7 %
Active BA; with the fix, 82 %.

## 2. Recomputed numbers (same data, same code apart from the column slice)

### 2.1 `r21_t00_eval.py`, T00_d1_S -> T00_d2_S (same-day 25-min re-donning, n = 1), primary floor `1e-30`

| Method | ActBal before | ActBal after | S7 FA/min before -> after |
| :--- | :--- | :--- | :--- |
| Static | 78.10 % [69.55, 85.79] | 78.54 % [69.90, 86.75] | 1.33 -> 0.67 |
| Naive-Online-LE | 77.88 % | 75.34 % | 1.67 -> 0.67 |
| CB-EA-Conf | 81.73 % (conf 80/84) | 77.47 % (conf 70/84) | 1.33 -> 0.67 |
| **CB-LE-Conf** | **82.37 %** [75.00, 89.10] | **78.11 %** [69.02, 86.32] | 1.33 -> 0.67 |
| **CB-LE-Conf - Static** | **+4.27 pp [+0.64, +8.97]** | **-0.43 pp [-2.35, +0.85]** | |

Floor `1e-12`: before Static 76.60 %, CB-LE-Conf 82.59 % (+5.98 pp, FA 1.00/min); after identical to `1e-30`.

### 2.2 `r21_coupled_2x2_ablation.py`, T00 part (`r21_2x2_ablation_results.json` regenerated)

| Arm | before | after |
| :--- | :--- | :--- |
| (0,0) Static | 78.10 %, 1.33/min | 78.54 %, 0.67/min |
| (1,0) Align-Only | 82.37 % (+4.27 pp), 1.00/min | 77.69 % (-0.85 pp), 0.67/min |
| (0,1) Classifier-Only | 83.87 % (+5.77 pp), 1.33/min | 79.40 % (+0.86 pp), 0.67/min |
| (1,1) Coupled | 83.01 % (+4.91 pp), 1.00/min | 78.75 % (+0.21 pp), 0.67/min |
| CB-LE-Pseudo | 74.68 % (-3.42 pp), 1.00/min | 78.11 % (-0.43 pp), 0.67/min |

Kyranou N=8 rows of the same file: unchanged by the column fix (other loader); changed by the amendment in 2.5.

### 2.3 Board replay (`board_replay_s7_r21.py make --compact --run-windows 300`, firmware `0180a05`)

Evidence: `D:\stm32\blink_leaf\replay_r21_fixcols_2026-12-17\` (stream.bin md5 `42c8834b...`; the old script still
reproduces the 12/10 stream byte for byte).

| Metric | before (12/10 stream) | after (correct channels) |
| :--- | :--- | :--- |
| LOCK_W / FIT | 88 / 0, 33.06 ms | 88 / 0, 34.22 ms |
| Online update TASK_US (N = 4) | 5.07-5.23 ms | 5.14-5.29 ms |
| E2E latency (N = 300) median / P95 / P99 / max | 6.32 / 6.86 / 7.21 / 18.88 ms (12/10); 6.31 / - / 6.83 / 7.01 ms (12/17 rerun) | 6.28 / 6.88 / 7.09 / 7.14 ms |
| Board vs PC (non-FMA `-O2`) window class | 298/300 (99.333 %) | **300/300 (100.000 %)**, gate 300/300, accept 300/300 |
| S7 commands | 18/18 exact | 22/22 exact |
| CRC / OVF / ERR, DIAG_STACK | 0 / 0 / 0, 2,560 B | 0 / 0 / 0, 2,560 B |

The hardware conclusions hold and the parity is now exact; the 298/300 FMA discussion in the ADDENDUM section 3
concerned the wrong-channel stream.

### 2.4 S3 closed-loop C-library simulation (`verify_r21_closed_loop.py`, crowded12, seed 101)

Run on the 12/10 code (`c47d716`) to isolate the column change:

| | Static success | CB-LE-Conf success | Post-Probe Active BA (Static / Conf) | diff |
| :--- | :--- | :--- | :--- | :--- |
| before (reproduces the documented result) | 12/12 | 10/12 | 72.92 % / 78.12 % | +5.20 pp |
| **after** | **7/12** | **0/12** | 72.22 % / 53.82 % | **-18.40 pp** |

Current HEAD with the fix gives the same "after" row (9 ranges confirmed of 389 candidates, 64 reversals; the
script's checks still print `ALL OK` because they test the pipeline, not the effect). **With 4 real channels, nine
confirmed segments make the coupled update much worse than Static in the closed-loop simulation.** This must be
explained and fixed (or the update made non-harmful) before Gate 2.

### 2.5 Root cause of the S3 collapse and the amendment (pre-data, needs advisor sign-off)

Four C-library variants on the same S3 run (crowded12, seed 101, correct channels; Static = 7/12, 72.22 %):

| CB-LE variant | CB-LE-Conf success | Post-Probe Active BA diff | confirmed ranges |
| :--- | :--- | :--- | :--- |
| as locked (alignment on from 3 seen classes) | 0/12 | -18.40 pp | 9 |
| classifier refit only (no `cble_update_proto`) | 7/12 | +2.43 pp | 48 |
| alignment only (no `ld_fit`) | 0/12 | **-31.25 pp** | 10 |
| alignment on only once all Day-1 classes are seen | **9/12** | **+3.13 pp** | 48 |

The locked rule (`PREREG_R21.md`: fall back to Static while |S| < 3) builds the online "balanced" reference from
the 3-4 classes confirmed first, while the Day-1 reference is the mean over all 7 S7 classes (Rest included). A
mean over a class subset sits elsewhere on the SPD manifold, so every window is re-whitened to a different place;
the decoder breaks, few further segments get confirmed, and the reference never recovers. With 3 real channels the
dead channel apparently masked this.

**Amendment (code in the commit that adds this section; nothing collected yet under PREREG_GATE3):** CB-LE keeps
the Day-1 Static reference until every class that has a Day-1 prototype also has an online prototype
(`cb_le.c` `day1_mask`; offline mirrors `r21_t00_eval.py` / `r21_coupled_2x2_ablation.py` use `len(seen) >= K`;
`conf_sm.py` `cble_min_seen = 7`). The classifier refit is unchanged and runs from the first confirmation.
`verify_r21_closed_loop.py` now also fails when CB-LE-Conf is > 5 pp below Static or > 2 trials worse.

| Check after the amendment | Result |
| :--- | :--- |
| S3 closed loop (HEAD + fix) | Static 7/12, **CB-LE-Conf 9/12**, Post-Probe BA 72.22 % vs 75.35 % (+3.13 pp), 48 ranges, 0 expired |
| `r21_t00_eval.py` T00 (offline, n = 1) | Static 78.54 %, CB-LE-Conf 77.69 % (-0.85 pp [-3.42, +0.85]), FA 0.67/min both, fallback 4/170 |
| `r21_coupled_2x2_ablation.py` T00 | Static 78.54 %, Align-Only 77.47 %, Clf-Only 79.40 %, Coupled 79.18 % (+0.64 pp), Pseudo 79.18 % |
| same, Kyranou N = 8 mean ActBal (all positions) | primary_sym: Coupled 79.88 -> 80.06 %, Align-Only 72.93 -> 73.58 % (Static 72.99 %, Clf-Only 79.56 % unchanged); asym_4ch: Coupled 78.58 -> 78.96 % |
| same, Kyranou P5 -> P5 | primary_sym Coupled 75.38 -> 78.45 %, asym_4ch Coupled 73.65 -> 72.23 % (Static 70.40 / 71.40 %) |
| `check_cble_c.py` | C vs Python 1232/1232 windows (100 %); `cble_state` 6,384 B |
| `cble_preempt_test.c`, `ldacal_preempt_test.c` (torture suite 1/3) | ALL OK, 0 torn reads |
| Torture suite 2/3 vs the 12/10 board capture | differs (239/300) **by design**: the HEAD sources still match that capture 300/300 bit for bit, so the only difference is the rule; needs a new board capture after reflashing |
| ARM build `s7_4ch_r21_k9` | `39,712 B` (+40 B), MD5 `0fcdeefbb5421b99687c55f41b124013`; flashed 2026-12-17 (verified, read back identical; previous bank-1 image backed up) |
| 2 kHz board replay (same `--compact --run-windows 300` stream, md5 `42c8834b...`), 2 runs | LOCK_W 88, FIT 0 (34.19 ms), RANGE 21x4, TASK_US 5.14-5.15 ms, stack 2,560 B, CRC 0, OVF 0; E2E median 6.24 / 6.25 ms, P99 6.81 / 6.84 ms, max 6.82 / 6.99 ms; board vs PC **300/300** class, gate and accept; S7 commands 21/21 exact. UART ERR 1 in run 1 from the first diagnostic report on (a line error around reset / port open; no CRC error, no lost window), 0 in run 2 |

Evidence: `D:\stm32\blink_leaf\replay_r21_fullset_2026-12-17\` (run1, run2, read-back image, torture-suite log). The torture
suite now compares against this capture (`build/board_replay_s7_r21_fullset`, override with `R21_REPLAY_DIR`).
In this replay only 4 range labels are sent, so CB-LE stays on the Static reference after them: the replay checks the
fallback path and the classifier refit on the board, not an active online reference (S3 above covers that, in C on the PC).

### 2.6 Also found in the same review: sensor slots

The SOP's `TrignoBridge run` commands had no `--slots`, so the board (which uses ch1-4 only) would have read TCU
slots 1-4. T00 was recorded with `--slots 16:11:15:5:16:11:15:5`. The SOP now has a slot-finding step
(`TrignoBridge check`) and `--slots <SLOTS>` on every bridge command; `test_sop_commands.py` requires it and
`postcheck.py` fails when Day-2 slots differ from Day 1.

## 3. Consequences

1. The T00 evidence for an adaptation gain (+4.27 pp) does not survive the fix: same-day re-donning shows no gain and
   no loss offline (-0.43 pp, CI includes 0) and equal FA.
2. The closed-loop simulation showed harm (section 2.4); the cause and the amendment are in section 2.5.
   Gate 2 should start only after the amended firmware is flashed and verified.
3. Hardware feasibility, latency and board-vs-PC parity claims stand (now 100 %).
4. T1 thresholds and analysis plans in `PREREG_GATE3_DRAFT.md` are not changed by this note; any change must be made
   and justified before Gate-2 data, independently of these numbers.

## 4. Documents that quote superseded numbers

Marked with a pointer to this file: `README.md`, `docs/design/PROBLEM_DEFINITION_R21.md`,
`docs/design/FIRMWARE_ARCHITECTURE_R21.md`, `results/tnsre_r21/PREREG_GATE3_DRAFT.md`.
Not edited: `PREREG_R21.md`, `PREREG_R21_ADDENDUM.md` (locked), `report.md` and other history files.
