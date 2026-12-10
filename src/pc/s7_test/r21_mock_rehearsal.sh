#!/bin/bash
# Stage S4 headless ROS 2 rehearsal: kortex_bringup fake hardware + assist_ros.py board --profile t1_r21
# + kinova_trials.py --profile t1_r21 --auto + r21_mock_driver.py (7-class ConfStateMachine + manifest audit).
set -e
HERE=$(dirname "$(readlink -f "$0")")
cd /home/momo1234/model-leaf || exit 1
OUT=${1:-/tmp/r21_s4_mock}
N_TRIALS=${2:-12}
mkdir -p "$OUT"
LOG=$OUT/kortex.log
stop() {
  pkill -INT -f 'assist_ros.py board' 2>/dev/null || true
  pkill -f 'r21_mock_driver.py' 2>/dev/null || true
  pkill -INT -f 'gen3.launch.py' 2>/dev/null || true
  sleep 2
  for p in $(pgrep -f 'gen3.launch.py|ros2_control_node|robot_state_publisher|controller_manager/spawner|rviz2'); do
    kill -9 "$p" 2>/dev/null || true
  done
  sleep 1
  if [ -z "$(pgrep -f '/opt/ros|ros2|rviz|assist_ros|gzserver')" ]; then
    rm -f /dev/shm/fastrtps_* /dev/shm/sem.fastrtps_* 2>/dev/null || true
  fi
}
trap stop EXIT
source /opt/ros/humble/setup.bash
stop

setsid bash src/pc/sim/gen3_sim.sh launch_rviz:=false > "$LOG" 2>&1 &
for i in $(seq 1 90); do
  grep -q 'Configured and activated.*joint_trajectory_controller' "$LOG" 2>/dev/null && break
  sleep 1
done
grep -q 'Configured and activated.*joint_trajectory_controller' "$LOG" || { echo 'KORTEX NOT READY'; tail -20 "$LOG"; exit 1; }
sleep 2

python3 src/pc/sim/kinova_trials.py make --profile t1_r21 --n "$N_TRIALS" --practice 0 --seed 202 --out "$OUT/trials.csv"
python3 src/pc/sim/assist_ros.py board --profile t1_r21 --allow-dirty --no-grip-check --limit 700 \
  --trial-port 50570 --task-events "$OUT/task_events.csv" --events "$OUT/board_events.csv" \
  --log "$OUT/assist_board.csv" --labels "$OUT/assist_labels.csv" \
  --manifest "$OUT/manifest.json" > "$OUT/assist_stdout.txt" 2>&1 &
AR=$!
sleep 2
python3 "$HERE/r21_mock_driver.py" "$OUT/assist_board.csv" "$OUT/task_events.csv" "$OUT/trials.csv" crowded12 \
  "$OUT/driver.txt" 660 > "$OUT/driver_stdout.txt" 2>&1 &
DR=$!
sleep 12
python3 src/pc/sim/kinova_trials.py run --profile t1_r21 --auto --only "$N_TRIALS" \
  --list "$OUT/trials.csv" --events "$OUT/task_events.csv" --manifest "$OUT/manifest.json" \
  --out "$OUT/trials_result.csv" --limit 90 > "$OUT/logger_stdout.txt" 2>&1
sleep 3
kill -INT "$AR" 2>/dev/null || true
wait "$AR" 2>/dev/null || true
kill "$DR" 2>/dev/null || true
echo '=== LOGGER ==='
cat "$OUT/logger_stdout.txt"
echo '=== DRIVER ==='
tail -n 10 "$OUT/driver.txt"
echo '=== MANIFEST ==='
cat "$OUT/manifest.json"
echo 'R21_S4_MOCK_DONE'
