# Kinova Gen3 + STM32H753ZI 跨日閉迴路實機操作手冊（R21 精簡實戰版）

> 對應韌體：`s7_4ch_r21_k9`（Bare-metal MD5 `21a2d7a6...`；FreeRTOS 選配 `s7_4ch_r21_k9_rtos` MD5 `e955296e...`）  
> 對應設定檔：[t1_r21.yaml](../src/assist/profiles/t1_r21.yaml)（`crowded12`、90 s 單題限時、`--grip gripper --grip-check --lock-rule intent`）  
> 安全總原則：**急停一直在協助者手邊；每一步過關再進下一步；任何異常立即急停。**

---

## 0. 上機前 5 分鐘檢查（不開機械臂電源）

1. **WSL 時鐘穩定檢查**（開新 WSL 執行，必過）：
   ```bash
   python3 src/pc/s7_test/loop_jitter.py 300
   ```
   > 通過條件：`PASS`（單調時鐘與硬體時鐘速率差 `< 0.1%`，無 `> 0.1 s` 停頓）。
2. **確認控制電腦有線接手臂**（禁 Wi-Fi），於 WSL 測試 `ping <手臂IP>`。
3. **編譯／確認最新 Windows `TrignoBridge.exe`**（若有更新 `TrignoBridge.cs`）：
   ```powershell
   & "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /out:TrignoBridge.exe src\pc\TrignoBridge.cs
   ```
4. **產生當日試驗清單**（12 題計分＋2 題練習，平衡覆蓋 6 瓶與 3 上層空架）：
   ```bash
   python3 src/pc/sim/kinova_trials.py make --profile t1_r21 --n 12 --practice 2 --seed <YYYYMMDD> --out trials_<ID>_d2.csv
   ```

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
3. **桌面小物擺放與「開機深度視覺自動定位」**（不需架子；隨意 6 個**剛性、寬 `4.0–6.5 cm`**、高 `8–12 cm` 能站穩之小物，**置中對稱等距 11 cm 平放桌面**，**左右兩側各留 1 個紙膠帶放置框**，零中繼越架且左右搬運 50/50 平衡；範本見 [tabletop_scene.json](tabletop_scene.json)）：
   - **首次建立實驗室場景檔**（手臂在起點看桌面，掃描 8 幀原始點雲取中位數後**自動關閉相機節點**；已存在檔案時會拒絕覆蓋防誤寫，須加 `--force` 才覆蓋）：
     ```bash
     python3 src/pc/sim/vision_depth_cluster_ros.py --expected 6 --shelves-from lab_kit/tabletop_scene.json --snapshot-scene lab_kit/lab_scene.json
     ```
     > 正式多受試者收案前，將產出的 `lab_kit/lab_scene.json` 與印出的 `sha256` 鎖進 `t1_r21.yaml`（`scene` 與 `scene_sha256`），確保視覺校驗與機械臂載入**位元一致的同一份檔案**。
   - **每次受試者開跑前快速校驗**（**不須手填 `--expected`**，自動讀取檔案內物體數；拒絕缺物或額外雜物；誤差皆 `< 20 mm` 回傳 `0`，否則回傳 `2` 提示人工移正且**絕不改寫 `lab_scene.json`**；PASS/FAIL/TIMEOUT 皆自動寫入報告並關閉相機節點）：
     ```bash
     python3 src/pc/sim/vision_depth_cluster_ros.py --verify-scene lab_kit/lab_scene.json --tol-mm 20 --report-json <ID>_precheck.json
     ```
   - **人工雙重目視確認**（2 秒）：確認 6 個小物的編號位置未互換（深度分群不辨識顏色），且右側 2 個紙膠帶放置框無移位；首次佈置完用 `assist_ros.py keys` 確認夾爪對準各小物並實際拿放 1 次不碰鄰物。

---

## 2. Day 1（首次兩階段註冊＋熟悉練習，約 25 分鐘）

