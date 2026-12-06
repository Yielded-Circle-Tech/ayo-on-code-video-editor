# Ayo on Code Video Editor: Windows check and setup.
# Works in Windows PowerShell 5.1 and PowerShell 7.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\doctor.ps1            check only
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\doctor.ps1 -Install   check and install what is missing
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\doctor.ps1 -Effects   add the effects parts
#     (about 50 MB to download, into .venv, only after the user said yes to effects)
#
# Installs (only with -Install, after the user said yes): Python 3.11 and FFmpeg with winget
# (for this user only), the Python parts into the .venv folder inside this project,
# and the speech model into %LOCALAPPDATA%\ayo-on-code-editor\models.

param([switch]$Install, [switch]$Effects)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

function Say($text) { Write-Output $text }

# 1. Files from a downloaded zip are marked "from the internet". Unblock them.
try {
    Get-ChildItem -LiteralPath $root -Recurse -File -ErrorAction SilentlyContinue |
        Unblock-File -ErrorAction SilentlyContinue
} catch { }

# 2. Find a real Python (3.11 to 3.13, 64-bit; 3.11 is the tested one, so it is tried first)
function Test-Python($exe, $extra) {
    if (-not $exe) { return $false }
    try {
        $code = "import sys,struct;v=sys.version_info;print('ok' if (3,11)<=v[:2]<=(3,13) and struct.calcsize('P')==8 else 'no')"
        $out = & $exe @extra -c $code 2>$null
        return ($LASTEXITCODE -eq 0 -and "$out".Trim() -eq 'ok')
    } catch { return $false }
}

function Find-Python {
    $venv = Join-Path $root '.venv\Scripts\python.exe'
    $mark = Join-Path $root '.venv\ayo-root.txt'
    $moved = (Test-Path -LiteralPath $mark) -and ((Get-Content -LiteralPath $mark -Raw).Trim() -ne $root)
    if ((-not $moved) -and (Test-Path -LiteralPath $venv)) { if (Test-Python $venv @()) { return $venv } }
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) {
        foreach ($v in @('-3.11', '-3.12', '-3.13')) {
            if (Test-Python $py.Source @($v)) {
                $real = & $py.Source $v -c "import sys;print(sys.executable)" 2>$null
                if ($real) { return "$real".Trim() }
            }
        }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike '*WindowsApps*') { if (Test-Python $cmd.Source @()) { return $cmd.Source } }
    $places = @()
    foreach ($n in @('312', '311', '313')) {
        $places += Join-Path $env:LOCALAPPDATA "Programs\Python\Python$n\python.exe"
        $places += Join-Path $env:ProgramFiles "Python$n\python.exe"
        $places += "C:\Python$n\python.exe"
    }
    foreach ($p in $places) { if ((Test-Path -LiteralPath $p) -and (Test-Python $p @())) { return $p } }
    return $null
}

function Find-FFmpeg {
    $cmd = Get-Command ffmpeg -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $link = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Links\ffmpeg.exe'
    if (Test-Path -LiteralPath $link) { return $link }
    $pk = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
    if (Test-Path -LiteralPath $pk) {
        $hit = Get-ChildItem -LiteralPath $pk -Directory -Filter 'Gyan.FFmpeg*' -ErrorAction SilentlyContinue |
            ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Recurse -Filter 'ffmpeg.exe' -ErrorAction SilentlyContinue } |
            Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    foreach ($p in @('C:\ffmpeg\bin\ffmpeg.exe', (Join-Path $env:LOCALAPPDATA 'Programs\ffmpeg\bin\ffmpeg.exe'))) {
        if (Test-Path -LiteralPath $p) { return $p }
    }
    return $null
}

$storeAlias = $false
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if ($pyCmd -and $pyCmd.Source -like '*WindowsApps*') { $storeAlias = $true }

$python = Find-Python
$ffmpeg = Find-FFmpeg
$winget = Get-Command winget -ErrorAction SilentlyContinue

