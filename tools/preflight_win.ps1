# R21 pre-session check, Windows side (lab_kit/SOP_Kinova_R21.md 0.2). Run from the repo root:
#   cd \\wsl.localhost\Ubuntu-22.04\home\momo1234\model-leaf
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\preflight_win.ps1 -Id T01
# Checks Python packages, that build\pc\*.exe are newer than their .cs, the COM port, the board firmware
# (reads the image back over ST-LINK under reset and compares its md5 with t1_r21.yaml; never writes the board),
# the Windows data folder D:\r21_data\<Id>\ (created if missing) and free disk space, and the Trigno TCU port.
# Exits 1 if anything FAILs. -SkipBoard skips the ST-LINK read-back (it resets the board).
param(
    [Parameter(Mandatory = $true)][string]$Id,
    [string]$Port = 'COM6',
    [string]$DataRoot = 'D:\r21_data',
    [switch]$SkipBoard
)
$ErrorActionPreference = 'Continue'
$script:fails = 0; $script:warns = 0
function Rep([string]$lvl, [string]$name, [string]$detail = '') {
    if ($lvl -eq 'FAIL') { $script:fails++ } elseif ($lvl -eq 'WARN') { $script:warns++ }
    $line = '{0,-4} {1}' -f $lvl, $name
    if ($detail) { $line += "  ($detail)" }
    Write-Output $line
}
if ($Id -notmatch '^[A-Za-z]\w{1,15}$') { Write-Output 'FAIL -Id must be a short subject code such as T01'; exit 1 }
if (!(Test-Path 'src\pc\TrignoBridge.cs') -or !(Test-Path 'src\assist\profiles\t1_r21.yaml')) {
    Write-Output 'FAIL run this from the repo root: cd \\wsl.localhost\Ubuntu-22.04\home\momo1234\model-leaf'; exit 1
}
Write-Output "=== R21 preflight (Windows)  id=$Id  repo=$((Get-Location).ProviderPath)"

# 1) Python on Windows: day2_reload.py --port and udp_tcp_relay.py
$py = & python -c "import numpy, serial; print(numpy.__version__, serial.__version__)" 2>&1
if ($LASTEXITCODE -eq 0) { Rep 'PASS' 'python: numpy + pyserial' "$py" }
else { Rep 'FAIL' 'python: numpy / pyserial missing' 'python -m pip install numpy pyserial' }

# 2) executables built from the current sources
foreach ($p in @(@('TrignoBridge', 'exe'), @('TaskScreen', 'winexe'))) {
    $exe = "build\pc\$($p[0]).exe"; $cs = "src\pc\$($p[0]).cs"
    $fix = "csc.exe /nologo /optimize+ /codepage:65001 /target:$($p[1]) /out:$exe $cs (SOP 0.3)"
    if (!(Test-Path $exe)) { Rep 'FAIL' "$exe missing" $fix }
    elseif ((Get-Item $exe).LastWriteTime -lt (Get-Item $cs).LastWriteTime) { Rep 'FAIL' "$exe older than $cs" $fix }
    else { Rep 'PASS' "$exe up to date" }
}

# 3) COM port present and free
$dev = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.FriendlyName -match "\($Port\)" }
if (!$dev) { Rep 'FAIL' "$Port not found" 'plug in the NUCLEO USB (ST-LINK side)' }
else {
    try { $sp = New-Object System.IO.Ports.SerialPort $Port, 921600; $sp.Open(); $sp.Close(); Rep 'PASS' "$Port present and free" }
    catch { Rep 'FAIL' "$Port is in use" 'close TrignoBridge / day2_reload / other serial tools' }
}

# 4) board firmware = the image in t1_r21.yaml
$yaml = Get-Content 'src\assist\profiles\t1_r21.yaml'
$wantMd5 = (($yaml | Select-String '^firmware_md5:\s*(\S+)').Matches.Groups[1].Value)
$wantLen = [int](($yaml | Select-String '^firmware_bytes:\s*(\d+)').Matches.Groups[1].Value)
if ($SkipBoard) { Rep 'WARN' 'board firmware not checked (-SkipBoard)' }
elseif (!$wantMd5 -or !$wantLen) { Rep 'FAIL' 't1_r21.yaml has no firmware_md5 / firmware_bytes' }
else {
    $cli = Get-ChildItem "$env:LOCALAPPDATA\stm32cube\bundles\programmer\*\bin\STM32_Programmer_CLI.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName | Select-Object -Last 1
    if (!$cli) { Rep 'FAIL' 'STM32_Programmer_CLI.exe not found' 'install the STM32Cube programmer bundle' }
    else {
        $dump = Join-Path $env:TEMP "r21_preflight_fw_$Id.bin"; Remove-Item $dump -ErrorAction SilentlyContinue
        $log = & $cli.FullName -c port=SWD mode=UR -u 0x08000000 $wantLen $dump 2>&1 | Out-String
        if (!(Test-Path $dump)) { Rep 'FAIL' 'could not read the board over ST-LINK' (($log -split "`n" | Select-String 'rror' | Select-Object -First 1).Line) }
        else {
            $got = (Get-FileHash $dump -Algorithm MD5).Hash.ToLower()
            if ($got -eq $wantMd5.ToLower()) { Rep 'PASS' "board firmware md5 $got ($wantLen B)" }
            else { Rep 'FAIL' "board firmware md5 $got, expected $wantMd5" 'wrong or missing firmware: do not start; see memory/SOP header' }
            Remove-Item $dump -ErrorAction SilentlyContinue
            & $cli.FullName -c port=SWD mode=UR -hardRst 2>&1 | Out-Null    # leave the board running after the read
        }
    }
}

# 5) Windows data folder and disk space (2 kHz EMG CSV ~ 0.3 MB/s)
$dir = Join-Path $DataRoot $Id
New-Item -ItemType Directory -Force $dir | Out-Null
$n = (Get-ChildItem $dir -File -ErrorAction SilentlyContinue | Measure-Object).Count
Rep 'INFO' "data folder $dir" $(if ($n) { "$n files already there" } else { 'empty' })
$drive = (Get-Item $dir).PSDrive
$freeGB = [math]::Round($drive.Free / 1GB, 1)
if ($freeGB -lt 5) { Rep 'FAIL' "only $freeGB GB free on $($drive.Name):" 'a session needs about 1 GB; free space first' }
else { Rep 'PASS' "$freeGB GB free on $($drive.Name):" }

# 6) Trigno Control Utility listening (command port 50040)
$tc = New-Object System.Net.Sockets.TcpClient
try { $ok = $tc.ConnectAsync('127.0.0.1', 50040).Wait(1000) } catch { $ok = $false } finally { $tc.Close() }
if ($ok) { Rep 'PASS' 'Trigno Control Utility reachable on 127.0.0.1:50040' }
else { Rep 'WARN' 'Trigno Control Utility not reachable on 127.0.0.1:50040' 'start TCU and the base station before Day 1 step 2' }

Write-Output ("=== {0}: {1} FAIL, {2} WARN" -f $(if ($script:fails) { 'NOT READY' } else { 'READY' }), $script:fails, $script:warns)
if ($script:fails) { exit 1 } else { exit 0 }