1. 於前臂近端 1/3 處，以 **90° 等距環狀貼附 4 顆 Delsys Avanti**（Ch1 背側 0°、Ch2 橈側／拇指側 90°、Ch3 腹側 180°、Ch4 尺側／小指側 270°；箭頭一律朝向手腕，不刻意尋覓單一肌腹，與公開資料集預鎖定 `[0, 2, 4, 6]` 對稱環狀子集一致；記錄鬆緊帶記號與 slots）。
2. **啟動 Windows `TrignoBridge.exe`**（`--preset s7_r21` 會自動先發 `RTL_FORGET`＋設定 `0x1CF`、`gate 50 2`、`reject 0 0 5 2`、`report 3`）：
   ```powershell
   .\TrignoBridge.exe run --port COM6 --tcu 127.0.0.1 --firmware lda --classes 9 --preset s7_r21 --fwd-pred 1 --udp 50555,50556 --task-udp 50559 --emg-csv <ID>_d1_emg.csv --mcu-csv <ID>_d1_mcu.csv --ops-csv <ID>_d1_ops.csv
   ```
3. **兩階段註冊（依序鍵入，每次 `cal <g>` 自動收 4 s 後 `calend`）**：
   - **Phase 1（每類 1 次，鎖定 Day-1 白化 `W_bb`）**：依序 `cal 0`、`1`、`2`、`3`、`6`、`7`、`8` → 輸入 **`lockw`** → 確認回傳 `cble lock_w > 0`。
   - **Phase 2（每類 2–3 次，於 `W_bb` 空間訓練 OAS-LDA）**：依序各類做 2–3 輪 `cal <g>` → 輸入 **`calibrate`** → 確認回傳 `calibrated = 0`。
4. **Day-1 基線探針＋實機練習**：做 1 輪簡短提示確認品質，再做 3–4 次 `crowded12` 取放練習。保存 `<ID>_d1_emg.csv` 與 `<ID>_d1_task.csv`（Day 2 重載必用）。

---

## 3. Day 2（$\ge 24\text{ h}$ 後自行重戴＋Design C 閉迴路實驗，約 28–29 分鐘）

1. **受試者自行重戴 4 顆感測器**（4 min，記錄與 Day 1 環狀記號偏差）。**操作者 2 秒防呆確認**：確認感測器編號 `1–4` 對應正確 90° 象限槽位（背／橈／腹／尺）且箭頭一律朝向手腕未裝反（保留自然重戴位移，僅防頻道誤交換／裝反）。
2. **Option (b) 位元一致模型重載與指紋驗證**（~1 min，無需重錄 Day-1 手勢！）：
   ```powershell
   python src\pc\day2_reload.py --day-dir <Day1資料夾> --day-name <ID>_d1 --port COM6 --out-json <ID>_d2_reload.json
   ```
   > 通過條件：Pass A 10 s 指紋與 Day-1 **100% 位元一致**；Pass B `RTL_FORGET` 乾淨重載完成且 `lock_w`、`gate_thr_nV` 與 Day 1 相同（此時 `proto_n[REST] == 0`）。
3. **啟動 Windows 橋接與中繼**（`TrignoBridge.exe` 不重送 `preset`/不重註冊，直接串流＋`udp_tcp_relay.py --udp 50556 --task 50559 --rtt <ID>_d2_rtt.csv`）。
4. **Pre-Probe（漂移基準，~2.5 min，不開啟機械臂、全程零 `cal`／零標籤）**：使用唯讀提示腳本執行 6 主動手勢各 1 次（`4.0 s` 提示）＋ `2.0 min` **純桌面靜止**（絕勿在 `TrignoBridge` 鍵入 `cal`）：
   ```bash
   python3 src/pc/run_probe_cues.py --mode pre --out <ID>_d2_pre_task.csv
   ```