if ($Install) {
    if ((-not $python -or -not $ffmpeg) -and -not $winget) {
        Say "Problem: this Windows has no 'winget' installer, so I cannot install Python or FFmpeg for you."
        Say "Fix: open the Microsoft Store, search for 'App Installer', install or update it, then say 'set me up' again."
        exit 1
    }
    if (-not $python) {
        Say "Installing Python 3.11 (about 25 MB). Windows may show a permission popup. Click Yes."
        & $winget.Source install -e --id Python.Python.3.11 --scope user --silent --accept-package-agreements --accept-source-agreements --disable-interactivity | Out-Null
        $python = Find-Python
        if (-not $python) { Say "Problem: Python did not install. Close Claude, open it again, and say 'set me up' again."; exit 1 }
        Say "Python is installed."
    }
    if (-not $ffmpeg) {
        Say "Installing FFmpeg (about 100 MB). Windows may show a permission popup. Click Yes."
        & $winget.Source install -e --id Gyan.FFmpeg.Essentials --silent --accept-package-agreements --accept-source-agreements --disable-interactivity | Out-Null
        $ffmpeg = Find-FFmpeg
        if (-not $ffmpeg) { Say "Problem: FFmpeg did not install. Close Claude, open it again, and say 'set me up' again."; exit 1 }
        Say "FFmpeg is installed."
    }
    $venvPy = Join-Path $root '.venv\Scripts\python.exe'
    $mark = Join-Path $root '.venv\ayo-root.txt'
    if ((Test-Path -LiteralPath $mark) -and ((Get-Content -LiteralPath $mark -Raw).Trim() -ne $root)) {
        Say "This folder was moved or renamed. Rebuilding the private Python folder (.venv)."
        Remove-Item -LiteralPath (Join-Path $root '.venv') -Recurse -Force -ErrorAction SilentlyContinue
        if ($python -like "$root*") { $python = Find-Python }
    }
    if (-not (Test-Path -LiteralPath $venvPy)) {
        Say "Making a private Python folder for the editor (.venv)."
        & $python -m venv (Join-Path $root '.venv')
        if ($LASTEXITCODE -ne 0) { Say "Problem: could not make the .venv folder. Is the disk full?"; exit 1 }
    }
    Say "Installing the Python parts (about 80 MB). This can take a few minutes."
    New-Item -ItemType Directory -Force -Path (Join-Path $root 'work') | Out-Null
    & $venvPy -m pip install --disable-pip-version-check --no-input -q -r (Join-Path $root 'requirements.txt') 2>&1 |
        Out-File -FilePath (Join-Path $root 'work\pip-install.log') -Encoding utf8
    if ($LASTEXITCODE -ne 0) {
        Say "Problem: the Python parts did not install. Check the internet and say 'set me up' again. Details: work\pip-install.log"
        exit 1
    }
    Say "Python parts installed."
    Set-Content -LiteralPath $mark -Value $root -Encoding ASCII
    $python = $venvPy
    & $venvPy (Join-Path $root 'scripts\doctor.py') --download-model
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

if ($Effects) {
    $venvPy = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venvPy)) { Say "Problem: set up the editor first, then add effects."; exit 1 }
    Say "Adding the effects parts (about 50 MB to download). This can take a few minutes."
    New-Item -ItemType Directory -Force -Path (Join-Path $root 'work') | Out-Null
    & $venvPy -m pip install --disable-pip-version-check --no-input -q -r (Join-Path $root 'requirements-effects.txt') 2>&1 |
        Out-File -FilePath (Join-Path $root 'work\pip-effects.log') -Encoding utf8
    if ($LASTEXITCODE -ne 0) {
        Say "Problem: the effects parts did not install. Check the internet and try again. Details: work\pip-effects.log"
        exit 1
    }
    Say "Effects parts installed."
    $python = $venvPy
}

if (-not $python) {
    if ($storeAlias) {
        Say "Note: the 'python' command on this computer is only a shortcut to the Microsoft Store, not a real Python."
    }
    Say "Python 3.11 is not installed yet. Setup can install it (about 25 MB)."
    if (-not $ffmpeg) { Say "FFmpeg is not installed yet either (about 100 MB)." }
    # A check that finds things to set up has worked, so it is not an error.
    if ($Install) { exit 1 }
    exit 0
}

$args2 = @((Join-Path $root 'scripts\doctor.py'), '--python', $python)
if ($ffmpeg) { $args2 += @('--ffmpeg', $ffmpeg) }
if ($Install) { $args2 += '--after-install' }
& $python @args2
exit $LASTEXITCODE
