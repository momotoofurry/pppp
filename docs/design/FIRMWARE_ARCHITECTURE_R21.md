# PREREG_R21 Embedded Firmware Architecture & Verification Datasheet

> **2026-12-17 更正**：12/10 的 R21 腳本把 EMG 檔的 frame 計數器當成通道 1、漏掉第 4 顆感測器。本文中 T00 的準確率／FA（如 `82.37%`、`+4.27 pp`、2×2 消融、S3 閉迴路模擬）與板子回放 `298/300` 已被取代，新數字與影響見 [CORRECTION_2026-12-17_EMG_COLUMNS.md](../../results/tnsre_r21/CORRECTION_2026-12-17_EMG_COLUMNS.md)。

**Target Platform:** NUCLEO-H753ZI (STM32H753ZIT6, ARM Cortex-M7 @ 480 MHz, I/D-Cache ON, Hardware FPU `vfma.f32`, 2 MiB Flash, 512 KiB AXI SRAM, 128 KiB DTCM)  
**Toolchain & Policy:** `arm-none-eabi-gcc 14.3.1` (`-Os -g`), **100% static allocation** (zero `malloc`/heap), `1 KiB = 1024 B` throughout.  
**Verification Harness:** `bash firmware/run_r21_torture_suite.sh` (all figures below measured directly from `blink.map`, `arm-none-eabi-size`, ASan/UBSan preemption tests, and live STM32H753ZI hardware logs).

---

## 1. Bare-Metal vs. FreeRTOS V10.6.2 Static Memory Map

| Preset (`firmware/build_fw.sh`) | Runtime | Flash (`.text+.data`) | AXI RAM (`.data+.bss`) | DTCM (MSP/Heap) | Notes / Freeze Status |
|---|---:|---:|---:|---:|---|
| `s7_4ch_r20` | Bare-metal | 35,160 B (34.34 KiB, 1.68%) | 320,152 B (312.65 KiB, 61.06%) | 4,608 B (4.50 KiB) | **Frozen MD5** `a621698bd66f9563357e468d78c5fb7a` |
| `s7_4ch_r21_k9` | Bare-metal | 39,672 B (38.74 KiB, 1.89%) | 435,940 B (425.72 KiB, 83.15%) | 4,608 B (4.50 KiB) | 4-ch 70-D CB-LE + OAS-LDA (`K=9`, `RTL_HIST=256`) |
| `s7_4ch_r21_k9_rtos` | FreeRTOS V10.6.2 | 46,356 B (45.27 KiB, 2.21%) | 452,584 B (441.98 KiB, 86.32%) | 4,608 B (4.50 KiB) | Static `rx`/`learn` tasks (4 KiB ea), 4 KiB stream buf, RAM VTOR |
| `s7_4ch_r21_k9_energy` | Bare-metal Bench | 36,320 B (35.47 KiB, 1.73%) | 93,216 B (91.03 KiB, 17.78%) | 4,608 B (4.50 KiB) | 7-state `IDD` ammeter + DWT `bench_cycles()` micro-bench |

---

## 2. Split SRAM Decomposition (`s7_4ch_r21_k9`, from `blink.map`)

Separating the **online mathematical learner** from the **physical-robot delayed-feedback buffers** clarifies why the algorithmic footprint fits comfortably on low-SRAM MCUs (`< 20 KiB` core learner vs. `27 KiB` Tiny SNN):

