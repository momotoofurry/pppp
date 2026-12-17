# AMENDMENT 2026-12-17: exploratory recording blocks added after the preregistered Gate-2 protocol

- **Date**: 2026-12-17, before any Gate-2 data exists.
- **Amends**: nothing in the preregistered analyses. `PREREG_R21.md` (locked `84eb62c`), `PREREG_R21_ADDENDUM.md` and
  `CORRECTION_2026-12-17_EMG_COLUMNS.md` stay untouched. No hypothesis, primary or secondary endpoint, threshold,
  sample size, exclusion rule or scoring script of R21 changes.
- **Adds**: two recording blocks, both done **after** the preregistered Day-2 protocol (after the Post-Probe), plus
  one optional block at the end of Day 1. They are **exploratory**: no confirmatory claim will be made from them.
- **Decided by**: the student, 2026-12-17. The advisor has not reviewed it yet.

## 1. Why

On 2026-12-17 the student moved the thesis question to telling apart two kinds of silence:
- **S3a**: the user is trying to control, but the decoder outputs Rest or stays below the activity gate.
- **S2**: the user is not trying to control (resting, or doing daily activities).

The definition was drafted in a Claude × Gemini debate and is kept outside the repo, in
`D:\direction_debate\FINAL_problem_definition.md` (v3).

Three of its questions need data that the R21 protocol does not record:
1. Whether failures after re-donning are mostly silent (S3a) or wrong-direction.
   - The Pre- and Post-Probe cues already give fixed 4 s attempts.
   - The light-force block adds attempts that are likely to fall below the gate.
2. How often the decoder would command the arm during ordinary daily activities.
   - The ADL block measures this. Pre-checks on T00 had only quiet rest, never daily activities.
3. Whether a "lowered gate" (amplitude-only) detector already separates S3a from S2.
   - This can only be judged on daily-activity data.

## 2. What is added (procedure: `lab_kit/SOP_Kinova_R21.md` steps 5＋ and 6＋)

| Block | When | Length | File | Script |
|---|---|---|---|---|
| ADL idle, Day 1 (optional) | after the Day-1 practice run, `_d1_P` bridge still recording, Kinova disarmed | about 15 min | `<ID>_d1_adl_task.csv` | `src/pc/run_adl_block.py` |
| Light-force cues | Day 2, right after the Post-Probe, `_d2` bridge still recording, Kinova disarmed | about 2 min | `<ID>_d2_light_task.csv` | `src/pc/run_probe_cues.py --mode post --rest-sec 0 --posture-sec 0 --seed 2027` |
| ADL idle, Day 2 | after the light-force cues | about 15 min | `<ID>_d2_adl_task.csv` | `src/pc/run_adl_block.py` |

**Block contents**
- **ADL block**: seven activities of 2 min each, in a fixed order every day (list updated the same day, see §6):
  1. typing
  2. writing
  3. phone use
  4. drinking from a full cup or water bottle (opening and closing the cap now and then)
  5. talking with gestures
  6. reaching and tidying the table, moving heavier objects such as books or a water bottle
  7. leaning: pushing on the table or the chair armrest with the sensor arm to shift in the seat
- **ADL events** are written as segment `adl` with events `adl_on` / `adl_off`. Parsers of the preregistered pure rest, which read segment `task` with events `rest_on` / `rest_off`, can never pick them up.
- **Light-force block**: the same 18 cues as the Post-Probe (6 active classes × 3), held for 4 s at about half the usual force or less.

**Safety and isolation**
- Both scripts use the Python standard library only and never open a serial port or socket.
- No `cal` and no labels are sent during these blocks.
- `assist_ros.py` stays closed throughout.

## 3. Order and fatigue

- Both Day-2 blocks come after everything that the preregistered T1 analysis uses, so they cannot contaminate it.
- If the subject is tired, the light-force block is skipped first, then the ADL block.
- Skipping either block is recorded in the hand-written log and is not a deviation from PREREG_R21.

## 4. Checks

`tools/postcheck.py` reports the blocks only as `INFO` (absent), `PASS` or `WARN` (aborted, too short, or outside the EMG
recording). It can never produce `FAIL`, so it cannot change the preregistered `COMPLETE` / `INCOMPLETE` verdict.
`tools/test_postcheck.py` covers these cases.

## 5. Planned exploratory analyses (descriptive; nothing here is a confirmatory test)

All analyses use the frozen Day-1 `Static` model replayed offline from the same EMG CSV, as in the T1 scoring. Where
useful, the board's logged output (`_mcu.csv`) is used as well.

1. **Pre/Post-Probe and light-force cues**
   - For each cue, split its windows into correct, wrong-direction and silent (decoded Rest or below the gate).
   - Report the silent share against the wrong-direction share, per class, on Day 2 against Day 1.
2. **ADL block**
   - Command onsets per minute of each activity, under the frozen S7 post-processing (gate, k=5 latch, k_rest=2 stop).
   - Compare Day 1 (same donning) with Day 2 (re-donned).
3. **Separability of S3a from S2**
   - Positives: silent windows of the attempts.
   - Negatives: windows of the ADL activities and of the pure rests.
   - Report the AUROC of candidate scores:
     - amplitude, i.e. the lowered-gate baseline;
     - LDA active-minus-Rest margin;
     - distances from the Day-1 Rest prototype.
   - Report results separately for quiet rest and for daily activities.
4. **Retry behaviour in the closed-loop trials** (descriptive only): sub-gate bursts in trials where the arm did not move.

Thresholds for any later confirmatory study (Gate 3) will be set from these data and preregistered in a separate, dated
document before that study starts.

## 6. Update, same day (2026-12-17, still before any Gate-2 data)

After a second review of the pilot protocol (Gemini, `D:\direction_debate\gemini_p1.md`), the student added the two
forearm loads most likely to look like a gesture:
- drinking now uses a full cup or water bottle (an empty cup loads the forearm too little);
- tidying now moves heavier objects;
- a seventh activity, leaning on the table or armrest to shift in the seat, is added. It is very frequent for people with
  limited mobility and produces seconds-long wrist flexion / extension or co-contraction.

The ADL block grows from about 13 to about 15 min, and Day 2 from about 47 to about 49 min. Nothing else changes.
