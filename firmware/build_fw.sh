#!/bin/bash
# Build the STM32H753 firmware (NUCLEO-H753ZI) from the repo's src/c (report 35.102).
#
#   bash firmware/build_fw.sh <src/c directory> <output directory> [preset]
#
# Runs in Git Bash on Windows with STM32CubeCLT / the VS Code STM32 extension's bundles (gnu-tools-for-stm32 14.3.1,
# cmake, ninja). Set STM32_BUNDLES if they are not in the default place.
# The board project (CubeMX: clocks, UART, HAL; CMake) is firmware/stm32h753/; this script copies it to a temporary
# folder, puts the EMG sources into its emg/ folder (CMakeLists.txt compiles emg/*.c), builds, and writes
# blink.elf / blink.map / blink.bin (the flash image, objcopy -O binary) and its md5 to the output directory.
#
# presets
#   s7     (default) the real-time LDA loop with 9 classes as on the board for the S7 self-test:
#          -DEMG_APP_RT=ON, -DLD_CLASSES=9 -DDC_CLASSES=9 -DRTL_LABEL_MAX=810, Release (-Os -g)
#   s7_4ch     native 4-channel (40-dim) build (-DFE_CH=4 -DLD_DIM=40; PK_CH=8 wire-compatible)
#   s7_4ch_r20 next-gen 4-channel build with R16 (FE_LOG_AMP=1) + R20 (FE_RIEMANN=1, 50-D) + RTL_HIST=600
#
# The frozen board firmware rtl_task_s7f is the git tag rtl_task_s7f (commit 37ac42a); its image md5 is
# 4d60a4f38b54c83d341f5f33c355bd9e (26056 bytes). To rebuild it exactly:
#   git worktree add ../s7f rtl_task_s7f            (or: git archive rtl_task_s7f src/c | tar -x -C <dir>)
#   bash firmware/build_fw.sh ../s7f/src/c out_s7f
set -e
SRC=$1
OUT=$2
PRESET=${3:-s7}
[ -d "$SRC" ] && [ -n "$OUT" ] || { echo "usage: bash firmware/build_fw.sh <src/c directory> <output directory> [s7|s7_4ch|s7_4ch_r20]"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
B=${STM32_BUNDLES:-/c/Users/$USERNAME/AppData/Local/stm32cube/bundles}
GCC=$(ls -d "$B"/gnu-tools-for-stm32/*/bin 2>/dev/null | sort | tail -1)
CMK=$(ls -d "$B"/cmake/*/bin 2>/dev/null | sort | tail -1)
NIN=$(ls -d "$B"/ninja/*/bin 2>/dev/null | sort | tail -1)
[ -n "$GCC" ] && [ -n "$CMK" ] && [ -n "$NIN" ] || { echo "STM32 bundles not found under $B (set STM32_BUNDLES)"; exit 1; }
export PATH="$GCC:$CMK:$NIN:$PATH"
echo "toolchain: $(arm-none-eabi-gcc --version | head -1)"

# the EMG sources of the real-time LDA loop (the files of the board's emg_rtl_task folder)
FILES="app_rt.h app_rt_lda.c bench.h board.h board_hal.c cb_le.c cb_le.h decision.c decision.h features.c features.h ldacal.c ldacal.h
protocol.c protocol.h riemann4.c riemann4.h rt_lda.c rt_lda.h"
USE_RTOS=0
USE_ENERGY=0
case $PRESET in
  s7) FLAGS="-DRTL_LABEL_MAX=810 -DLD_CLASSES=9 -DDC_CLASSES=9" ;;
  s7_4ch) FLAGS="-DFE_CH=4 -DLD_DIM=40 -DRTL_LABEL_MAX=810 -DLD_CLASSES=9 -DDC_CLASSES=9" ;;
  s7_4ch_r20) FLAGS="-DFE_CH=4 -DFE_LOG_AMP=1 -DFE_RIEMANN=1 -DLD_DIM=50 -DRTL_HIST=600 -DRTL_LABEL_MAX=810 -DLD_CLASSES=9 -DDC_CLASSES=9" ;;
  s7_4ch_r21_k7) FLAGS="-DFE_CH=4 -DFE_LOG_AMP=1 -DFE_RIEMANN=1 -DFE_MB3=1 -DRTL_CB_LE=1 -DLD_DIM=70 -DRTL_HIST=256 -DRTL_LABEL_MAX=480 -DLD_CLASSES=7 -DDC_CLASSES=7 -DCBLE_MAX_CLASSES=7" ;;
  s7_4ch_r21_k9) FLAGS="-DFE_CH=4 -DFE_LOG_AMP=1 -DFE_RIEMANN=1 -DFE_MB3=1 -DRTL_CB_LE=1 -DLD_DIM=70 -DRTL_HIST=256 -DRTL_LABEL_MAX=480 -DLD_CLASSES=9 -DDC_CLASSES=9 -DCBLE_MAX_CLASSES=9" ;;
  s7_4ch_r21_k9_rtos)
    USE_RTOS=1
    FLAGS="-DFE_CH=4 -DFE_LOG_AMP=1 -DFE_RIEMANN=1 -DFE_MB3=1 -DRTL_CB_LE=1 -DLD_DIM=70 -DRTL_HIST=256 -DRTL_LABEL_MAX=480 -DLD_CLASSES=9 -DDC_CLASSES=9 -DCBLE_MAX_CLASSES=9" ;;
  s7_4ch_r21_k9_rtos_stress)
    USE_RTOS=1
    FLAGS="-DFE_CH=4 -DFE_LOG_AMP=1 -DFE_RIEMANN=1 -DFE_MB3=1 -DRTL_CB_LE=1 -DLD_DIM=70 -DRTL_HIST=256 -DRTL_LABEL_MAX=480 -DLD_CLASSES=9 -DDC_CLASSES=9 -DCBLE_MAX_CLASSES=9 -DRTOS_STRESS=1" ;;
  s7_4ch_r21_k9_energy)
    USE_ENERGY=1
    FILES="app_rt.h bench.h board.h board_hal.c cb_le.c cb_le.h energy_bench.c features.c features.h ldacal.c ldacal.h riemann4.c riemann4.h"
    FLAGS="-DFE_CH=4 -DFE_LOG_AMP=1 -DFE_RIEMANN=1 -DFE_MB3=1 -DRTL_CB_LE=1 -DLD_DIM=70 -DLD_CLASSES=9 -DDC_CLASSES=9 -DCBLE_MAX_CLASSES=9" ;;
  *) echo "unknown preset $PRESET"; exit 1 ;;
esac

W=$(mktemp -d)
cp -r "$HERE/stm32h753/." "$W/"
mkdir -p "$W/emg"
for f in $FILES; do cp "$SRC/$f" "$W/emg/"; done
if [ "$USE_RTOS" = 1 ]; then
  rm -f "$W/emg/app_rt_lda.c"
  cp "$SRC/app_rt_rtos.c" "$SRC/FreeRTOSConfig.h" "$W/emg/"
  FREERTOS_SRC=${FREERTOS_SRC:-/c/Users/$USERNAME/STM32Cube/Repository/STM32Cube_FW_H7_V1.13.0/Middlewares/Third_Party/FreeRTOS/Source}
  [ -f "$FREERTOS_SRC/tasks.c" ] || { echo "FreeRTOS kernel not found at $FREERTOS_SRC (set FREERTOS_SRC)"; rm -rf "$W"; exit 1; }
  cp "$FREERTOS_SRC/tasks.c" "$FREERTOS_SRC/list.c" "$FREERTOS_SRC/queue.c" "$FREERTOS_SRC/stream_buffer.c" "$FREERTOS_SRC"/include/*.h "$W/emg/"
  cp "$FREERTOS_SRC/portable/GCC/ARM_CM4F/port.c" "$FREERTOS_SRC/portable/GCC/ARM_CM4F/portmacro.h" "$W/emg/"
fi
cd "$W"
APP_RT_OPT=ON
if [ "$USE_ENERGY" = 1 ]; then
  APP_RT_OPT=OFF
fi
cmake -S . -B build -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/gcc-arm-none-eabi.cmake -DCMAKE_BUILD_TYPE=Release \
  -DEMG_APP_RT=$APP_RT_OPT "-DCMAKE_C_FLAGS=$FLAGS" > cmake_configure.log 2>&1 || { cat cmake_configure.log; exit 1; }
cmake --build build 2>&1 | grep -iE "warning|error|RAM:|FLASH:|DTCM" | head -30 || true
[ -f build/blink.elf ] || { echo "build failed"; exit 1; }
cd - > /dev/null
mkdir -p "$OUT"
cp "$W/build/blink.elf" "$W/build/blink.map" "$OUT/"
arm-none-eabi-objcopy -O binary "$OUT/blink.elf" "$OUT/blink.bin"
arm-none-eabi-size "$OUT/blink.elf"
echo "image: $(stat -c %s "$OUT/blink.bin") bytes, md5 $(md5sum < "$OUT/blink.bin" | cut -d' ' -f1)"
rm -rf "$W"
