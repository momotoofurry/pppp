# 隨戴即用邊緣肌電與語意雙速共享自主機械臂系統

**Walk-Up-and-Use Dual-Rate Semantic-Neuromotor Shared Autonomy for 7-DoF Manipulation**

碩士論文研究之完整原始碼、STM32H753 韌體、ROS 2 / Gazebo 模擬環境、實驗室工具與研究紀錄（NYCU BMA Lab，2026-10 ～ 2026-12）。

**一句話定位**：針對**生醫／化學實驗室與無接觸隔離作業區的健康操作員**（戴手套防汙染不可觸碰搖桿螢幕、班次間頻繁穿脫感測器），結合 **4 通道 STM32 跨穿戴／跨姿勢自校準 sEMG**、**前臂 1-ch IMU 相對歸零離合（360° 指向）**、**慢迴路 LLM 語意先驗**、與 **免 AprilTag 腕部深度 PCA 自動躺姿抓取**，實現零碰撞、低負荷、且能於 200–400 ms 內零頓挫覆寫錯誤 AI 的 7-DoF 機械臂共享自主操控。*(架構亦可自然延伸至上肢失能輔具應用。)*

> - 最新研究藍圖（2026-12 定案）：[`docs/design/RESEARCH_BLUEPRINT_2026-12.md`](docs/design/RESEARCH_BLUEPRINT_2026-12.md)
> - 系統分層細節：[`ARCHITECTURE.md`](ARCHITECTURE.md)
> - 第一次接手 / 換機續做：[`docs/接手指南.md`](docs/接手指南.md)、[`docs/接續工作指南.md`](docs/接續工作指南.md)、[`docs/AI提示範本.md`](docs/AI提示範本.md)

---

## 系統全貌（雙速語意—神經共享自主架構）

```mermaid
flowchart LR
    V["自然語言 / 語音"] --> LLM["LLM 語意先驗節點 (慢迴路 1-3 s)<br/>llm_prior_node.py"]
    T["4-ch sEMG (2 kHz)"] --> MCU["STM32H753 邊緣解碼與自校準 (快迴路 <50 ms)<br/>rt_lda.c RTL_ONLINE_R4=1"]
    IMU["前臂 1-ch IMU"] --> CL["相對歸零離合器 (360° 連續指向)<br/>modes.py ImuClutch"]
    RGBD["腕部 RGB-D 相機"] --> VIS["免 AprilTag 純深度聚類 + 3D PCA 躺姿姿態<br/>vision_depth_cluster_ros.py + grasp_pose.py"]

    LLM -->|"目標與空架機率先驗"| SA["平滑共享自主融合層 (C2 衝突覆寫 + ux_v3)<br/>modes.py + assist_ros.py"]
    MCU -->|"5 類直覺手勢 + 信心度"| SA
    CL -->|"連續方向向量 u_vec"| SA
    VIS -->|"3D 中心 + PCA 主軸 / SLERP Rd"| SA

    SA -->|"JointTrajectory + 2F-85"| K["Kinova Gen3 7-DoF<br/>+ Robotiq 2F-85"]
    SA -.->|"任務確認回溯標籤 (Hindsight)"| MCU
```

---

## 關鍵實測與基準指標（1 KB = 1024 B）

### 2026-12 升級架構驗證（模擬與真實跨日 T00 sEMG 閉環）

