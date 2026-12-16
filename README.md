# 微控制器上之跨日肌電自適應解碼與機械臂共享控制（`CB-LE-Conf` / `R21`）

> **2026-12-17 更正**：12/10 的 R21 腳本把 EMG 檔的 frame 計數器當成通道 1、漏掉第 4 顆感測器。本文中 T00 的準確率／FA（如 `82.37%`、`+4.27 pp`、2×2 消融、S3 閉迴路模擬）與板子回放 `298/300` 已被取代，新數字與影響見 [CORRECTION_2026-12-17_EMG_COLUMNS.md](results/tnsre_r21/CORRECTION_2026-12-17_EMG_COLUMNS.md)。

碩士論文研究程式碼、STM32H753ZI 韌體（`s7_4ch_r21_k9`）、ROS 2 / Gazebo / MuJoCo 模擬環境、實機 SOP 與統計驗證套件（NYCU BMA Lab，目標畢業 2028-06）。

**一句話定位**：在「**僅 4 通道前臂 sEMG（近端 1/3 處 90° 等距環狀貼附）＋ 單顆 STM32H753ZI 微控制器（512 KB AXI SRAM，無 NPU）＋ 連續機械臂取放任務**」下，同時解決 **65–85% 靜止主導與 10×–190× 能量落差導致之線上黎曼對齊崩潰**，以及 **連續操作偽標籤循環偏差與確認毒化**，實現受控實驗室取放任務下之「跨日免重新註冊（re-enrollment-free）」閉迴路自校準。

> - **核心問題定義與歸因防火牆**：[`docs/design/PROBLEM_DEFINITION_R21.md`](docs/design/PROBLEM_DEFINITION_R21.md)
> - **預先登錄文件**：[`results/tnsre_r21/PREREG_R21.md`](results/tnsre_r21/PREREG_R21.md)（歷史鎖定 `84eb62c`）、[`results/tnsre_r21/PREREG_R21_ADDENDUM.md`](results/tnsre_r21/PREREG_R21_ADDENDUM.md)、[`results/tnsre_r21/PREREG_GATE3_DRAFT.md`](results/tnsre_r21/PREREG_GATE3_DRAFT.md)（`v0.4`，多受試者確認研究草稿）
> - **系統架構細節**：[`ARCHITECTURE.md`](ARCHITECTURE.md) ｜ **實機實驗 SOP**：[`lab_kit/SOP_Kinova_R21.md`](lab_kit/SOP_Kinova_R21.md)
> - **研究紀錄正本**：[`report.md`](report.md) ｜ **文獻與接手指南**：[`docs/literature/`](docs/literature/)、[`docs/接手指南.md`](docs/接手指南.md)

---

## 系統全貌（`s7_4ch_r21_k9` 閉迴路主線）

```mermaid
flowchart LR
    T["Delsys Trigno Avanti<br/>4-ch 90° 環狀前臂近端 1/3, 2 kHz"] -->|TCP 50041| B["PC: TrignoBridge.exe<br/>轉送原始 int16 樣本 + CSV 紀錄"]
    B -->|"UART 921600"| M["STM32H753ZI (s7_4ch_r21_k9)<br/>70-D AIRM-W + MB3-TS30-Iso<br/>CB-LE O(1) 原型 + OAS-LDA<br/>雙緩衝無鎖切換 + 256 窗歷史"]
    M -->|"S7 指令 + PK_PRED 心跳"| B
    B -->|UDP 50556| R["udp_tcp_relay.py<br/>UDP ↔ TCP (WSL2)"]
    R -->|TCP 50560| A["ROS 2: assist_ros.py<br/>平面桌面對稱側翼 (tabletop_scene.json)<br/>固定 2-Mode 共享自主 + 5 層安全護欄"]
    A -->|"JointTrajectory + 2F-85"| K["Kinova Gen3 7-DoF<br/>+ Robotiq 2F-85"]
    A -.->|"物理接觸驗證 ConfStateMachine<br/>(pick/place/retract + rejected_windows.jsonl)"| R
    R -.-> B
    B -.->|"RTL_LABEL_RANGE"| M
```

> **開局視覺品質檢核（`C'` Guard）**：`vision_depth_cluster_ros.py --verify-scene` 僅於開局前單次校驗桌面物體位置並寫入 `scene_sha256` 後退出；閉迴路試行與 Pre/Post-Probe 全程維持 `vision_enabled: false`（`ros_audit_count` 線上稽核）。

