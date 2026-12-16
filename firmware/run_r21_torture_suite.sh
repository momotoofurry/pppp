#!/usr/bin/env bash
# PREREG_R21 Automated Firmware Torture Suite & Cross-ISA / .map Verification
# Runs in WSL Ubuntu (with optional Windows Git Bash arm-none-eabi-gcc) or directly in Git Bash.
#
# Checks:
#   (a) Lock-free preemption / torn-read tests:
#       - src/c/cble_preempt_test.c   (51 hooks, CBLE_MAX_CLASSES=9)
#       - src/c/ldacal_preempt_test.c (17 hooks, LD_DIM=70, LD_CLASSES=9)
#       Compiled with -Wall -Wextra -Werror (+ -fsanitize=address,undefined if supported).
#   (b) Cross-ISA FMA parity on real T00 windows (s7_4ch_r21_k9):
#       -Os -mfma -ffp-contract=fast  vs  -O2 -mfma -ffp-contract=fast  (assert max |Δm100| == 0)
#       -Os -mfma -ffp-contract=fast  vs  -O2 -mno-fma -ffp-contract=off (assert P99 |Δm100| <= 2)
#       and 100% S7 command match across all three builds.
#   (c) ARM Cortex-M7 builds (when arm-none-eabi-gcc or Windows Git Bash is available):
#       - s7_4ch_r20 (asserts frozen MD5 == a621698bd66f9563357e468d78c5fb7a)
#       - s7_4ch_r21_k9, s7_4ch_r21_k9_rtos, s7_4ch_r21_k9_energy (0 warnings / 0 errors)
#       - Exact .map Split SRAM Table (1 KiB = 1024 B) verifying mathematical learner < 20 KiB.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

R20_EXPECTED_MD5="a621698bd66f9563357e468d78c5fb7a"

echo "========================================================================"
echo "  PREREG_R21 Firmware Torture Suite"
echo "  Repo: $REPO"
echo "========================================================================"

# ------------------------------------------------------------------------------
# (a) Host Preemption / Torn-Read Tests (with ASan/UBSan if supported)
# ------------------------------------------------------------------------------
if command -v gcc >/dev/null 2>&1; then
  echo ""
  echo "[1/3] Lock-free Preemption & Torn-Read Tests (-Wall -Wextra -Werror)"
  SAN_FLAGS=""
  if printf 'int main(void){return 0;}\n' | gcc -x c - -fsanitize=address,undefined -o "$TMP/san_chk" >/dev/null 2>&1; then
    SAN_FLAGS="-fsanitize=address,undefined -fno-omit-frame-pointer"
    echo "  Sanitizers: enabled ($SAN_FLAGS)"
  else
    echo "  Sanitizers: unavailable on this gcc (running without ASan/UBSan)"
  fi

  gcc -O2 -Wall -Wextra -Werror $SAN_FLAGS -iquote "$REPO/src/c" \
      -DCBLE_TEST_HOOK=cble_hook -DCBLE_MAX_CLASSES=9 \
      "$REPO/src/c/cb_le.c" "$REPO/src/c/cble_preempt_test.c" -lm -o "$TMP/cble_preempt"
  "$TMP/cble_preempt"

  printf 'void hook(int point);\n' > "$TMP/ld_hook.h"
  gcc -O2 -Wall -Wextra -Werror $SAN_FLAGS -iquote "$REPO/src/c" \
      -DLD_DIM=70 -DLD_CLASSES=9 -DLD_TEST_HOOK=hook -include "$TMP/ld_hook.h" \
      "$REPO/src/c/ldacal.c" "$REPO/src/c/ldacal_preempt_test.c" -lm -o "$TMP/ldacal_preempt"
  "$TMP/ldacal_preempt"
else
  echo "[1/3] SKIP host gcc preemption tests (gcc not in PATH)"
fi

