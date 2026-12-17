# Kinova Gen3 + STM32H753ZI 跨日閉迴路實機操作手冊（R21 精簡實戰版）

> 對應韌體：`s7_4ch_r21_k9` ＋ 2026-12-17 全類別對齊修正（Bare-metal `blink.bin` `39,712 B`、MD5 `0fcdeefb...`，見 [CORRECTION_2026-12-17_EMG_COLUMNS.md](../results/tnsre_r21/CORRECTION_2026-12-17_EMG_COLUMNS.md) §2.5）。2026-12-17 已燒錄並以 2 kHz 回放重驗（300/300）。板上若是 `0b037979...`（3 類即對齊的舊版），`preflight_win.ps1` 會擋下。`PREREG_R21_ADDENDUM` 的 `21a2d7a6...` 是 12/10 舊版，不要燒。  
> 對應設定檔：[t1_r21.yaml](../src/assist/profiles/t1_r21.yaml)（`scene` = 平面桌面場景檔＋`scene_sha256` 鎖定、90 s 單題限時、`--grip gripper --grip-check --lock-rule intent`）  
> 安全總原則：**急停一直在協助者手邊；每一步過關再進下一步；任何異常立即急停。**

**路徑慣例（全篇適用）**
- WSL 每個終端機開啟後**先 `cd ~/model-leaf`**（repo 根目錄）；Windows 端 PowerShell 先 `cd \\wsl.localhost\Ubuntu-22.04\home\momo1234\model-leaf`（同一個 repo，`.exe` 與 `.py` 都從這裡執行）。
- 紀錄檔分兩處：**Windows 端（EMG、MCU、TaskScreen、Pre/Post-Probe、重載 JSON）寫本機硬碟 `D:\r21_data\<ID>\`**（WSL 內看到的是 `/mnt/d/r21_data/<ID>/`），WSL 端（機械臂、試驗）寫 **`data/<ID>/`**。`data/` 已列入 `.gitignore`；WSL 檔案若寫在別處，`--profile t1_r21` 會因「工作目錄有未提交檔案」拒絕啟動。
- `<ID>` 為受試者代碼（如 `T01`，絕不用真名）。

---

## 0. 上機前 5 分鐘檢查（不開機械臂電源）

1. **WSL 時鐘穩定檢查**（開新 WSL 執行，必過）：
   ```bash
   python3 src/pc/s7_test/loop_jitter.py 300
   ```
   > 通過條件：`PASS`（單調時鐘與硬體時鐘速率差 `< 0.1%`，無 `> 0.1 s` 停頓）。
2. **確認控制電腦有線接手臂**（禁 Wi-Fi），於 WSL 測試 `ping <手臂IP>`。
3. **一鍵上機前檢查**（兩邊都要 `READY`；只讀，不改任何東西，只建立兩個資料夾）：
   ```bash
   python3 tools/preflight.py --id <ID> --arm-ip <IP>
   ```
   > 檢查 repo 乾淨且與 GitHub 同步、場景檔 SHA 與 yaml 一致（仍是範本時提醒）、跑全部 6 支測試（含本手冊指令對照 `test_sop_commands.py`）、ping 手臂，並建立 `data/<ID>/`。加 `--jitter` 可順便跑完第 1 項（5 min）。
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\preflight_win.ps1 -Id <ID>
   ```
   > 檢查 Python 套件、兩個 `.exe` 比 `.cs` 新、COM6 存在且沒被占用、**經 ST-LINK 讀回板上韌體並比對 `t1_r21.yaml` 的 `firmware_md5`**（只讀，讀完會重開板子）、`D:\r21_data\<ID>\` 與剩餘空間、Trigno Control Utility 是否已開。韌體 MD5 不符時**不要開始**。
4. **編譯／確認最新 Windows `TrignoBridge.exe` 與 `TaskScreen.exe`**（若有更新 `.cs`；`/codepage:65001` 必加，否則中文變亂碼）：
   ```powershell
   & "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /optimize+ /codepage:65001 /target:exe /out:build\pc\TrignoBridge.exe src\pc\TrignoBridge.cs
   & "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /optimize+ /codepage:65001 /target:winexe /out:build\pc\TaskScreen.exe src\pc\TaskScreen.cs
   ```
5. **產生 Day-2 試驗清單**（12 題計分＋2 題練習；場景自動取自 `t1_r21.yaml`：6 個小物各 2 次、左右放置框各 6 次）：
   ```bash
   python3 src/pc/sim/kinova_trials.py make --profile t1_r21 --n 12 --practice 2 --seed <YYYYMMDD> --out data/<ID>/trials_<ID>_d2.csv
   ```
6. **確認 4 顆感測器的 TCU slot，寫成 `<SLOTS>`**（每天都做；Trigno Control Utility 開著、4 顆貼好並開機，**不必接 STM32**）：
   ```powershell
   .\build\pc\TrignoBridge.exe check --tcu 127.0.0.1 --seconds 20 --out D:\r21_data\<ID>\<ID>_slot_check.csv
   ```
   > 錄製的 20 s 內**依序**用力做：腕背伸（Ch1 背側）、橈偏（Ch2 橈側）、握拳（Ch3 腹側）、尺偏（Ch4 尺側），各約 3 s。列表中 RMS 明顯大的 4 個 slot 就是這 4 顆；依 Ch1→Ch4 的貼附位置排好，寫兩次，用冒號連起來，就是 `<SLOTS>`（例：T00 為 `16:11:15:5:16:11:15:5`）。**板子只用 Ch1–Ch4**：不加 `--slots` 時預設是 slot 1–8，感測器不在 slot 1–4 的話板子收到的是空通道。Day 2 必須用與 Day 1 **完全相同**的 `<SLOTS>`（寫進手寫紀錄；`postcheck.py` 會比對）。

---

## 1. 啟動機械臂驅動與場景校正

1. **啟動 Kortex ROS 2 驅動（WSL 終端機 1）**：
   ```bash
   ros2 launch kortex_bringup gen3.launch.py robot_ip:=<IP> gripper:=robotiq_2f_85 dof:=7 launch_rviz:=false
   ```
2. **慢速回起點確認**（無物體、手放急停）：
   ```bash
   python3 src/pc/sim/assist_ros.py start --start-rate 10
   ```
   > 通過條件：無關節繞遠路、`measured tool < 10 mm`、`largest joint diff < 5 deg`。
3. **桌面小物擺放與開局深度視覺校驗**（不需架子；6 個**剛性、寬 `4.0–6.5 cm`**、高 `8–12 cm` 能站穩之小物，**置中對稱、等距 11 cm** 平放桌面；**左右兩側各 1 個紙膠帶放置框**；零越架、左右搬運 50/50；範本見 [tabletop_scene.json](tabletop_scene.json)）。
   > **機械臂載入的座標＝`t1_r21.yaml` 的 `scene` 檔**，且啟動時會比對 `scene_sha256`。實際擺放必須和這個檔案一致；目前預設為範本 `lab_kit/tabletop_scene.json`。
   - **首次建立實驗室場景檔**（只做一次；手臂在起點看桌面，掃描 8 幀點雲取中位數後自動關閉相機節點；已存在時拒絕覆蓋，須加 `--force`）：
     ```bash
     python3 src/pc/sim/vision_depth_cluster_ros.py --expected 6 --shelves-from lab_kit/tabletop_scene.json --snapshot-scene lab_kit/lab_scene.json
     sha256sum lab_kit/lab_scene.json
     ```
     接著**在任何收案之前**把 `t1_r21.yaml` 的兩行改成 `scene: lab_kit/lab_scene.json` 與 `scene_sha256: <上面印出的值>`，然後提交（不提交的話 repo 不乾淨，`--profile t1_r21` 不會啟動）：
     ```bash
     git add lab_kit/lab_scene.json src/assist/profiles/t1_r21.yaml
     git commit -m "lab: lock R21 tabletop scene"
     ```
   - **每次受試者開跑前快速校驗**（自動讀取與 yaml 相同的場景檔；拒絕缺物或額外雜物；誤差皆 `< 20 mm` 回傳 `0`，否則回傳 `2` 提示人工移正，**絕不改寫場景檔**；PASS/FAIL/TIMEOUT 皆寫入報告並關閉相機節點）：
     ```bash
     SCENE=$(awk '/^scene:/{print $2}' src/assist/profiles/t1_r21.yaml)
     python3 src/pc/sim/vision_depth_cluster_ros.py --verify-scene "$SCENE" --tol-mm 20 --report-json data/<ID>/<ID>_precheck.json
     ```
   - **人工雙重目視確認**（2 秒）：6 個小物的左右順序未互換（深度分群不辨識顏色；試驗提示以「左起第 k 個」稱呼，左＝從手臂後方看的左邊），且**左右 2 個**紙膠帶放置框沒有移位。首次佈置完用 `assist_ros.py keys` 確認夾爪對準各小物，並實際拿放 1 次不碰鄰物。

---

## 2. Day 1（兩階段註冊＋熟悉練習，約 25 分鐘）

> Day-2 的模型是從 Day-1 **TaskScreen 提示段**（`<ID>_d1_S_task.csv` 的 `cue_on/cue_off`）＋原始 EMG 重播出來的（`day2_reload.py`）。因此 Day 1 也用同一支程式註冊，讓 Day 1 練習用的模型、Day 2 重載的模型與離線 `Static` 是**同一個**。**不要在橋接視窗手打 `cal` / `lockw` / `calibrate`**。

1. 於前臂近端 1/3 處，以 **90° 等距環狀貼附 4 顆 Delsys Avanti**（Ch1 背側 0°、Ch2 橈側／拇指側 90°、Ch3 腹側 180°、Ch4 尺側／小指側 270°；箭頭一律朝手腕，不刻意尋找單一肌腹，與預鎖定 `[0, 2, 4, 6]` 對稱環狀子集一致；記錄鬆緊帶記號與 slots）。
2. **啟動 Windows `TrignoBridge.exe`（錄製用）**（`--preset s7_r21` 會自動先發 `RTL_FORGET`，再設定 `0x1CF`、`gate 50 2`、`reject 0 0 5 2`、`report 3`）：
   ```powershell
   .\build\pc\TrignoBridge.exe run --port COM6 --tcu 127.0.0.1 --slots <SLOTS> --firmware lda --classes 9 --preset s7_r21 --fwd-pred 1 --udp 50555,50556 --task-udp 50559 --emg-csv D:\r21_data\<ID>\<ID>_d1_S_emg.csv --mcu-csv D:\r21_data\<ID>\<ID>_d1_S_mcu.csv --ops-csv D:\r21_data\<ID>\<ID>_d1_S_ops.csv
   ```
3. **註冊提示段（約 2.5 分鐘）**：另開 PowerShell，啟動提示畫面，按空白鍵開始。7 個 S7 手勢 × 3 輪，每個提示 4 s：
   ```powershell
   .\build\pc\TaskScreen.exe --subject <ID> --day 1 --cond S --out D:\r21_data\<ID> --gestures seven --segments labelled --reps 3 --cue 4
   ```
   > 產出 `D:\r21_data\<ID>\<ID>_d1_S_task.csv`。第 1 輪＝Phase 1（鎖定白化 `W_bb`），第 2–3 輪＝Phase 2（OAS-LDA）。做錯就整段重錄，`--cond` 改用 `T`（檔名同步改 `_d1_T`）；不要刪檔。
4. **把模型寫進板子**：在橋接視窗按 `Ctrl+C` 關閉（釋放 COM6），然後執行：
   ```powershell
   python src\pc\day2_reload.py --no-sim --day-dir D:\r21_data\<ID> --day-name <ID>_d1_S --port COM6 --out-json D:\r21_data\<ID>\<ID>_d1_enroll.json
   ```
   > 通過條件：印出 `[LIVE RELOAD OK]`（兩次 `FIT = 0`，且兩次的 `lock_w`、`gate_thr` 相同）。`<ID>_d1_enroll.json` 是 Day-2 的比對基準，務必保存。  
   > 選配離線核對（WSL，需 gcc）：`python3 src/pc/day2_reload.py --day-dir /mnt/d/r21_data/<ID> --day-name <ID>_d1_S`。
5. **熟悉練習（3–4 次取放，不計分）**：重新開橋接（同樣加 `--slots <SLOTS>`），但**不加 `--preset`**（加了會清掉剛寫入的模型），檔名改 `_d1_P`；然後照 §3.5 的指令操作手臂，檔名中的 `d2` 一律改為 `d1`，試驗清單用：
   ```bash
   python3 src/pc/sim/kinova_trials.py make --profile t1_r21 --n 0 --practice 4 --seed <YYYYMMDD> --out data/<ID>/trials_<ID>_d1.csv
   ```
   > Day-1 練習中的線上更新只影響當天；Day 2 一律從 `_d1_S` 重新載入。
**5＋（探索性追加，選做，約 15 min）Day 1 日常活動閒置段**：[AMENDMENT_2026-12-17](../results/tnsre_r21/AMENDMENT_2026-12-17_EXPLORATORY_BLOCKS.md)，不屬於 R21 預註冊分析；累了就跳過，Day 2 那段比較重要。
   - 熟悉練習做完後**先關 `assist_ros.py`、Kinova 解除武裝**，`_d1_P` 的橋接**保持錄製不要關**。
   - 照畫面做 7 種日常活動，每種 2 分鐘，中間 10 s 換手：打字 → 寫字 → 滑手機 → 喝水 → 邊講話邊比手勢 → 整理桌面 → 撐桌調整坐姿。喝水用**裝滿水的杯子或水瓶**；整理桌面要搬書、水瓶這類有重量的東西；撐桌是用感測器那隻手撐住桌面或扶手挪動身體（行動不便者最常做、也最容易被誤認成手勢的動作）。**照平常的樣子做，不要刻意放鬆或避免手腕動作**。
   - 活動中發生意外（打噴嚏、不小心做出手勢、扯到線）就按 `m` 記時間點；按 `n` 可以打一句註記。
   ```powershell
   python src\pc\run_adl_block.py --out D:\r21_data\<ID>\<ID>_d1_adl_task.csv
   ```
6. **Day 1 資料檢查**（離開前；只讀）：
   ```bash
   python3 tools/postcheck.py --id <ID> --day 1
   ```
   > 必須 `COMPLETE`：EMG 2000 Hz、4 頻道都有訊號、7 個手勢各 ≥ 2 次提示且落在錄音時間內、`<ID>_d1_enroll.json` 存在。若當天改用 `--cond T` 重錄，加 `--cond T`。`FAIL` 就當場補錄，不要等到 Day 2 才發現。

---

## 3. Day 2（$\ge 24\text{ h}$ 後自行重戴＋Design C 閉迴路實驗）

1. **受試者自行重戴 4 顆感測器**（4 min，記錄與 Day-1 環狀記號的偏差）。**操作者 2 秒防呆確認**：感測器編號 `1–4` 對應正確的 90° 象限（背／橈／腹／尺），且箭頭一律朝手腕、沒有裝反（保留自然重戴位移，只防頻道互換或裝反）。
2. **重載 Day-1 模型並和 Day 1 比對**（~1 min，不必重錄手勢；橋接此時**不要**開著）：
   ```powershell
   python src\pc\day2_reload.py --no-sim --day-dir D:\r21_data\<ID> --day-name <ID>_d1_S --port COM6 --expect-json D:\r21_data\<ID>\<ID>_d1_enroll.json --out-json D:\r21_data\<ID>\<ID>_d2_reload.json
   ```
   > 通過條件：`[LIVE RELOAD OK]` **且** `[MATCHES DAY 1]`，即 `lock_w`、`gate_thr`、10 s 指紋視窗數與指紋 SHA-256 都和 Day 1 完全相同。腳本最後一次是 `RTL_FORGET` 後的乾淨重載，所以 `proto_n[REST] == 0`。出現 `RELOAD MISMATCH` 就**停止實驗**，先查韌體 MD5 與檔案。
3. **啟動 Windows 橋接與中繼**（**不加 `--preset`**，不重新註冊，只串流）：
   ```powershell
   .\build\pc\TrignoBridge.exe run --port COM6 --tcu 127.0.0.1 --slots <SLOTS> --firmware lda --classes 9 --fwd-pred 1 --udp 50555,50556 --task-udp 50559 --emg-csv D:\r21_data\<ID>\<ID>_d2_emg.csv --mcu-csv D:\r21_data\<ID>\<ID>_d2_mcu.csv --ops-csv D:\r21_data\<ID>\<ID>_d2_ops.csv
   ```
   ```powershell
   python src\pc\udp_tcp_relay.py --udp 50556 --task 50559 --rtt D:\r21_data\<ID>\<ID>_d2_rtt.csv
   ```
4. **Pre-Probe（漂移基準，約 2.7 min；不開機械臂，全程零 `cal`、零標籤）**：唯讀提示腳本，6 個主動手勢各 1 次（`4.0 s` 提示＋`2.5 s` 間隔）＋`2.0 min` **純桌面靜止**（絕勿在 `TrignoBridge` 鍵入 `cal`）：
   ```powershell
   python src\pc\run_probe_cues.py --mode pre --out D:\r21_data\<ID>\<ID>_d2_pre_task.csv
   ```
   > **Probe 一律在 Windows 跑**：提示時間要和 EMG 用同一個時鐘（TrignoBridge 的 Windows 時鐘）。在 WSL 跑的話，兩邊時鐘沒有對齊，評分時提示段會錯位。
5. **Live `CB-LE-Conf` 實機閉迴路取放（約 13 min：2 題不計分暖身＋12 題計分；每 6 題休息 60 s）**：
   - **WSL 終端機 2（機械臂控制）**：
     ```bash
     python3 src/pc/sim/assist_ros.py board --profile t1_r21 --trial-port 50570 \
       --task-events data/<ID>/<ID>_d2_task_events.csv --events data/<ID>/<ID>_d2_board_events.csv \
       --log data/<ID>/<ID>_d2_assist_board.csv --labels data/<ID>/<ID>_d2_assist_labels.csv \
       --manifest data/<ID>/<ID>_d2_manifest.json --rejected data/<ID>/<ID>_d2_rejected_windows.jsonl \
       --effort-limit 25 --limit 2400
     ```
     > 結束（含 `Ctrl+C`）時寫出 `manifest.json` 與 `rejected_windows.jsonl`（被拒段落，Gate-3 次要分析 6 用），manifest 內記錄被拒段數。
   - **WSL 終端機 3（協助者試驗紀錄）**：
     ```bash
     python3 src/pc/sim/kinova_trials.py run --profile t1_r21 \
       --list data/<ID>/trials_<ID>_d2.csv --events data/<ID>/<ID>_d2_task_events.csv \
       --manifest data/<ID>/<ID>_d2_manifest.json --out data/<ID>/<ID>_d2_trials_result.csv
     ```
   - **操作與安全提醒**：
     - 前 2 題不計分練習即開啟閉迴路 `CB-LE-Conf`，作為無提示的冷啟動暖身。
     - 每題放下後，請受試者按 `S` 退回模式 1（觸發 `retract_confirmed` 與 `retract_done`）。`assist_ros.py` 隨即自動啟動**題間安全鎖定**（手臂停機 `v=0`）；鎖定生效後，協助者才伸手確認物體站穩並復位，再按 Enter 進下一題。
     - 若逾時卡在模式 2、`S` 手勢失效：協助者先扶住物體、確認桌面清空，再輸入 `f` + Enter。系統會依序**在原位張開夾爪（0.5 s）→ 沿 `-x` 直線退回安全平面 → 回起點**。
6. **強制前臂休息（2.0 min）＋ Post-Probe（T1 主對照測試，約 `6.0 min`）**：
   - 全程 `assist_ros.py` 已關閉、Kinova 解除武裝。FA 定義為 MCU S7 解碼輸出的 `PK_COMMAND`。全程零 `RTL_LABEL_RANGE`、零 `cal`。
   - 完成第 12 題後，**受試者坐姿、前臂完全放鬆 2.0 分鐘**（避免伸肌疲勞污染 Post-Probe 頻譜與靜止誤觸率）。
   - 唯讀提示腳本依序執行：
     - `18` 個主動手勢提示（6 類 × 3 次，每次 `4.0 s` 提示＋`2.5 s` 間隔，約 `2.0 min`）。
     - **`3.0 min` 純桌面靜止**（`rest_on`/`rest_off`，T1 共同主要安全指標）：前臂平放桌面完全放鬆，**嚴禁手臂抬舉或改變姿勢**。
     - **`1.0 min` 標準化手臂姿態干擾**（4 個姿態各 `15 s`：手肘彎曲／掌心朝下／掌心朝上／抬高 15 cm；記錄為 `posture_rest_on`/`posture_rest_off`）。只用於次要穩健度分析，**絕不計入 T1 主靜止**。要略過就加 `--posture-sec 0`，總長變為約 `5.0 min`。
     ```powershell
     python src\pc\run_probe_cues.py --mode post --out D:\r21_data\<ID>\<ID>_d2_post_task.csv
     ```
   - 實驗後，以同一份 `<ID>_d2_emg.csv` 離線重播 Day-1 `Static` 模型（`<ID>_d1_S`），完成配對主對照與 2×2 消融分析（T1 評分見第 8 步）。
**6＋（探索性追加，約 17 min）低力道嘗試＋日常活動閒置段**：[AMENDMENT_2026-12-17](../results/tnsre_r21/AMENDMENT_2026-12-17_EXPLORATORY_BLOCKS.md)，**排在 Post-Probe 之後**，不屬於 R21 預註冊分析，不影響 T1 評分。
   - **TrignoBridge 繼續錄（`_d2` 的 EMG／MCU 不要關），`assist_ros.py` 維持關閉、Kinova 解除武裝**。全程零 `cal`、零標籤。
   - **低力道嘗試（約 2 min）**：18 個提示（6 類 × 3），跟 Post-Probe 一樣，但**每次只用平常一半以下的力道**做出手勢，維持 4 s。畫面最後會印一行「純桌面靜止 0.0 s」，那是關掉的靜止段，可以忽略。
     ```powershell
     python src\pc\run_probe_cues.py --mode post --rest-sec 0 --posture-sec 0 --seed 2027 --out D:\r21_data\<ID>\<ID>_d2_light_task.csv
     ```
   - **日常活動閒置段（約 15 min）**：同 Day 1 的 5＋，7 種活動各 2 分鐘；意外按 `m`、註記按 `n`。
     ```powershell
     python src\pc\run_adl_block.py --out D:\r21_data\<ID>\<ID>_d2_adl_task.csv
     ```
   - 太累就只做日常活動段；低力道段可以略過。`postcheck.py` 對這兩段只會印 `INFO`／`PASS`／`WARN`，**不會影響 `COMPLETE`**。
7. **收尾（3 min）**：
   ```bash
   python3 tools/postcheck.py --id <ID> --day 2
   ```
   > 必須 `COMPLETE`：重載與 Day 1 一致、EMG 涵蓋 Pre/Post-Probe、Post-Probe 18 個提示＋3 min 靜止、12 題計分都有結果、manifest 乾淨（無 `dirty`、無排練旗標、ROS 稽核無錯）、被拒段落檔已寫出。  
   填寫 NASA-TLX；備份 Windows `D:\r21_data\<ID>\` 與 WSL `data/<ID>/` 兩個資料夾（含 `manifest.json`、`_d1_enroll.json`、`_d2_reload.json`）。

8. **T1 評分（WSL，約 5 min；收尾後即可跑）**：
   ```bash
   python3 src/r21_score_session.py --id <ID>
   ```
   > 必須 `VALID`。在韌體的 C 程式庫重建 Day-1 模型並凍結（`Static`），和板上即時預測（`Coupled`）在同一份 Day-2 EMG 上評分，寫出 `data/<ID>/<ID>_t1_score.json`（其中 `gate3_record` 直接給 `r21_gate3_stats.py --input` 用）。先檢查：重建的模型和 `_d1_enroll.json` 相同、Pre-Probe 板上與 C 程式庫逐窗一致（應 ≥ 99.9 %）、提示段的 EMG 能量明顯高於靜止段（提示時間對得上）。Day 1 若重錄成 `_d1_T`，加 `--cond T`。

**每天手寫紀錄（程式不會記）**：環狀貼附記號與 slots（Day 2 另記與 Day 1 的偏差）、Day 1／Day 2 實際開始時間（間隔 ≥ 24 h）、`preflight_win.ps1` 印出的韌體 MD5、每次急停／`f` 強制退回／異常的時間與原因、任何重錄（例如 `--cond T`）。

> **Day 2 時間合計約 32 min**：重戴 4＋重載 1＋Pre-Probe 2.7＋閉迴路 13＋休息 2＋Post-Probe 6＋收尾 3。加上 6＋ 探索性追加約 17 min，共約 49 min；Day 1 若做 5＋，多約 15 min。

---

## 4. 緊急處置速查
- **手臂異常移動／碰撞風險**：立刻按實體急停，當天記錄原因。
- **出現 `deadman`（>0.5 s 無心跳）、`track_hold`（>4 cm 追蹤誤差）或力矩保護**：手臂會自動停住。受試者先完全放鬆恢復；若重複出現，就中止並重跑第 0 節的 `loop_jitter.py`。
- **出現空抓（`!! 空抓`）**：夾爪自動張開並丟棄該次 `grip_close` 標籤，按 S（`down`）退出重新對準即可。
- **`--profile t1_r21` 拒絕啟動**：
  - `Working tree is dirty`：用 `git status` 找出寫錯位置的檔案，移到 `data/<ID>/`。
  - `scene SHA-256 mismatch`：場景檔被改過或沒提交，回到 §1.3 處理。
