# 在微控制器上每次配戴自我校正的肌電介面與機械臂閉迴路控制

碩士論文研究的程式、STM32H753 韌體、ROS 2 / Gazebo 模擬環境、實驗工具與研究紀錄（NYCU BMA Lab，2026-10 ～ 2026-12）。

**一句話**：sEMG 手勢介面重新配戴後常因電極位移與阻抗變化而退化。本專案以 **4 通道前臂 sEMG** 搭配 **STM32H753 單晶片邊緣運算**，透過 **4×4 AIRM 黎曼切空間＋對數振幅特徵（R16/R20）** 與 **任務完成後確認的事後標籤（Hindsight Labels）**，在片上以閉式充分統計量增量更新縮減 LDA，並驅動 **Kinova Gen3 7-DoF ＋ Robotiq 2F-85** 安全完成取放任務。

> - 研究紀錄正本（所有預先登錄與實測出處）：[`report.md`](report.md)（第 35 節為主線）
> - 系統分層細節：[`ARCHITECTURE.md`](ARCHITECTURE.md)
> - 接手／換機／文獻：[`docs/接手指南.md`](docs/接手指南.md)、[`docs/接續工作指南.md`](docs/接續工作指南.md)、[`docs/literature/`](docs/literature/)、[`docs/AI提示範本.md`](docs/AI提示範本.md)

---

## 系統全貌（已驗證之 STM32 `s7_4ch_r20` 閉迴路主線）

```mermaid
flowchart LR
    T["Delsys Trigno Avanti<br/>4-ch 目標肌肉, 2 kHz"] -->|TCP 50041| B["PC: TrignoBridge.exe<br/>僅轉送原始 int16 樣本"]
    B -->|"UART 921600"| M["STM32H753 (s7_4ch_r20)<br/>40D Log + 10D AIRM TS<br/>OAS LDA + 600 窗 seqlock"]
    M -->|"S7 指令 + PRED 心跳"| B
    B -->|UDP 50556| R["udp_tcp_relay.py<br/>來回 1.0 ms"]
    R -->|TCP 50560| A["ROS 2: assist_ros.py<br/>兩模式 0 碰撞 + 意圖鎖定"]
    A -->|"JointTrajectory + 2F-85"| K["Kinova Gen3 7-DoF<br/>+ Robotiq 2F-85"]
    A -.->|"任務確認事後標籤 (labeler.py)"| R
    R -.-> B
    B -.->|"RTL_LABEL_RANGE"| M
```

---

## 已預先登錄與實機驗證之核心指標（1 KB = 1024 B）

> 所有數字皆取自 [`report.md`](report.md)，明確區分公開跨日資料、作者本人同日重配戴測試（`n=1`）、板端實測與模擬測試。