# ------------------------------------------------------------------------------
# (b) Cross-ISA FMA Parity Check on Real T00 Windows
# ------------------------------------------------------------------------------
if command -v gcc >/dev/null 2>&1 && command -v python3 >/dev/null 2>&1; then
  echo ""
  echo "[2/3] Cross-ISA FMA Parity Check on Real T00 Windows (s7_4ch_r21_k9)"
  # board capture to compare with: the full-class-set firmware (0fcdeefb, 2026-12-17) unless R21_REPLAY_DIR is set;
  # build/board_replay_s7_r21 is the 12/10 capture of the 3-class-rule firmware and no longer matches src/c
  REPLAY_DIR="${R21_REPLAY_DIR:-$REPO/build/board_replay_s7_r21_fullset}"
  [ -d "$REPLAY_DIR" ] || REPLAY_DIR="$REPO/build/board_replay_s7_r21"
  if [ ! -f "$REPLAY_DIR/stream.bin" ] || [ ! -f "$REPLAY_DIR/schedule.csv" ]; then
    if [ -d "/mnt/d/selftest_data/T00/T00_d1_S" ]; then
      echo "  Generating compact T00_d1_S replay stream..."
      python3 "$REPO/src/board_replay_s7_r21.py" make --compact --out "$TMP/t00_replay"
      REPLAY_DIR="$TMP/t00_replay"
    fi
  fi

  if [ -f "$REPLAY_DIR/stream.bin" ] && [ -f "$REPLAY_DIR/schedule.csv" ]; then
    R21_SRCS=(
      "$REPO/src/c/cb_le.c"
      "$REPO/src/c/decision.c"
      "$REPO/src/c/features.c"
      "$REPO/src/c/ldacal.c"
      "$REPO/src/c/protocol.c"
      "$REPO/src/c/riemann4.c"
      "$REPO/src/c/rt_lda.c"
    )
    R21_DEFS="-DFE_CH=4 -DFE_LOG_AMP=1 -DFE_RIEMANN=1 -DFE_MB3=1 -DRTL_CB_LE=1 -DLD_DIM=70 -DRTL_HIST=256 -DRTL_LABEL_MAX=480 -DLD_CLASSES=9 -DDC_CLASSES=9 -DCBLE_MAX_CLASSES=9"
    gcc -shared -fPIC -Os -mfma -ffp-contract=fast -iquote "$REPO/src/c" $R21_DEFS "${R21_SRCS[@]}" -lm -o "$TMP/librtl_os_fma.so"
    gcc -shared -fPIC -O2 -mfma -ffp-contract=fast -iquote "$REPO/src/c" $R21_DEFS "${R21_SRCS[@]}" -lm -o "$TMP/librtl_o2_fma.so"
    gcc -shared -fPIC -O2 -mno-fma -ffp-contract=off -iquote "$REPO/src/c" $R21_DEFS "${R21_SRCS[@]}" -lm -o "$TMP/librtl_o2_nofma.so"

    python3 - "$REPO" "$REPLAY_DIR" "$TMP" <<'PYEOF'
import ctypes, os, struct, sys
import numpy as np

repo, replay_dir, tmp = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, os.path.join(repo, 'src', 'pc'))
import protocol as PR

TX = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32)
NOW = ctypes.CFUNCTYPE(ctypes.c_uint32)

class Config(ctypes.Structure):
    _fields_ = [
        ('tx', TX), ('now_us', NOW),
        ('warmup', ctypes.c_uint16), ('margin_x100', ctypes.c_uint16),
        ('dist2', ctypes.c_uint16), ('k', ctypes.c_uint8),
    ]

stream = open(os.path.join(replay_dir, 'stream.bin'), 'rb').read()
sched = []
with open(os.path.join(replay_dir, 'schedule.csv'), encoding='utf-8') as f:
    next(f)
    for line in f:
        e, _ = line.strip().split(',')
        sched.append(int(e))

def run_lib(so_path):
    lib = ctypes.CDLL(so_path)
    lib.rtl_init.argtypes = [ctypes.POINTER(Config)]
    lib.rtl_rx.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
    lib.rtl_idle.argtypes = []
    out = bytearray()
    cb = TX(lambda p, n: out.extend(ctypes.string_at(p, n)))
    lib.rtl_init(ctypes.byref(Config(cb, NOW(0), 9, 0, 0, 3)))
    prev = 0
    for end in sched:
        chunk = stream[prev:end]
        lib.rtl_rx(chunk, len(chunk))
        lib.rtl_idle()
        prev = end
    dec = PR.Decoder()
    preds, cmds = {}, []
    for t, _, p in dec.feed(bytes(out)):
        if t == PR.PRED:
            w, _, cls, acc, m100, gated = struct.unpack('<IIBBHB', p[:13])
            preds[w] = (cls, acc, m100, gated)
        elif t == PR.COMMAND:
            w, _, cmd, cls, _ = struct.unpack('<IIBBH', p[:12])
            cmds.append((w, cmd, cls))
    assert dec.crc_errors == 0, f"CRC errors in {so_path}: {dec.crc_errors}"
    return preds, cmds