---

## 核心指標與資料分層（`1 KB = 1024 B`）

> 所有公開資料集開發驗證、預註冊後外部驗證、MCU 硬體實測與軟體模擬皆嚴格分層報告，絕不混談。

| 層級 / 項目 | 實測數值 | 驗證條件與 Git 證據 | 出處 |
| :--- | :--- | :--- | :--- |
| **開發集雙重不平衡診斷** | `30%→85%` Rest 偏移下 `Naive-Online` Rest FA 惡化至 `73.1–83.0%`（GrabMyo）/ `76.7–80.6%`（DB6）；Trace 落差中位 `192.4×` / `14.2×` | GrabMyo (`N=43`)、Ninapro DB6 (`N=10`)，已於 `PREREG_R21.md` 鎖定時封存（`84eb62c`, `2026-12-10 02:54`） | `PREREG_R21.md` |
| **預註冊後外部跨日驗證** | 鎖定 4 通道子集 `[0, 2, 4, 6]`（ring-1 對稱）與 `[0, 1, 4, 5]` 跨日驗證；`CB-LE-Pseudo` 呈現負向結果證實偽標籤循環偏差 | Kyranou (`N=8`, Delsys Trigno 2 kHz, 50 Hz notch)，於 `PREREG_R21.md` 鎖定 15 小時後產出（`c47d716`, `2026-12-10 17:58`） | `results/tnsre_r21/kyranou_r21_external.json` |
| **2×2 耦合消融分析** | 完整拆解 Alignment × Classifier Refitting 主效應與交互作用（含 `CB-LE-Pseudo` 負對照） | 於鎖定 3.7 天後產出（`4ebd462`, `2026-12-13 20:51`） | `results/tnsre_r21/r21_2x2_ablation_results.json` |
| **STM32H753ZI `s7_4ch_r21_k9` 實機硬即時** | Flash **`38.74 KB`**（`39,672 B`）；AXI SRAM **`425.72 KB / 512 KB`**（`CB-LE` 4-band SPD 狀態 `1,120 B < 2 KB`、核心學習器 `< 20 KB`）；E2E 推論（`N=300`）**中位 `6.31 ms` / P99 `6.88 ms` / max `6.98 ms`**；線上更新（`N=4`）**中位 `5.16 ms` / max `5.23 ms`**（`N>=100` DWT WCET 壓測排定於 Gate-2）；`CRC/OVF/ERR = 0` | NUCLEO-H753ZI (`arm-none-eabi-gcc 14.3.1 -Os`, 2 kHz UART 921600)；S7 指令 `18/18 (100%)`；凍結基準 `s7_4ch_r20` MD5 `a621698b...` 零變動；另備 FreeRTOS 選配建置（`441.98 KB` AXI SRAM）。現行板上韌體為 `0180a05`（MD5 `0b037979...`，含 RUN 模式拒收標籤防護 `4ebd462`），2026-12-17 以同一份 2 kHz 回放重驗：E2E 中位 `6.31 ms` / P99 `6.83 ms` / max `7.01 ms`、線上更新 `5.07–5.23 ms`、`CRC/OVF/ERR = 0`、S7 `18/18`；ADDENDUM 的 `21a2d7a6...`（`5608f95`、`39,632 B`）為 12/10 舊版 | `PREREG_R21_ADDENDUM.md`、`PROBLEM_DEFINITION_R21.md` |
| **S4 ROS 2 假硬體 12 題彩排與 MuJoCo 展示** | 平面桌面對稱側翼 `12/12` 全路徑零中繼誤鎖（`wSh=0`）、`ros_audit_count = 118` 全過、MCU 回寫 48 段（0 過期、0 Rest）；MuJoCo Kinova Gen3 + 2F-85 頂抓 `2/2`（0.0 mm 鄰物偏移） | 軟體接線、狀態機與運動學驗證（**不代表實體機械臂真人效能**） | `lab_kit/tabletop_scene.json`、`src/pc/sim/mujoco_r21_demo.py` |

---

## 歸因防火牆與範疇邊界

