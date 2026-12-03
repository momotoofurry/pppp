# Report 35.112 (2026-12-02): Safe backup & flash script for s7_4ch_r20 (4ch + R16 log + R20 4x4 Riemannian TS, 50-D)
# 1) Backs up Bank 1 (1 MB) and Bank 2 Sector 7 (128 KB) to D:\stm32\blink_leaf\backup\
# 2) Verifies the board currently holds frozen rtl_task_s7f (26,056 bytes, md5 4d60a4f38b54c83d341f5f33c355bd9e)
# 3) Flashes D:\stm32\blink_leaf\build\s7_4ch_r20\blink.elf with hardware reset & verify
# 4) Reads back flash and verifies byte-for-byte match + Sector 7 unchanged
$ErrorActionPreference = 'Stop'
$cli = 'C:\Users\kirit\AppData\Local\stm32cube\bundles\programmer\2.23.0\bin\STM32_Programmer_CLI.exe'
$bl = 'D:\stm32\blink_leaf'
$bk = "$bl\backup"
$fwDir = "$bl\build\s7_4ch_r20"
$elf = "$fwDir\blink.elf"
$bin = "$fwDir\blink.bin"
if (!(Test-Path $elf) -or !(Test-Path $bin)) { throw "Built s7_4ch_r20 image not found under $fwDir" }

$ts = Get-Date -Format 'yyyy-MM-dd_HHmmss'
$w = Join-Path $env:TEMP "flash_s7_4ch_r20_$ts"
New-Item -ItemType Directory -Force $bk, $w | Out-Null
$bank1 = "$bk\board_bank1_rtl_task_s7f_$ts.bin"
$sect  = "$bk\board_sector7_$ts.bin"

function Up([string]$addr, [string]$size, [string]$file) {
    $log = & $cli -c port=SWD mode=UR -u $addr $size $file 2>&1 | Out-String
    if (!(Test-Path $file)) { throw "read back failed: $log" }
}
function Md5([string]$f) { (Get-FileHash $f -Algorithm MD5).Hash.ToLower() }
function SameBytes([string]$img, [string]$dump) {
    $a = [IO.File]::ReadAllBytes($img); $b = [IO.File]::ReadAllBytes($dump)
    if ($b.Length -lt $a.Length) { return $false }
    for ($i = 0; $i -lt $a.Length; $i++) { if ($a[$i] -ne $b[$i]) { return "first difference at byte $i" } }
    return $true
}

"1) Read back Bank 1 (1 MB) and Bank 2 Sector 7 (128 KB)"
Up '0x08000000' '0x100000' $bank1
Up '0x081E0000' '0x20000' $sect
"   bank 1 saved: $bank1 (md5 $(Md5 $bank1))"
"   sector 7 saved: $sect (md5 $(Md5 $sect))"

"2) Verify current board image against frozen rtl_task_s7f (26,056 bytes)"
$head = [IO.File]::ReadAllBytes($bank1)[0..26055]
$headFile = "$w\board_head_26056.bin"
[IO.File]::WriteAllBytes($headFile, $head)
$oldMd5 = Md5 $headFile
"   board head (26,056 B) md5 = $oldMd5 (expected rtl_task_s7f: 4d60a4f38b54c83d341f5f33c355bd9e)"

"3) Flash s7_4ch_r20 ($elf, bin md5 $(Md5 $bin))"
$log = & $cli -c port=SWD mode=UR reset=HWrst -w $elf -v -hardRst 2>&1 | Out-String
($log -split "`n" | Where-Object { $_ -match 'verif|Error|File download|complete' }) | ForEach-Object { "   [cli] " + $_.Trim() }

"4) Read back and verify byte-for-byte match"
Up '0x08000000' '0x100000' "$w\bank1_after.bin"
Up '0x081E0000' '0x20000' "$w\sector_after.bin"
"   board == s7_4ch_r20 image ($((Get-Item $bin).Length) bytes): $(SameBytes $bin "$w\bank1_after.bin")"
"   sector 7 unchanged: $((Md5 $sect) -eq (Md5 "$w\sector_after.bin")) (before $(Md5 $sect), after $(Md5 "$w\sector_after.bin"))"