| 模組 / 項目 | 實測數值 | 驗證條件 | 程式碼 |
| :--- | :--- | :--- | :--- |
| **STM32 邊緣跨穿戴 (`RTL_ONLINE_R4=1`)** | 重訓加速 **40.8×**；核心靜態 RAM 降至 **96.81 KB**（省 55.4%）；全量準確率 **98.15%**；休息誤觸 **0.94 → 0.73 / min** | `T00_d1_S / d2_S` 全量 13,775 窗真實資料 + Cortex-M7 靜態分析 | `src/c/rt_lda.c` |
| **免 AprilTag 腕部深度聚類** | 推論 **2.57 ms / 幀**（OpenCV C++ 向量化快 14.5×）；3D 定位誤差 **9.57–12.45 mm**；躺姿 PCA 主軸誤差 **3.4°–5.1°** | Gazebo 1280×720 RGB-D + 站／躺圓柱自測 | `src/pc/sim/vision_depth_cluster_ros.py` |
| **直立／躺姿自動夾爪姿態 `Rd` + SLERP** | 7 種姿態（`side_upright` / `top_down` / `pitched_top` / `side_longitudinal` / `pitched_pinch`）Kinova Gen3 IK **0.00 mm、0.00°** 誤差 | 7-DoF 運動學與關節限位裕度自測（40.6°–87.5°） | `src/assist/grasp_pose.py` |
| **真實跨日 4-ch `RTL_ONLINE_R4` 閉環（Exp 3 / 4）** | **2,400 / 2,400 試次 100.0% 成功、滿架誤鎖 0.00**；100% 錯先驗 Held-out 誤鎖降 **24–25%**（物件誤鎖降 **43–100%**）、回溯標註誤差降 **42–71%** | Docker `rf-emg`，`T00_d1_G / d2_G` 6 物件擁擠場景（每組 400 試次） | `src/assist/closed_loop_fw.py` |
| **前臂 IMU 相對離合 360° vs 離散 4 方向** | 4,000 試次 **100.0% 成功、0 碰撞**；對先驗誤覆寫 **11–17% → 0%**；錯先驗覆寫 **200–400 ms**；Jerk 降 **18–20%**；肌電出力步數降 **18–22%** | `3obj` 與 `crowded` 配對壓測（EMG 窗誤差 0.10） | `src/assist/dual_rate_bench.py` |

### 2026-11 凍結基線與板端實測（`rtl_task_s7f`，詳見 `report.md` 第 35 節）

| 指標 | 數值 | 說明 / 來源 |
| :--- | :--- | :--- |
| PC 送窗 → STM32 回傳分類延遲 | P50 **6.70 ms**、P95 **7.20 ms**、P99 **7.38 ms** | 板端 FreeRTOS 壓力測試（含 UART 921600，`report.md` 35.37） |
| 板上收縮 LDA 重解耗時 | **3.9 ms**（任務標籤更新 4.7 ms，低優先 task 不影響推論） | STM32H753 480 MHz 實測（35.23、35.37） |
| 板端 vs PC C99 參考實作 | 預測**逐視窗位元一致** | 同一份 `src/c/`（35.13–35.14、35.39） |
| 凍結版韌體用量 (`rtl_task_s7f`) | Flash 26,056 B；靜態 RAM 370,220 B（512 KB 之 70.6%） | linker 輸出，可自 `firmware/` 逐位元重建（35.102） |
| 控制層 UDP↔TCP 轉送來回時間 | **1.0 ms** | `udp_tcp_relay.py` ack 實測（35.85） |

*(註：實體 Kinova Gen3 7-DoF 上機驗證排定於階段二進行，事前已完成假硬體測試、故障注入、Gazebo 彩排與試驗流程腳本 `lab_kit/SOP_Kinova實機.md`。)*

---

## 資料夾結構導覽

