# 系統架構（2026-12-17，現行主線 `s7_4ch_r21_k9` / `CB-LE-Conf`）

> 歷史架構紀錄：早期隨機森林（2026-10-30）見 [`docs/history/ARCHITECTURE_RF_v2.md`](docs/history/ARCHITECTURE_RF_v2.md)；`s7_4ch_r20` 凍結基準見 `report.md` §35.110–35.113。所有硬體記憶體單位一律採 **`1 KB = 1024 B`**。

---

## 1. 端到端資料流（`s7_4ch_r21_k9`）

```
 Delsys Trigno Avanti：4 顆感測器於前臂近端 1/3 處 90° 等距環狀貼附
 （Ch1 背側 0°、Ch2 橈側 90°、Ch3 腹側 180°、Ch4 尺側 270°，箭頭一律朝向手腕，2 kHz）
        │  Trigno Control Utility（Windows）：TCP 50040 指令、50041 原始 EMG
        ▼
 Windows PC：TrignoBridge.exe（C#，src/pc/TrignoBridge.cs）
        │  轉送原始 int16 樣本（0.25 µV，每 10 ms 一包）→ UART 921600（ST-LINK VCP）
        │  同步記錄 <ID>_emg.csv、_mcu.csv、_ops.csv；--preset s7_r21
        ▼
 ┌────────── STM32H753ZI（NUCLEO-H753ZI, 480 MHz, 512 KB AXI SRAM）：s7_4ch_r21_k9 ──────────┐
 │ 前端濾波     4-ch 10–500 Hz 4th-order Butterworth SOS + 60 Hz mains notch                 │
 │ 窗格與特徵   200 ms（400 點）視窗 / 100 ms 步進；512-pt Hamming FFT；                      │
 │              70-D AIRM-W + MB3-TS30-Iso（Day-1 鎖定寬頻白化矩陣 W + 3 頻帶 4×4 CSD 切空間）│
 │ CB-LE 追蹤   cb_le.c：O(1) 記憶體類別平衡對數歐氏原型（4-band SPD = 1,120 B < 2 KB），     │
 │              解決 65–85% Rest 主導與 10×–190× 能量落差；已見類別 < 3 時自動 Static fallback│
 │ OAS-LDA      ldacal.c：閉式充分統計量增量更新 + OAS 收縮 + Cholesky；                      │
 │              雙緩衝無鎖原子切換（整套韌體+緩衝 425.72 KB / 512 KB AXI SRAM）               │
 │ 硬安全護欄   activity gate（Rest 強制歸零留在 MCU）、S7 latch（k_act=5, k_rest=2）、       │
 │              RUN->LABEL 韌體護欄（RTL_EV_FIT = -4，防止執行期誤觸發重註冊）                │
 │ 實測延遲     E2E 推論（N=300）：median 6.31 / P99 6.88 / max 6.98 ms；                     │
 │              線上更新（N=4）：median 5.16 / max 5.23 ms（Gate-2 補 N>=100 DWT WCET）       │
 └───────────────────────────────────────────────────────────────────────────────────────────┘
        │  UART：PK_COMMAND（S7 指令）+ PK_PRED（100 ms 心跳：w, t, cls, acc, margin_x100, gated）
        ▼
 TrignoBridge --udp 50555,50556 --fwd-pred 1 → udp_tcp_relay.py（UDP → TCP 127.0.0.1:50560）
        ▼
 WSL2（Ubuntu 22.04, ROS 2 Humble）：src/pc/sim/assist_ros.py
        │  開局前檢核  vision_depth_cluster_ros.py --verify-scene（單次核對桌面並存 scene_sha256 後退出；
        │              閉迴路試行期間強制 vision_enabled: false，由 ros_audit_count 稽核）
        │  桌面佈局    lab_kit/tabletop_scene.json（中央 6 物體 + 兩側對稱置放區，0 中繼架子穿越）
        │  modes.py    固定兩模式共享自主（Mode 1 水平逼近 / Mode 2 抓放與退回）+ 5 層安全護欄
        │              （工作空間邊界、0.5 s deadman、追蹤誤差保護、inter_trial_hold、reset force）
        │  conf_sm.py  ConfStateMachine（物理接觸確認狀態機：1.5 s 反向撤銷隔離、anti-35.21 純度切分、
        │              on_lowering_start 截斷靜止滲漏、永不回寫 Rest、每類上限 8 段、記錄 rejected_windows.jsonl）
        ▼
 ros2_kortex（JointTrajectoryController）→ Kinova Gen3 7-DoF ＋ Robotiq 2F-85
        ↑ 確認回寫：pick_confirmed / place_confirmed / retract_confirmed
          → RTL_LABEL_RANGE(first_w, last_w, cls) → relay → TrignoBridge (--task-udp 50559) → STM32
```

---

## 2. S7 手勢與指令對應（`S7_MASK = 0x1CF`）

| 類別 ID | 手勢名稱 | 板端指令（`PK_COMMAND`） | Mode 1（水平對齊） | Mode 2（抓取／置放） |
| :---: | :--- | :--- | :--- | :--- |
| `0` | `WristExt`（伸腕） | `up` | 向上／遠離 | 退回 Mode 1 |
| `1` | `WristFlex`（屈腕） | `down` | 向下／靠近 | 進場／下降 |
| `2` | `RadialDev`（橈偏） | `left` | 向左移動 | — |
| `3` | `UlnarDev`（尺偏） | `right` | 向右移動 | — |
| `6` | `HandOpen`（張掌） | `grip_open` | — | 張開夾爪（觸發 `place_confirmed`） |
| `7` | `Fist`（握拳） | `grip_close` | — | 閉合夾爪（非空抓檢查 → `pick_confirmed`） |
| `8` | `Rest`（靜止） | `none` | 立即停止（MCU 硬閘） | 立即停止（MCU 硬閘） |

---

## 3. 驗證與評測管線

1. **Pre/Post-Probe 開迴路評測**（`src/pc/run_probe_cues.py`）：
   - 唯讀腳本（不開啟 serial/socket），僅錄製一次開迴路原始 EMG 與提示時間軸。
   - Day-2 Post-Probe 採用 **Trial 12 結束瞬間完全凍結之模型快照（同時凍結 `ld_add` 與 `cble_update_proto(Rest)`）**，與凍結 Day-1 `Static` 及離線 `Static + ~1 min 監督重校`（取自 Day-2 Pre-Probe）在同一份原始檔上評測，排除人類學習與測試期 Rest 原型更新洩漏。
2. **Gate-3 統計與安全套件**（`src/r21_gate3_stats.py`）：
   - 固定主檢定（單尾 paired $t$ ＋ Wilcoxon 敏感度）、隨機截距 LMM（$t(n-1)$ 參考）、Garwood Poisson 95% CI（`FA/min` 與 `FA/1,000 s Rest`）、誤觸後停機延遲、冷啟動指標、受試者內抽樣重播劑量-反應（`25/50/75/100%`）。
3. **獨立物理模擬展示**（`src/pc/sim/mujoco_r21_demo.py`）：
   - 以原生 MuJoCo 3.17 `MjSpec`（`kinova_gen3` + `robotiq_2f85`）與 `mj_jacSite` 閉迴路 IK 串接真實 `ConfStateMachine`，支援 `--mode auto / keyboard / udp`，供無硬體預演與簡報展示。
