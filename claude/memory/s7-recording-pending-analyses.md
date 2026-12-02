---
name: s7-recording-pending-analyses
description: "DONE 2026-12-02: T00_d1_S & T00_d2_S (same-day unframed re-donning) passed ALL four pre-registered rules (S7 P1/P2 GO, R16 PASS, R19 PASS, R20-A/B PASS); next = build 4ch+R16+R20 firmware"
metadata:
  node_type: memory
  type: project
  originSessionId: 940361ee-1e88-4b6f-b364-4f25c47f2d6e
  modified: 2026-12-02T21:32:00+08:00
---

Completed 2026-12-02 (Report 35.111) on `T00_d1_S` and `T00_d2_S` (same-day unframed re-donning, ~25 min gap, battery power, slots `16:11:15:5`, board `rtl_task_s7f`):
1. **Frozen S7 P1/P2 (`selftest_s7_prereg.py`)**: M1 97.6 % (96.4 / 98.8 >= 80), M2 1.39/min (1.11 / 1.67 <= 2.0) -> **GO to Kinova closed loop**.
2. **R16 (`structure_r16.py`)**: B0 84.8 % -> L 89.8 % (+5.0 pts, both days > 0) -> **PASS (CANDIDATE)**.
3. **R19 (`hum_gate_r19.py`)**: Rule A 2/2 right -> **PASS**; Rule B false flags 1.9 % (<= 5 %, 1 harmful window) -> **PASS**.
4. **R20 (`riemann_r20.py`)**: `Log40D+TS10` 91.51 % (acc 94.29 %, 0-shot 93.02 %): R20-A (+6.11 vs Base) **PASS**, R20-B (+1.35 vs Log-40D) **PASS**.

Next: implement next-gen 4-channel firmware (`s7_4ch_r20`: 4ch + R16 log + R20 50-D Riemannian tangent space + double buffer + seqlock + NaN guard + `RTL_HIST=600`), verify bit-exact on PC and build ARM ELF before flashing the board.