| 項目 | 實測數值 | 驗證條件與限制 | report 節次 |
| :--- | :--- | :--- | :---: |
| **公開跨 29 天 4-ch 特徵增益（`Log40D+TS10 (RA)`）** | 當天校正 **88.73%**（+11.37 vs Base, 43/43）；跨日累積 **91.41%**（+10.45, 42/43）；**零樣本跨日 81.55%**（+15.05, 43/43） | GrabMyo 公開資料集（**43 位健康受試者**，Day 1 / 8 / 29，7 類，4 通道） | 35.110 |
| **S7 預先登錄四項確認（P1/P2、R16、R19、R20）** | 凍結板任務成功率 **97.6%**、休息誤觸 **1.39 次/分**；R16 **+5.0 點**；R19 誤標 **1.9%**；R20-A **+6.11**、R20-B **+1.35**（全數 PASS） | 作者本人 `T00_d1_S / d2_S`（**n = 1，同日不畫框拆掉重貼、間隔約 25 分鐘**，非隔夜跨日） | 35.111 |
| **STM32H753 `s7_4ch_r20` 實機燒錄與 2 kHz 重播** | Flash **34.05 KB**、AXI RAM **305.87 KB**；PC vs 板子 **1,000 / 1,000 窗 100.000% 逐位元一致**；端到端中位延遲 **5.95 ms**（P99 **6.76 ms**）；完整 450 窗 AIRM+LDA 擬合 **378.88 ms** | 實體 NUCLEO-H753ZI（480 MHz，UART 921600，0 掉封包；`learn_task` stack 峰值 1,884/2,048 B 待擴至 4 KB） | 35.112–35.113 |
| **真韌體擁擠場景閉迴路模擬（`s7_4ch_r20`）** | **800 / 800 試驗 100.0% 成功**；開事後標籤後保留集錯向步數 d1 **−3.14 點**、d2 **−0.66 點**，d2 誤鎖 **0.55 → 0.27 次/試驗** | `closed_loop_fw.py`（6 物體擁擠場景，`T00_d1_S / d2_S` 真實錄音＋真 C99 韌體，模擬使用者） | 35.113 |
| **控制層轉送延遲** | 來回 **1.0 ms** | `udp_tcp_relay.py` ack 實測 | 35.85 |
| **重要實驗決議（不重複誇大）** | EMG 信心調速（35.94）與純離散路徑導引輔助（35.99–35.100）在實機試次數下檢定力不足（9–19%），**不在實機比較導引輔助** | 實機 Kinova 聚焦可行性（K1）與實機事後標籤（K3），或升級受試者實驗典範 | 35.94、35.99–35.100 |

---

## 2026-12 探索性原型（尚未經預先登錄與實體真人驗證）

> 以下為 2026-12 開發之 opt-in 實驗原型，**尚未取代已通過預先登錄之 `s7_4ch_r20` 主線**；是否納入最終碩論待進實驗室 Go/No-Go 硬體檢核（確認 5 類同構手勢分離度、IMU 串流來源與真人實驗設計）後定案，文獻初查見 [`docs/literature/文獻搜尋_2026-12-10_具身雙速共享自主.md`](docs/literature/文獻搜尋_2026-12-10_具身雙速共享自主.md)：

- **雙速語意先驗與衝突覆寫原型**（`src/pc/sim/llm_prior_node.py`、`src/assist/modes.py --dual-rate`、`src/assist/dual_rate_bench.py`）：Gemini Structured JSON 先驗 + 信心門控對數先驗退火覆寫；目前僅完成軟體單元測試與合成使用者基準（非真人實驗證明）。
- **前臂 IMU 相對歸零離合與滑鼠模擬試玩**（`modes.py ImuClutch`、`assist_ros.py --imu-clutch`、`src/pc/sim/imu_mouse_pad.py`）：模擬 360° 連續指向與 5 類直覺手勢；實機待確認 Delsys Avanti Port `50044` 是否有 IMU（`report.md` L3608 已確認 IM 感測器不串流）或改接實驗室 Xsens MTw。
- **免 AprilTag 腕部深度聚類與 3D PCA 站／躺姿自動夾爪姿態**（`src/pc/sim/vision_depth_cluster_ros.py`、`src/assist/grasp_pose.py`、`src/pc/sim/assist_world_crowded12.world`）：Gazebo 完美深度下 OpenCV 向量化 2.57 ms/幀、7 種站／躺姿態 Gen3 IK 達 0.00 mm；實機僅適用不透明物體（透明玻璃器皿易失效）。
- **`RTL_ONLINE_R4` 編譯消融選項**（`src/c/rt_lda.c`，預設 `0` 關閉）：在單位矩陣取切空間並扣 session 平均；因後續仍有 z-score，代數上等同拿掉 AIRM 同餘對齊（RA），僅供與預先登錄 R20 做消融比較，**不取代 R20**。

---

## 資料夾結構導覽