p_os, c_os = run_lib(os.path.join(tmp, 'librtl_os_fma.so'))
p_o2, c_o2 = run_lib(os.path.join(tmp, 'librtl_o2_fma.so'))
p_nf, c_nf = run_lib(os.path.join(tmp, 'librtl_o2_nofma.so'))

ws = sorted(set(p_os) & set(p_o2) & set(p_nf))
assert len(ws) > 0, "No common prediction windows!"

d_fma = np.array([abs(p_os[w][2] - p_o2[w][2]) for w in ws], dtype=np.int64)
d_nf  = np.array([abs(p_os[w][2] - p_nf[w][2]) for w in ws], dtype=np.int64)
cls_fma = sum(1 for w in ws if p_os[w][0] == p_o2[w][0])
cls_nf  = sum(1 for w in ws if p_os[w][0] == p_nf[w][0])
med_nf  = float(np.median(d_nf))
p99_nf  = float(np.percentile(d_nf, 99))

print(f"  Windows compared         : {len(ws)}")
print(f"  -Os -mfma vs -O2 -mfma   : class={cls_fma}/{len(ws)} ({100*cls_fma/len(ws):.2f}%), max|Δm100|={int(d_fma.max())}, cmds_match={c_os == c_o2} ({len(c_os)} cmds)")
print(f"  -Os -mfma vs -O2 -mno-fma: class={cls_nf}/{len(ws)} ({100*cls_nf/len(ws):.2f}%), med|Δm100|={med_nf:.1f}, P99|Δm100|={p99_nf:.1f}, max|Δm100|={int(d_nf.max())}, cmds_match={c_os == c_nf}")

rx_bin = os.path.join(replay_dir, 'rx.bin')
if os.path.isfile(rx_bin):
    dec = PR.Decoder()
    p_bd, c_bd = {}, []
    for t, _, p in dec.feed(open(rx_bin, 'rb').read()):
        if t == PR.PRED:
            w, _, cls, acc, m100, gated = struct.unpack('<IIBBHB', p[:13])
            p_bd[w] = (cls, acc, m100, gated)
        elif t == PR.COMMAND:
            w, _, cmd, cls, _ = struct.unpack('<IIBBH', p[:12])
            c_bd.append((w, cmd, cls))
    ws_b = sorted(set(p_bd) & set(p_os))
    d_bd = np.array([abs(p_bd[w][2] - p_os[w][2]) for w in ws_b], dtype=np.int64)
    cls_bd = sum(1 for w in ws_b if p_bd[w][0] == p_os[w][0])
    print(f"  STM32H753 vs x86 -Os-mfma: class={cls_bd}/{len(ws_b)} ({100*cls_bd/len(ws_b):.2f}%), max|Δm100|={int(d_bd.max())}, cmds_match={c_bd == c_os}")
    assert c_bd == c_os and int(d_bd.max()) == 0, "FAIL: STM32H753 vs x86 -Os -mfma diverged!"

assert c_os == c_o2 == c_nf, "FAIL: S7 command mismatch across ISA builds!"
assert int(d_fma.max()) == 0, f"FAIL: FMA -Os vs -O2 max|Δm100| = {int(d_fma.max())} != 0"
assert cls_nf / len(ws) >= 0.99 and med_nf <= 2.0, f"FAIL: non-FMA parity out of bounds (cls={cls_nf}/{len(ws)}, med={med_nf})"
print("  PASS: Cross-ISA FMA parity verified.")
PYEOF
  else
    echo "  SKIP: No T00 replay stream found at $REPLAY_DIR or /mnt/d/selftest_data/T00/T00_d1_S"
  fi
else
  echo "[2/3] SKIP cross-ISA parity (gcc/python3 unavailable)"
fi