| Subsystem (`blink.map` symbols) | Bytes | KiB (`1024 B`) | Share of AXI RAM | Role |
|---|---:|---:|---:|---|
| `s_cble` + `cb_le.c` | 7,693 B | 7.51 KiB | 1.76% | 9-class × 4-band Log-SPD prototypes + double-buffered `cble_active_t` + `static_snap` |
| `ldacal.c` sufficient stats (`s_g`, `s_sum`, `s_n`) | 12,496 B | 12.20 KiB | 2.87% | Running 70×70 outer-product lower triangle & per-class sums (`K=9`) |
| **Core Online Learner (CB-LE + OAS-LDA stats)** | **20,189 B** | **19.72 KiB** | **4.63%** | **Mathematical learner (`< 20 KiB`, O(1) static memory)** |
| `ldacal.c` double-buf model (`s_mod[2]`) | 30,040 B | 29.34 KiB | 6.89% | Lock-free shadow Cholesky factor & weights (`ld_scores` + `ld_dist2`) |
| `ldacal.c` Day-1 Anchor (`s_anc_*`) + misc | 12,789 B | 12.49 KiB | 2.93% | AR-RHCL immutable Day-1 anchor preventing confirmation-bias collapse |
| `features.c` DSP state | 22,728 B | 22.20 KiB | 5.21% | 4-ch Butterworth SOS filters, 512-pt FFT tables, 3-band CSD accumulators |
| `s_hist_*` (`RTL_HIST=256`, 25.6 s ring) | 122,116 B | 119.25 KiB | 28.01% | Physical-robot hindsight ring buffer (features + 4-band cov + Log-40D) |
| `s_lab_*` (`RTL_LABEL_MAX=480` cued buffer) | 213,600 B | 208.59 KiB | 49.00% | Day-1 2-phase cued calibration buffer (`s_lab_x`, `s_lab_cov4`, `s_lab_act`) |
| Protocol, UART RX ring, HAL, misc | 14,478 B | 14.14 KiB | 3.32% | `USART3` 4 KiB RX ring, packet parser, decision latch |
| **Total AXI SRAM (`.data + .bss`)** | **435,940 B** | **425.72 KiB** | **100.00%** | **77.0% is robot hindsight/calibration buffering; 4.6% is core learner** |

---

## 3. Lock-Free Preemption & Real-Time Safety Architecture

- **Execution Hierarchy:** `USART3_IRQ` (NVIC prio 0, never masked by FreeRTOS) → 4 KiB lock-free RX ring → `TIM6_IRQ` 1 kHz (prio 8) → `rtl_rx()` (or FreeRTOS `rx` task prio 3 via `xStreamBufferSendFromISR`) preempting background `rtl_idle()` / `learn` task (prio 1).
- **Zero-Torn-Read Double Buffering:**
  1. **CB-LE Alignment (`cb_le.c`):** `rtl_idle()` writes `active[active_idx ^ 1]`, issues `__ATOMIC_RELEASE` store on `active_idx`; `rtl_rx()` reads via `cble_acquire_active()` (`__ATOMIC_ACQUIRE`) and passes the immutable `snap->ref_inv_sqrt[0]` into `fe_push_w()`. Verified across **51 preemption hooks** (`cble_preempt_test.c`, ASan+UBSan): **0 torn reads**, `jacobi_max_sweeps_hit == 0`.
  2. **OAS-LDA Classifier (`ldacal.c`):** `ld_fit()` solves Cholesky into `s_mod[1 - s_cur]` and publishes `s_cur` atomically; failed fits (`-2`) leave the active model untouched. Verified across **17 preemption hooks** (`ldacal_preempt_test.c`, `70D, K=9`, ASan+UBSan): **0 mismatches**.
  3. **Hindsight Ring & Queue (`rt_lda.c`):** `s_hist_w` seqlock (`RTL_HIST_INVALID = 0xFFFFFFFFu`) guards slot rewrites; `s_range_head` / `s_range_done` form an SPSC acquire/release queue.
- **Fail-Safe Halt & Telemetry (`app_rt_lda.c`, `app_rt_rtos.c`):**
  - Under `#if RTL_CB_LE`, `vApplicationStackOverflowHook` (`code=1`) and `rtos_assert_failed` (`code=2`) disable IRQs and transmit a bounded polled `PK_COMMAND` stop frame (`cmd=0, class=Rest`) plus `EV_FAULT_HALT=37` directly over `USART3->TDR` before halting.
  - Periodic 10 s `PK_STATUS` diagnostics: `EV_RX_STACK=30`, `EV_LEARN_STACK=31`, `EV_MSP=32`, `EV_CPU_RX/LEARN/IDLE=33..35`, `EV_JACOBI_MAX_HITS=36`.

---

## 4. Two-Tier IEEE-754 Conditioning, Cross-ISA Parity & Live Board Timing