5. **Live `CB-LE-Conf` 實機閉迴路取放（~13 min，2 題不計分暖身 `--practice 2` ＋ 12 題計分；每 6 題休息 60 s）**：
   - **WSL 終端機 2（機械臂控制）**：
     ```bash
     python3 src/pc/sim/assist_ros.py board --profile t1_r21 --trial-port 50570 \
       --task-events <ID>_d2_task_events.csv --events <ID>_d2_board_events.csv \
       --log <ID>_d2_assist_board.csv --labels <ID>_d2_assist_labels.csv \
       --manifest <ID>_d2_manifest.json --effort-limit 25 --limit 2400
     ```
   - **WSL 終端機 3（協助者試驗紀錄）**：
     ```bash
     python3 src/pc/sim/kinova_trials.py run --profile t1_r21 \
       --list trials_<ID>_d2.csv --events <ID>_d2_task_events.csv \
       --manifest <ID>_d2_manifest.json --out <ID>_d2_trials_result.csv
     ```
   - **操作與安全提醒**：前 2 題不計分練習（`--practice 2`）即開啟閉迴路 `CB-LE-Conf` 作為無提示冷啟動暖身；每題放下後請受試者按 `S` 退回模式 1（觸發 `retract_confirmed` 與 `retract_done`），`assist_ros.py` 隨即自動啟動**題間安全鎖定**（手臂停機 `v=0`），待鎖定生效後協助者再伸手確認物體穩站並復位、按 Enter 進下一題。若逾時卡在模式 2 且 `S` 手勢失效，協助者請先扶住物體並確認桌面清空後輸入 `f` + Enter，系統會依序**先於原位張開夾爪釋放物體（0.5 s）→ 再沿 `-x` 直線退回安全平面 → 最後回起點**。
6. **強制前臂恢復休息（2.0 min）＋ Post-Probe（T1 主對照測試，實際執行約 `6.0 min`〔`18 × (4.0+2.5) s ≈ 2.0 min` ＋ `3.0 min` 純靜止 ＋ `1.0 min` 姿態〕；全程 `assist_ros.py` 已關閉、Kinova 解除武裝，FA 定義為 MCU S7 解碼輸出 `PK_COMMAND`，全程零 `RTL_LABEL_RANGE` 與零 `cal`）**：
   - 完成第 12 題後，**強制受試者坐姿完全放鬆前臂 2.0 分鐘**（避免伸肌疲勞污染 Post-Probe 頻譜與靜止誤觸率）。
   - 執行唯讀提示腳本：`18` 個主動 `4.0 s` 手勢提示（6 類 × 3 次）→ **`3.0 min` 純桌面靜止區塊**（`rest_on`/`rest_off`，T1 共同主要安全指標；受試者前臂平放桌面完全放鬆，**嚴禁混入手臂抬舉／姿勢干擾**）→ **選配標準化 `1.0 min` 手臂姿態干擾區塊**（`4` 個標準姿態各 `15 s`：手肘彎曲／掌心朝下／掌心朝上／抬高 15 cm，記錄為 `posture_rest_on`/`posture_rest_off`，僅供次要穩健度分析，絕不計入 T1 主靜止；若須略過可加 `--posture-sec 0`，此時總長約 `5.0 min`）：
     ```bash
     python3 src/pc/run_probe_cues.py --mode post --out <ID>_d2_post_task.csv
     ```
   - 實驗後以同一份 `<ID>_d2_emg.csv` 離線重播 Day-1 `Static` 模型完成配對主對照與 2×2 消融分析。
7. **收尾（3 min）**：填寫 NASA-TLX、備份全資料夾檔案（含 `manifest.json`）。

---

## 4. 緊急處置速查
- **手臂異常移動／碰撞風險**：立刻按實體急停 → 當天記錄原因。
- **出現 `deadman`（>0.5 s 無心跳）或 `track_hold`（>4 cm 追蹤誤差）或力矩保護**：手臂會自動停住；受試者先完全放鬆恢復，若重複出現即中止並重跑第 0 節 `loop_jitter.py`。
- **出現空抓（`!! 空抓`）**：夾爪自動張開並丟棄該次 `grip_close` 標籤，按 S（`down`）退出重對準即可。