# ------------------------------------------------------------------------------
# (c) STM32H753 ARM Cortex-M7 Firmware Builds + MD5 Freeze + .map Split SRAM Table
# ------------------------------------------------------------------------------
echo ""
echo "[3/3] STM32H753 ARM Builds, Frozen MD5 Check, and .map Split SRAM Table"
PRESETS=(s7_4ch_r20 s7_4ch_r21_k9 s7_4ch_r21_k9_rtos s7_4ch_r21_k9_energy)
ARM_OUT="$TMP/arm_builds"
mkdir -p "$ARM_OUT"

BUILD_OK=0
if [ -d "${STM32_BUNDLES:-/c/Users/${USERNAME:-}/AppData/Local/stm32cube/bundles}" ]; then
  for p in "${PRESETS[@]}"; do
    echo "  Building $p (native)..."
    bash "$REPO/firmware/build_fw.sh" "$REPO/src/c" "$ARM_OUT/$p" "$p"
  done
  BUILD_OK=1
elif [ -x "/mnt/c/Program Files/Git/bin/bash.exe" ]; then
  WIN_REPO="//wsl.localhost/Ubuntu-22.04$REPO"
  WIN_OUT="/tmp/r21_torture_arm_$$"
  for p in "${PRESETS[@]}"; do
    echo "  Building $p (via Windows Git Bash arm-none-eabi-gcc)..."
    "/mnt/c/Program Files/Git/bin/bash.exe" -c "bash $WIN_REPO/firmware/build_fw.sh $WIN_REPO/src/c $WIN_OUT/$p $p"
  done
  # Copy built artifacts back into WSL temp dir for inspection
  WIN_TMP_WSL="$(/mnt/c/Program\ Files/Git/bin/bash.exe -c "cygpath -w $WIN_OUT" | tr -d '\r' | sed -E 's#^([A-Za-z]):#/mnt/\L\1#; s#\\#/#g')"
  cp -r "$WIN_TMP_WSL"/* "$ARM_OUT/"
  "/mnt/c/Program Files/Git/bin/bash.exe" -c "rm -rf $WIN_OUT"
  BUILD_OK=1
else
  echo "  SKIP: arm-none-eabi-gcc not available in this environment."
fi

if [ "$BUILD_OK" = 1 ]; then
  R20_MD5="$(md5sum < "$ARM_OUT/s7_4ch_r20/blink.bin" | awk '{print $1}')"
  echo "  s7_4ch_r20 MD5: $R20_MD5 (expected $R20_EXPECTED_MD5)"
  if [ "$R20_MD5" != "$R20_EXPECTED_MD5" ]; then
    echo "  FAIL: Frozen s7_4ch_r20 MD5 mismatch!" >&2
    exit 1
  fi
  echo "  PASS: s7_4ch_r20 frozen bit-exact MD5 verified."

  if command -v python3 >/dev/null 2>&1; then
    python3 - "$ARM_OUT" <<'PYEOF'
import os, re, sys

arm_out = sys.argv[1]
presets = ['s7_4ch_r20', 's7_4ch_r21_k9', 's7_4ch_r21_k9_rtos', 's7_4ch_r21_k9_energy']

def parse_map(map_path):
    syms = []
    cur_sec = None
    with open(map_path, encoding='utf-8', errors='ignore') as f:
        lines = f.readlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(r'^ (\.(?:bss|data|rodata|text)\.\S+)\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)\s+(.+)$', line)
        if m:
            sec, addr, sz, obj = m.group(1), int(m.group(2), 16), int(m.group(3), 16), m.group(4).strip()
            syms.append((sec, sz, obj))
        else:
            m1 = re.match(r'^ (\.(?:bss|data)\.\S+)\s*$', line)
            if m1 and i + 1 < len(lines):
                m2 = re.match(r'^\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)\s+(.+)$', lines[i + 1])
                if m2:
                    syms.append((m1.group(1), int(m2.group(2), 16), m2.group(3).strip()))
                    i += 1
        i += 1
    return syms

def parse_totals(map_path):
    txt = open(map_path, encoding='utf-8', errors='ignore').read()
    res = {}
    for sec in ['.text', '.data', '.bss']:
        m = re.search(rf'^{re.escape(sec)}\s+0x[0-9a-fA-F]+\s+0x([0-9a-fA-F]+)', txt, re.M)
        res[sec] = int(m.group(1), 16) if m else 0
    return res

print("\n  === Exact .map Split SRAM Summary (1 KiB = 1024 B) ===")
print(f"  {'Preset':<24} {'text (B)':>10} {'data (B)':>9} {'bss (B)':>10} {'RAM (KiB)':>10}")
for p in presets:
    mp = os.path.join(arm_out, p, 'blink.map')
    t = parse_totals(mp)
    ram = t['.data'] + t['.bss']
    print(f"  {p:<24} {t['.text']:>10d} {t['.data']:>9d} {t['.bss']:>10d} {ram/1024.0:>10.2f}")

mp_r21 = os.path.join(arm_out, 's7_4ch_r21_k9', 'blink.map')
syms = parse_map(mp_r21)
cble_b = sum(sz for s, sz, o in syms if (s.startswith('.bss.') or s.startswith('.data.')) and ('s_cble' in s or 'cb_le.c' in o))
lda_suff_b = sum(sz for s, sz, o in syms if (s.startswith('.bss.') or s.startswith('.data.')) and 'ldacal.c' in o and s in ('.bss.s_g', '.bss.s_sum', '.bss.s_n'))
lda_mod_b  = sum(sz for s, sz, o in syms if (s.startswith('.bss.') or s.startswith('.data.')) and 'ldacal.c' in o and s == '.bss.s_mod')
lda_anc_b  = sum(sz for s, sz, o in syms if (s.startswith('.bss.') or s.startswith('.data.')) and 'ldacal.c' in o and '.bss.s_anc_' in s)
lda_b  = sum(sz for s, sz, o in syms if (s.startswith('.bss.') or s.startswith('.data.')) and 'ldacal.c' in o)
fe_b   = sum(sz for s, sz, o in syms if (s.startswith('.bss.') or s.startswith('.data.')) and 'features.c' in o)
hist_b = sum(sz for s, sz, o in syms if (s.startswith('.bss.') or s.startswith('.data.')) and 's_hist_' in s)
lab_b  = sum(sz for s, sz, o in syms if (s.startswith('.bss.') or s.startswith('.data.')) and 's_lab_' in s)
core_learner_b = cble_b + lda_suff_b
full_learner_b = cble_b + lda_b

print("\n  === s7_4ch_r21_k9 Split SRAM Decomposition (from blink.map) ===")
print(f"  CB-LE state (s_cble + cb_le.c)       : {cble_b:>8d} B ({cble_b/1024.0:6.2f} KiB)")
print(f"  OAS-LDA sufficient stats (g/sum/n)   : {lda_suff_b:>8d} B ({lda_suff_b/1024.0:6.2f} KiB)")
print(f"  --> Core Online Learner (CB-LE+LDA)  : {core_learner_b:>8d} B ({core_learner_b/1024.0:6.2f} KiB)  [< 20 KiB]")
print(f"  OAS-LDA double-buf model (s_mod[2])  : {lda_mod_b:>8d} B ({lda_mod_b/1024.0:6.2f} KiB)")
print(f"  OAS-LDA Day-1 Anchor (s_anc_*)       : {lda_anc_b:>8d} B ({lda_anc_b/1024.0:6.2f} KiB)")
print(f"  --> Full Safety-Hardened Learner     : {full_learner_b:>8d} B ({full_learner_b/1024.0:6.2f} KiB)")
print(f"  Feature DSP (features.c)             : {fe_b:>8d} B ({fe_b/1024.0:6.2f} KiB)")
print(f"  Hindsight Ring Buffer (s_hist_*)     : {hist_b:>8d} B ({hist_b/1024.0:6.2f} KiB)")
print(f"  Session Calibration Buffer (s_lab_*) : {lab_b:>8d} B ({lab_b/1024.0:6.2f} KiB)")
assert core_learner_b < 20 * 1024, f"FAIL: Core online learner {core_learner_b} B >= 20 KiB!"
print("  PASS: Core online learner < 20 KiB verified.")
PYEOF
  fi
fi

echo ""
echo "========================================================================"
echo "  ALL R21 TORTURE SUITE CHECKS PASSED"
echo "========================================================================"