- **Two-Tier Precision:**
  - *Tier 1 (`float64`):* 4×4 Jacobi SPD eigendecomposition (`cble_log_spd`, `cble_exp_neg_half`, `cble_tangent`) with trace-relative floor `1e-4 * tr + 1e-15` and 32-sweep convergence guard (`0` hits across all tests).
  - *Tier 2 (`float32` hardware `vfma.f32` + Q5.10):* 4-ch Butterworth IIR, 512-pt FFT, 70×70 OAS-LDA Cholesky and scoring.
- **Cross-ISA FMA Parity on Real `T00_d1_S` Stream (300 windows, 18 S7 commands):**
  - **STM32H753ZI live hardware (`vfma.f32`) vs. x86-64 `-Os -mfma -ffp-contract=fast`:** **300/300 (100.00%)** class match, **`max |Δm100| = 0` (bit-exact)**, **18/18 (100%)** S7 commands.
  - **x86-64 `-Os -mfma` vs. `-O2 -mfma`:** **300/300 (100.00%)**, `max |Δm100| = 0`, **18/18** commands.
  - **FMA vs. non-FMA (`-O2 -mno-fma -ffp-contract=off`):** **298/300 (99.33%)** class match, median `|Δm100| = 2.0` (0.02 margin units), **18/18 (100%)** S7 commands.
- **Live STM32H753ZI Hardware Replay (`build/board_replay_s7_r21`, 2 kHz @ 921,600 baud):**
  - **Day-1 `RTL_FIT`:** `33.06 ms` (`33,064 µs`, `res=0`, `LOCK_W=88` Phase-1 windows).
  - **Online CB-LE + 70×70 OAS-LDA Update (`RTL_LABEL_RANGE`):** `5.07–5.23 ms` (`5,073–5,233 µs`).
  - **E2E Window Latency (`n = 300`):** median **6.32 ms**, P95 **6.86 ms**, P99 **7.21 ms**, max **18.88 ms** (well within 100 ms hop).
  - **Link & Stack Integrity:** `0` CRC errors, `0` RX overflows/errors, `RX_HW = 92 B`, `DIAG_STACK peak = 2,560 B`.

---

## 5. 7-State `IDD` Power & DWT Micro-Benchmark Protocol (`s7_4ch_r21_k9_energy`)

Built via `bash firmware/build_fw.sh src/c <out> s7_4ch_r21_k9_energy` (`src/c/energy_bench.c` under `#if RTL_CB_LE`, `-DEMG_APP_RT=OFF`). On boot, it prints `cble_state_bytes()`, `ld_static_bytes()`, `fe_static_bytes()`, `cble_jacobi_max_sweeps_hits()`, and DWT `bench_cycles()` mean/max timings for `fit`, `update`, and `window`, then cycles 30 s holds (signaled by LD1 blink count `1..7`, LED off during hold) for series ammeter measurement across the NUCLEO-H753ZI `IDD` jumper at 3.3 V:

| State | Workload (4-ch R21 70-D CB-LE, `K=9`) | Derived Metric (`3.3 V`) |
|---:|---|---|
| 1 `spin` | Busy-wait `__NOP()` | Awake idle baseline $I_{\text{spin}}$ |
| 2 `wfi` | `__WFI()` between 1 kHz SysTicks | Sleep baseline $I_{\text{wfi}}$ |
| 3 `fit` | Back-to-back 70×70 `ld_fit()` | Day-1 fit energy $(I_3 - I_2)\cdot 3.3\,\text{V} / f_{\text{fit}}$ |
| 4 `update` | Back-to-back `cble_update_proto()` + 10× `ld_add_soft` + `ld_fit()` | Online update energy $(I_4 - I_2)\cdot 3.3\,\text{V} / f_{\text{upd}}$ |
| 5 `window` | Back-to-back 4-ch `fe_push_w` + 3× `cble_tangent` + 70-D `ld_scores` | Per-window inference energy $(I_5 - I_2)\cdot 3.3\,\text{V} / f_{\text{win}}$ |
| 6 `realtime` | 2 kHz (2 samples/ms × 4 ch), 10 Hz inference, `__WFI()` in between | Real-time average power $I_6 \cdot 3.3\,\text{V}$ |
| 7 `rt+upd` | State 6 + one online CB-LE + OAS-LDA update every 2 s | Online learning marginal power $(I_7 - I_6)\cdot 3.3\,\text{V}$ |