- **主貢獻層（Primary Claim）**：單一受控實驗室取放任務下之 `CB-LE + ConfStateMachine` 跨日自校準與 STM32H753ZI 部署。Day-2 Post-Probe 在**完全開迴路**下只錄製一次原始 sEMG，以 **Trial 12 結束瞬間完全凍結之模型快照（同時凍結 `ld_add` 與 `cble_update_proto(Rest)`）** 對比凍結 Day-1 `Static` 及離線 **`Static + ~1 min 監督重校`**（來自 Day-2 Pre-Probe），並以**受試者內抽樣重播（`25/50/75/100%`）**檢驗因果劑量-反應。
- **固定基礎設施層**：開局單次深度視覺校驗、固定 2-mode 共享自主與 5 層安全護欄在對照組與實驗組完全相同，不宣稱為主貢獻。
- **明確排除（Out-of-Scope）**：不引入 EEG、眼動儀與 RL 策略學習；信心驅動動態仲裁與 STM32H753ZI Int8 1D-CNN/TCN Edge AI 對照組均與主線 `n=12` 實機實驗隔離。

---

## 資料夾結構導覽

| 路徑 | 內容說明 |
| :--- | :--- |
| `src/c/` | STM32H753 純 C99 核心（`cb_le.c/h`、`features.c`、`riemann4.c`、`ldacal.c`、`rt_lda.c`、`decision.c`） |
| `firmware/` | STM32CubeMX + CMake 韌體專案（`s7_4ch_r21_k9`、`s7_4ch_r21_k9_rtos`、凍結 `s7_4ch_r20`、搶占壓力測試） |
| `src/assist/` | `conf_sm.py`（物理確認狀態機 + `rejected_windows.jsonl` + 選配仲裁門檻）、`modes.py`、`kin.py`、`closed_loop_fw.py`、`verify_r21_closed_loop.py` |
| `src/pc/` | `TrignoBridge.cs`、`protocol.py`、`udp_tcp_relay.py`、`run_probe_cues.py`（唯讀 Pre/Post-Probe 與 `posture_rest`） |
| `src/pc/sim/` | `assist_ros.py`（實機共用）、`kinova_trials.py`、`vision_depth_cluster_ros.py`、`mujoco_r21_demo.py`（獨立 MuJoCo 展示） |
| `src/r21_gate3_stats.py` | Gate-3 統計與安全報表套件（單尾 paired $t$ / Wilcoxon、隨機截距 LMM、Garwood Poisson CI、停機延遲、冷啟動、受試者內劑量-反應、`1-min` 重校對照） |
| `lab_kit/` | 實機 SOP（[`SOP_Kinova_R21.md`](lab_kit/SOP_Kinova_R21.md)）、平面桌面場景（`tabletop_scene.json`）、Gazebo 實驗啟動腳本；舊流程（自我測試、R20 Kinova）在 `lab_kit/legacy/` |
| `docs/` & `results/` | 問題定義（`docs/design/PROBLEM_DEFINITION_R21.md`）、預註冊文件（`results/tnsre_r21/`）、文獻追蹤（`docs/literature/`）、IRB 草稿 |

---

## 快速開始（無硬體自測與 MuJoCo 展示）

```bash
git clone git@github.com:momotoofurry/pppp.git ~/model-leaf && cd ~/model-leaf

# 1. R21 狀態機、協議與 Gate-3 統計套件自測
python3 src/assist/test_conf_sm.py
python3 src/r21_gate3_stats.py --selftest

# 2. 核心控制與回歸測試
python3 src/assist/modes_test.py | tail -n 2
python3 src/assist/modes_assist_test.py | tail -n 1
python3 src/pc/sim/kinova_trials_test.py | tail -n 1

# 3. 獨立 MuJoCo Kinova Gen3 + Robotiq 2F-85 桌面閉迴路展示（需 mujoco + mujoco_menagerie）
python3 src/pc/sim/mujoco_r21_demo.py --mode auto --headless
```

---

## 研究方法慣例
- **預註冊紀律**：所有主檢定判準先凍結再收案；負面結果（如 `CB-LE-Pseudo`）如實記錄於 `report.md` 與 `results/tnsre_r21/`。
- **單位統一**：一律採 **`1 KB = 1024 B`**。
- **演進脈絡**：早期隨機森林壓縮（`report.md` §1–34）→ 收縮 LDA＋事後標籤（§35）→ 4-ch AIRM 韌體 `s7_4ch_r20`（§35.110–35.113，現凍結為對照基準）→ 現行 **`CB-LE-Conf`（`s7_4ch_r21_k9`）**。
