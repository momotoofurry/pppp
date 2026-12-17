# 實機關節力矩量測（`--effort-limit` 檢查，2026-12 週一場地日）

**為什麼要量**：`SOP_Kinova_R21.md` 閉迴路步驟用 `--effort-limit 25`。`assist_ros.py` 是拿 `/joint_states` 回報力矩的**絕對值**和 25 Nm 比較，但 Kortex 回報的力矩含重力。MuJoCo 模型（與 `src/assist/kin.py` 同一份 URDF）預估肩關節（joint 2）的力矩如下：

| 位置 | 空手 | 夾 0.5 kg |
|---|---|---|
| 起點 | 15.1 Nm | 17.9 Nm |
| 中間物體前 | 約 20–23 Nm | 約 23–25 Nm |
| 左右放置區低處 | 24.7–27.0 Nm | 28.2–30.9 Nm |

超過上限時，手臂會卡在原地，因為之後每個手勢都會再觸發一次保護，只能用 `f` 強制 reset。模擬硬體回報的力矩是 0，所以彩排抓不到，只能在實機上量。

**`tools/effort_probe.py` 只讀不寫**：它只訂閱 `/joint_states`，不建立任何 publisher、service client 或 action client，不會送任何東西給手臂或夾爪（`--self-test` 會檢查這一點）。手臂由你自己操作。

## 事前準備

- 用廚房秤量 6 個小物，記下**最重的那個**（單位 kg）。
- 桌面照 `tabletop_scene.json` 擺好。**手放在急停上**，工作範圍內除了操作者沒有別人。

## 步驟（WSL，三個終端機）

1. **終端機 1：啟動驅動**
   ```bash
   ros2 launch kortex_bringup gen3.launch.py robot_ip:=<IP> gripper:=robotiq_2f_85 dof:=7 launch_rviz:=false
   ```
2. **終端機 2：慢速回起點**（桌上先不要放物體）
   ```bash
   python3 src/pc/sim/assist_ros.py start --start-rate 10
   ```
3. **終端機 3：開啟記錄**
   ```bash
   python3 tools/effort_probe.py --id lab --out-dir data/lab_effort_<YYYYMMDD>
   ```
   開頭會顯示 `/joint_states` 的頻率。如果出現 `WARNING: no effort field`，代表驅動沒有回報力矩，就停在這裡回報。
   手臂靜止時輸入 `start` + Enter。按完 Enter 後，手臂要**保持不動 1 秒**。
4. **終端機 2：用鍵盤移動手臂**（把物體擺回桌上）
   ```bash
   python3 src/pc/sim/assist_ros.py keys --scene lab_kit/tabletop_scene.json --effort-limit 40
   ```
   > `--effort-limit 40` 只是撞到東西時的保險。它高於模型預估的最大值（約 31 Nm），所以不會被重力誤觸發。

   每到一個位置就停住，在終端機 3 輸入標籤：
   | 標籤 | 位置 |
   |---|---|
   | `mid` | 模式 1 平面上，中間物體正前方，放低到物體高度 |
   | `zone_L` | 左放置區：進模式 2，伸進去放低，**不夾東西** |
   | `zone_R` | 右放置區：同上 |
   | `zone_L_obj <kg>` | 夾起最重的物體（在物體前按空白鍵 1 秒），搬到左放置區放低時，**還沒放開前**標記，例如 `zone_L_obj 0.45` |
   | `zone_R_obj <kg>` | 同上，換右邊 |
5. 輸入 `q` + Enter 結束。會寫出 `lab_effort_marks.csv`（每個標籤一列）和 `lab_effort_samples.csv`（約 10 Hz）。`data/` 已經被 git 忽略，不會弄髒 repo。

## 結果怎麼看

結束時會印出摘要，內容包括：
- 每個位置的最大力矩，以及有沒有超過 25 Nm；
- Kortex 回報的力矩和模型的正負號是同號還是反號；
- 扣掉重力後還剩多少。

**之後怎麼改，由你決定**（決定後要在 SOP 和修正案留下有日期的紀錄）：
- **改成扣掉重力再比較**（建議）：只比較「實測減掉模型預測的重力」，只有真正撞到東西才會觸發。
- **或者把上限調高**：要高於放置區夾著最重物體時的實測值，但留給真實碰撞的空間會變小。
