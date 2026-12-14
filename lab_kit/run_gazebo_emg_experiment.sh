#!/bin/bash
# 一鍵啟動「真人 4-ch 肌電 + 實體 STM32H753ZI + Gazebo 模擬 Kinova Gen3」完整閉迴路彩排腳本
#
# 用法（於 WSL2 Ubuntu-22.04 執行）：
#   bash lab_kit/run_gazebo_emg_experiment.sh <受試者ID> [day] [gui] [vision_check]
# 範例：
#   bash lab_kit/run_gazebo_emg_experiment.sh S00 d2 true true
#   bash lab_kit/run_gazebo_emg_experiment.sh S00 d2 false false   # 省資源無 GUI 模式
set -e

ID=${1:-S00}
DAY=${2:-d2}
GUI=${3:-true}
VIS_CHECK=${4:-true}
REPO=/home/momo1234/model-leaf
OUT="$REPO/results/sim_dryrun/${ID}_${DAY}_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$OUT"
cd "$REPO"

AR_PID=""
GZ_PID=""

stop() {
  echo ""
  echo ">>> 正在安全關閉程式並保存 manifest.json ..."
  if [ -n "$AR_PID" ] && kill -0 "$AR_PID" 2>/dev/null; then
    kill -INT "$AR_PID" 2>/dev/null || true
    wait "$AR_PID" 2>/dev/null || true
  fi
  pkill -INT -f 'assist_ros.py board' 2>/dev/null || true
  pkill -f 'gz_attach.py' 2>/dev/null || true
  pkill -INT -f 'gen3_gazebo.launch.py' 2>/dev/null || true
  sleep 2
  for p in $(pgrep -f 'gzserver|gzclient|gen3_gazebo|robot_state_publisher|controller_manager/spawner'); do
    kill -9 "$p" 2>/dev/null || true
  done
  if [ -z "$(pgrep -f '/opt/ros|ros2|gzserver|assist_ros')" ]; then
    rm -f /dev/shm/fastrtps_* /dev/shm/sem.fastrtps_* 2>/dev/null || true
  fi
  echo ">>> 所有輸出已保存至：$OUT"
}
trap stop EXIT

source /opt/ros/humble/setup.bash

echo "============================================================"
echo "  R21 Gazebo 真人肌電閉迴路完整實驗腳本"
echo "  ID=$ID  DAY=$DAY  GUI=$GUI  VIS_CHECK=$VIS_CHECK"
echo "  輸出資料夾：$OUT"
echo "============================================================"

# 1) 快速檢查 WSL 時鐘穩定度
echo "[1/6] 檢查 WSL 時鐘穩定度（10 秒）..."
python3 src/pc/s7_test/loop_jitter.py 10 || echo "  [警告] 時鐘有微幅抖動，建議關閉高負載背景程式。"

# 2) Day-2 Pre-Probe（可選，手臂未啟動、全程唯讀零標籤）
if [ "$DAY" = "d2" ]; then
  echo ""
  read -r -p "[2/6] 是否現在執行 Day-2 Pre-Probe 唯讀探針（6 次 4s 手勢 + 2 min 純靜止）？(y/N) " ans_pre
  if [[ "$ans_pre" =~ ^[Yy]$ ]]; then
    echo "  請先確認 Windows 端已完成 day2_reload.py 並啟動 TrignoBridge 串流（不帶 --preset）..."
    read -r -p "  準備好後按 Enter 開始 Pre-Probe "
    python3 src/pc/run_probe_cues.py --mode pre --out "$OUT/${ID}_${DAY}_pre_task.csv"
  fi
fi

# 3) 啟動 Gazebo Classic（自動含 gz_attach.py 模擬夾持與腕部 RGB-D 相機）
echo ""
echo "[3/6] 啟動 Gazebo Gen3 + Robotiq 2F-85（log: $OUT/gazebo.log）..."
setsid bash src/pc/sim/gen3_gazebo.sh gui:="$GUI" vision:="$VIS_CHECK" > "$OUT/gazebo.log" 2>&1 &
GZ_PID=$!
for i in $(seq 1 90); do
  if grep -q 'Configured and activated.*joint_trajectory_controller' "$OUT/gazebo.log" 2>/dev/null; then
    break
  fi
  sleep 1