| 路徑 | 內容說明 |
| :--- | :--- |
| `src/c/` | STM32H753 邊緣 C99 核心（特徵擷取、Centered Log-Euclidean `RTL_ONLINE_R4`、收縮 LDA、`rt_lda.c` 即時迴圈、通訊協定） |
| `firmware/` | STM32CubeMX + CMake 韌體專案與可重現建置腳本（[`firmware/README.md`](firmware/README.md)） |
| `src/assist/` | 共享自主核心：`modes.py`（`ux_v3` + C2 雙速衝突覆寫 + `ImuClutch`）、`grasp_pose.py`（3D PCA 站／躺姿自動 `Rd` + SLERP）、`kin.py`（Gen3 7-DoF IK）、`labeler.py`、`closed_loop_fw.py`、`dual_rate_bench.py` |
| `src/pc/` | Windows 端橋接與實驗面板：`TrignoBridge.cs`、`udp_tcp_relay.py`（透明轉送 EMG / IMU / LLM 先驗）、`TaskScreen.cs`、`ExperimentPanel.cs` |
| `src/pc/sim/` | ROS 2 Humble / Gazebo 節點：`assist_ros.py`（實機共用）、`vision_depth_cluster_ros.py`（免標記深度聚類 + PCA）、`llm_prior_node.py`（Gemini Structured JSON + 離線備援）、`imu_mouse_pad.py`（滑鼠模擬 IMU 控制板）、`make_world.py`、`assist_world_crowded12.world`（0 AprilTag 6 瓶場景） |
| `src/pc/s7_test/` | 上機前演練、故障注入（掉封包／斷線）與迴圈抖動檢查 |
| `lab_kit/` | 實驗室 SOP 與受試者實驗設計（`SOP_自我測試.md`、`SOP_Kinova實機.md`） |
| `tools/` | `emg-iot/`（MQTT → TimescaleDB → Grafana 訊號品質告警）與 `local-monitor/`（本地 Ollama 只讀監看） |
| `docs/` | 研究藍圖（`docs/design/`）、接手與續作指南、AI 提示範本、論文初稿、文獻整理與早期隨機森林歷史文件（`docs/history/`） |
| `report.md` & `results/` | 依時間序記錄之完整實驗紀錄正本與原始數據（CSV / TXT） |
| `docker/` | 科學分析容器 `rf-emg:latest`（固定版本 Python 3.12、gcc、arm-none-eabi-gcc） |

---

## 快速開始（零硬體離線驗證與互動試玩）

### 1. 執行全套無硬體自測（僅需 Python 3 + NumPy + OpenCV）
```bash
git clone git@github.com:momotoofurry/pppp.git ~/model-leaf && cd ~/model-leaf

# 共享自主 0 碰撞回歸 + C2 雙速覆寫與 IMU 單元測試
python3 src/assist/modes_test.py | tail -n 2
python3 src/assist/modes_assist_test.py | tail -n 1
python3 src/assist/dual_rate_bench.py --unit-test --trials 0

# 直立 / 躺姿 3D PCA 抓取姿態 + Kinova Gen3 IK + 無標記深度聚類 + LLM 先驗 + 滑鼠 IMU 協定
python3 src/assist/grasp_pose.py --self-test
python3 src/pc/sim/vision_depth_cluster_ros.py --self-test
python3 src/pc/sim/llm_prior_node.py --self-test
python3 src/pc/sim/imu_mouse_pad.py --self-test
```

### 2. 配對基準測試（離散 sEMG vs IMU+sEMG 360°）
```bash
python3 src/assist/dual_rate_bench.py --compare-imu --trials 200 --scene both
```

### 3. 互動式 RViz / Gazebo 滑鼠模擬 IMU + Pinch 試玩（WSL2 ROS 2 Humble）
開 3 個終端機：
```bash
# 終端機 1：啟動 Kinova Gen3 + 2F-85 模擬（RViz；完整物理可改跑 gen3_gazebo.sh）
bash src/pc/sim/gen3_sim.sh

# 終端機 2：啟動雙速共享自主控制器（6 瓶場景可將 3obj 換成 crowded12）
source /opt/ros/humble/setup.bash
python3 src/pc/sim/assist_ros.py board --scene 3obj --dual-rate --imu-clutch --grip gripper --lock-rule intent

# 終端機 3：啟動滑鼠模擬前臂 IMU + Pinch 離合控制板（左鍵按住拖曳=Pinch+IMU、右鍵=否決、C=夾、O=放、1-6=模擬 LLM 先驗）
python3 src/pc/sim/imu_mouse_pad.py --scene 3obj
```

---

## 研究慣例與歷史脈絡
- **判準先寫、再跑**：所有統計結論皆先寫預註冊判準再跑數據；容量換算一律 **1 KB = 1024 B**。
- **版本演進**：早期（`report.md` 第 1–34 節）重現並壓縮自我校正隨機森林（Jiang et al., 2024），外部驗證後轉為收縮 LDA ＋ 任務回溯標籤主線（第 35 節），並於 2026-12 升級為 Centered Log-Euclidean 4-ch 跨穿戴自校準 × 前臂 IMU 離合 × LLM 語意覆寫共享自主 × 無標記 3D PCA 躺姿抓取之完整閉環架構。早期歷史文件完整保留於 [`docs/history/`](docs/history/)。
