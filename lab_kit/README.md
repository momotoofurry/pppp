# lab_kit：實機實驗用的檔案

## 現行（R21，`s7_4ch_r21_k9`）

| 檔案 | 用途 |
| :--- | :--- |
| [`SOP_Kinova_R21.md`](SOP_Kinova_R21.md) | 實機操作手冊：上機前檢查、Day 1 註冊、Day 2 閉迴路、Post-Probe、緊急處置 |
| [`tabletop_scene.json`](tabletop_scene.json) | 平面桌面場景範本（6 物體＋左右放置框）；`t1_r21.yaml` 的 `scene` 預設指向它，首次實驗室快照後改指 `lab_scene.json` |
| [`run_gazebo_emg_experiment.sh`](run_gazebo_emg_experiment.sh) | Gazebo 模擬中以 EMG 操作的實驗啟動腳本 |

實驗資料一律寫進 repo 根目錄的 `data/<ID>/`（已列入 `.gitignore`）。

## 舊流程（只供查歷史，不要用於 R21 收案）

| 資料夾 | 內容 | 年代 |
| :--- | :--- | :--- |
| [`legacy/selftest/`](legacy/selftest/) | EMG 自我測試套件：`SELFTEST.md`、`SOP_自我測試.md`、舊的 lab_kit 說明（`README.md`）與 `check/probe/replay/run/selftest_task/task/verify/warmup.bat` | 2026-11（T00 錄音、S7） |
| [`legacy/r20_kinova/`](legacy/r20_kinova/) | 第一版 Kinova 實機 SOP 與實驗設計 | 2026-11（R20，架子場景） |

## 舊路徑對照（2026-12-17 搬移）

`report.md`、`claude/memory/`、`slides/`、`docs/history/`、`docs/thesis/` 與 `.cs` 原始碼註解保留當時的舊路徑（歷史紀錄不改寫），請依下表對照：

| 舊路徑 | 新路徑 |
| :--- | :--- |
| `lab_kit/SELFTEST.md` | `lab_kit/legacy/selftest/SELFTEST.md` |
| `lab_kit/SOP_自我測試.md` | `lab_kit/legacy/selftest/SOP_自我測試.md` |
| `lab_kit/README.md`（舊版） | `lab_kit/legacy/selftest/README.md` |
| `lab_kit/{check,probe,replay,run,selftest_task,task,verify,warmup}.bat` | `lab_kit/legacy/selftest/*.bat` |
| `lab_kit/SOP_Kinova實機.md` | `lab_kit/legacy/r20_kinova/SOP_Kinova實機.md` |
| `lab_kit/實驗設計_Kinova實機.md` | `lab_kit/legacy/r20_kinova/實驗設計_Kinova實機.md` |