| 路徑 | 內容說明 |
| :--- | :--- |
| `src/c/` | STM32H753 純 C99 核心（`features.c`、`riemann4.c` AIRM、`ldacal.c`、`rt_lda.c`、`decision.c`） |
| `firmware/` | STM32CubeMX + CMake 韌體專案與逐位元重建腳本（[`firmware/README.md`](firmware/README.md)） |
| `src/assist/` | 兩模式防撞控制（`modes.py`）、事後標註（`labeler.py`）、Gen3 7-DoF IK（`kin.py`）、真韌體閉迴路（`closed_loop_fw.py`），及探索原型（`grasp_pose.py`、`dual_rate_bench.py`） |
| `src/pc/` | Windows 端工具：`TrignoBridge.cs`、`udp_tcp_relay.py`、`TaskScreen.cs`、`ExperimentPanel.cs` |
| `src/pc/sim/` | ROS 2 / Gazebo：`assist_ros.py`（實機共用）、`kinova_trials.py`、`vision_depth_cluster_ros.py`、`llm_prior_node.py`、`imu_mouse_pad.py`、`make_world.py` |
| `src/pc/s7_test/` | 上機前演練、故障注入與迴圈抖動檢查 |
| `lab_kit/` | 實驗室 SOP（`SOP_自我測試.md`、`SOP_Kinova實機.md`、`實驗設計_Kinova實機.md`） |
| `tools/` | `emg-iot/`（MQTT → TimescaleDB → Grafana 訊號品質監控）與 `local-monitor/`（只讀本地監看） |
| `docs/` | 接手與續作指南、論文初稿（`docs/thesis/`）、文獻檢索（`docs/literature/`）、IRB 草稿（`docs/irb/`）、設計筆記與早期歷史文件（`docs/history/`） |
| `report.md` & `results/` | 依時間序記錄之研究正本與原始數據（CSV / TXT） |
| `docker/` | 科學分析容器 `rf-emg:latest`（Python 3.12、gcc、arm-none-eabi-gcc） |

---

## 快速開始（無硬體自測與互動試玩）

```bash
git clone git@github.com:momotoofurry/pppp.git ~/model-leaf && cd ~/model-leaf

# 核心控制與回歸測試（僅需 Python 3 + NumPy）
python3 src/assist/modes_test.py | tail -n 2
python3 src/assist/modes_assist_test.py | tail -n 1
python3 src/assist/labeler_test.py | tail -n 1
python3 src/pc/sim/kinova_trials_test.py | tail -n 1

# 2026-12 探索原型自測（需 OpenCV）
python3 src/assist/dual_rate_bench.py --unit-test --trials 0
python3 src/assist/grasp_pose.py --self-test
python3 src/pc/sim/vision_depth_cluster_ros.py --self-test
python3 src/pc/sim/llm_prior_node.py --self-test
python3 src/pc/sim/imu_mouse_pad.py --self-test
```

**RViz 互動試玩（WSL2 ROS 2 Humble）**：終端機 1 跑 `bash src/pc/sim/gen3_sim.sh`，終端機 2 跑 `python3 src/pc/sim/assist_ros.py keys --scene 3obj --grip gripper --lock-rule intent`（鍵盤試玩），或加上 `board --dual-rate --imu-clutch` 搭配終端機 3 `python3 src/pc/sim/imu_mouse_pad.py` 試玩滑鼠模擬前臂 IMU 離合。

---

## 研究方法慣例
- **判準先寫、再跑**：所有主結論皆先凍結預先登錄判準再跑數據；負面結果如實寫入 `report.md`。
- **大小一律 `1 KB = 1024 B`**。
- **歷史演進**：早期（`report.md` 第 1–34 節）重現並壓縮自我校正隨機森林（Jiang et al., 2024），外部驗證未見確認增益後轉為收縮 LDA＋事後任務標籤主線（第 35 節），並於 35.110–35.113 升級為 4-ch 對數振幅＋AIRM 黎曼切空間韌體 `s7_4ch_r20`。早期文件保留於 [`docs/history/`](docs/history/)。