done
if ! grep -q 'Configured and activated.*joint_trajectory_controller' "$OUT/gazebo.log" 2>/dev/null; then
  echo "[錯誤] Gazebo 控制器未就緒，請檢查 $OUT/gazebo.log："
  tail -n 20 "$OUT/gazebo.log"
  exit 1
fi
sleep 2
echo "  Gazebo 控制器已就緒！"

# 4) 開機前單次深度視覺快照檢查（跑完自動退出，確保 T1 期間零視覺節點）
if [ "$VIS_CHECK" = "true" ]; then
  echo ""
  echo "[4/6] 執行開機前腕部深度視覺單次快照（掃完自動關閉相機節點）..."
  python3 src/pc/sim/vision_depth_cluster_ros.py \
    --expected 3 --snapshot-scene "$OUT/${ID}_${DAY}_gz_scene.json" \
    --snapshot-frames 6 --timeout 15 || echo "  [提示] Gazebo 視覺快照未收滿或逾時，仍可繼續模擬閉迴路。"
  sleep 1
fi

# 5) 產生平衡試驗清單並啟動 assist_ros.py（背景等待 Windows udp_tcp_relay 連線 127.0.0.1:50560）
echo ""
echo "[5/6] 產生試驗清單並啟動 assist_ros.py（--profile t1_r21 --no-grip-check）..."
python3 src/pc/sim/kinova_trials.py make --profile t1_r21 --n 12 --practice 2 \
  --seed "$(date +%Y%m%d)" --out "$OUT/trials.csv"

python3 src/pc/sim/assist_ros.py board --profile t1_r21 --allow-dirty --no-grip-check \
  --trial-port 50570 --limit 2400 \
  --task-events "$OUT/${ID}_${DAY}_task_events.csv" \
  --events "$OUT/${ID}_${DAY}_board_events.csv" \
  --log "$OUT/${ID}_${DAY}_assist_board.csv" \
  --labels "$OUT/${ID}_${DAY}_assist_labels.csv" \
  --manifest "$OUT/${ID}_${DAY}_manifest.json" > "$OUT/assist_stdout.txt" 2>&1 &
AR_PID=$!
sleep 3

echo "============================================================"
echo "  請於 Windows 端確認已啟動："
echo "    1) TrignoBridge.exe（已連上 COM6 + Delsys 4-ch，--fwd-pred 1）"
echo "    2) python src\\pc\\udp_tcp_relay.py --udp 50556 --task 50559 --rtt ${ID}_${DAY}_rtt.csv"
echo "============================================================"
read -r -p "Windows 橋接已啟動並連線後，按 Enter 開始 2 練習 + 12 計分題 "

# 6) 前景執行試驗引導（自動每 6 題提醒休息 60 秒）
echo "[6/6] 開始模擬閉迴路取放試驗..."
python3 src/pc/sim/kinova_trials.py run --profile t1_r21 \
  --list "$OUT/trials.csv" \
  --events "$OUT/${ID}_${DAY}_task_events.csv" \
  --manifest "$OUT/${ID}_${DAY}_manifest.json" \
  --out "$OUT/${ID}_${DAY}_trials_result.csv"

# 停掉手臂控制後再進 Post-Probe（確保零 RTL_LABEL_RANGE）
if [ -n "$AR_PID" ] && kill -0 "$AR_PID" 2>/dev/null; then
  kill -INT "$AR_PID" 2>/dev/null || true
  wait "$AR_PID" 2>/dev/null || true
  AR_PID=""
fi

if [ "$DAY" = "d2" ]; then
  echo ""
  echo "============================================================"
  echo "  12 題已完成！依 PREREG 規範請先強制休息 2 分鐘（前臂完全放鬆）"
  echo "============================================================"
  read -r -p "休息滿 2 分鐘後，輸入 y 開始 Post-Probe（18 次 4s 手勢 + 3 min 純靜止）(y/N) " ans_post
  if [[ "$ans_post" =~ ^[Yy]$ ]]; then
    python3 src/pc/run_probe_cues.py --mode post --out "$OUT/${ID}_${DAY}_post_task.csv"
  fi
fi

echo ""
echo "=== 模擬完整實驗完成！請檢查輸出資料夾：$OUT ==="
ls -lh "$OUT"
