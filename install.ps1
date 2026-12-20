# Slay Tracker installer  -  by eyesore
# Installs Python, Tesseract OCR (the text reader) and the Python add-ons,
# puts a "Slay Tracker" shortcut on the Desktop, then opens the tracker.
# Anything already installed is skipped, so running this again is safe.
#
# This script never downloads files itself. Python and Tesseract are installed with
# winget (Windows' own app installer, which checks each download against a known hash).
# If winget isn't available, it opens the official download page for you instead.

$ErrorActionPreference = 'Continue'
$AppDir = $PSScriptRoot
$Script = Join-Path $AppDir 'slay_tracker.py'

function Say($msg, $color = 'White') { Write-Host $msg -ForegroundColor $color }
function Step($n, $msg) { Write-Host ''; Write-Host "[$n/4] $msg" -ForegroundColor Cyan }
function Done-Exit($code) { Write-Host ''; Read-Host 'Press Enter to close'; exit $code }
function Has-Winget { [bool](Get-Command winget -ErrorAction SilentlyContinue) }

function Find-Python {
    $launchers = @()
    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) { $launchers += $pyCmd.Source }
    $launchers += "$env:LOCALAPPDATA\Programs\Python\Launcher\py.exe"
    $launchers += "$env:WINDIR\py.exe"
    foreach ($l in $launchers) {
        if ($l -and (Test-Path $l)) {
            try {
                $exe = & $l -3 -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $exe -and (Test-Path $exe.Trim())) { return $exe.Trim() }
            } catch {}
        }
    }
    foreach ($v in '314', '313', '312', '311', '310') {
        foreach ($p in @("$env:LOCALAPPDATA\Programs\Python\Python$v\python.exe",
                         "$env:ProgramFiles\Python$v\python.exe")) {
            if (Test-Path $p) { return $p }
        }
    }
    return $null
}

function Find-Tesseract {
    foreach ($p in @("$env:ProgramFiles\Tesseract-OCR\tesseract.exe",
                     "${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe",
                     "$env:LOCALAPPDATA\Programs\Tesseract-OCR\tesseract.exe",
                     "$env:LOCALAPPDATA\Tesseract-OCR\tesseract.exe")) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

Say '======================================' Yellow
Say '        Slay Tracker - Installer' Yellow
Say '               by eyesore' Magenta
Say '======================================' Yellow
Say 'This can take a few minutes. If Windows asks for permission, click Yes.'

if (-not (Test-Path $Script)) {
    Say ''
    Say 'slay_tracker.py is missing from this folder.' Red
    Say 'Extract the whole zip first, then run "Install Slay Tracker" from the extracted folder.' Red
    Done-Exit 1
}

# ---------------------------------------------------------------- 1. Python
Step 1 'Python'
$py = Find-Python
if ($py) {
    Say "Already installed: $py" Green
} else {
    if (Has-Winget) {
        Say 'Installing Python 3.12...'
        winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Host
        $py = Find-Python
    }
    if (-not $py) {
        Say 'Could not install Python automatically.' Red
        Say 'Opening the official Python download page. Install it (check "Add python.exe to PATH"),'
        Say 'then come back to this window.'
        Start-Process 'https://www.python.org/downloads/'
        Read-Host 'Press Enter after Python is installed'
        $py = Find-Python
        if (-not $py) { Say 'Still not found. Run this installer again after installing Python.' Red; Done-Exit 1 }
    }
    Say "Python installed: $py" Green
}

# ---------------------------------------------------------------- 2. Tesseract
Step 2 'Tesseract OCR (reads the leaderboard text)'
$tess = Find-Tesseract
if ($tess) {
    Say "Already installed: $tess" Green
} else {
    if (Has-Winget) {
        Say 'Installing Tesseract... (click Yes if Windows asks)'
        winget install -e --id UB-Mannheim.TesseractOCR --silent --accept-package-agreements --accept-source-agreements | Out-Host
        $tess = Find-Tesseract
    }
    if (-not $tess) {
        Say 'Could not install Tesseract automatically.' Red
        Say 'Opening the official download page. Get the Windows installer (.exe), install it with the default folder,'
        Say 'then come back to this window.'
        Start-Process 'https://github.com/UB-Mannheim/tesseract/wiki'
        Read-Host 'Press Enter after Tesseract is installed'
        $tess = Find-Tesseract
        if (-not $tess) { Say 'Still not found. Run this installer again after installing Tesseract.' Red; Done-Exit 1 }
    }
    Say "Tesseract installed: $tess" Green
}

# ---------------------------------------------------------------- 3. Add-ons
Step 3 'Python add-ons (screen capture + text reading)'
& $py -m pip install --upgrade --disable-pip-version-check mss pillow pytesseract | Out-Host
if ($LASTEXITCODE -ne 0) {
    Say 'Retrying...'
    & $py -m ensurepip --upgrade | Out-Host
    & $py -m pip install --user --upgrade --disable-pip-version-check mss pillow pytesseract | Out-Host
}
& $py -c "import tkinter, mss, PIL, pytesseract" 2>$null
if ($LASTEXITCODE -ne 0) {
    Say 'The add-ons did not install correctly. Check your internet connection and run this installer again.' Red
    Done-Exit 1
}
Say 'Add-ons installed.' Green

# ---------------------------------------------------------------- 4. Shortcut
Step 4 'Desktop shortcut'
$pyw = Join-Path (Split-Path $py) 'pythonw.exe'      # runs without a black console window
if (-not (Test-Path $pyw)) { $pyw = $py }
try {
    $desktop = [Environment]::GetFolderPath('Desktop')
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut((Join-Path $desktop 'Slay Tracker.lnk'))
    $lnk.TargetPath = $pyw
    $lnk.Arguments = '"' + $Script + '"'
    $lnk.WorkingDirectory = $AppDir
    $lnk.Description = 'Slay Tracker'
    $lnk.Save()
    Say 'Added "Slay Tracker" to your Desktop.' Green
} catch {
    Say 'Could not make the Desktop shortcut. You can still open slay_tracker.py from this folder.' Yellow
}

Say ''
Say 'All done! Opening Slay Tracker...' Green
Say 'Next time, just double-click "Slay Tracker" on your Desktop.'
Start-Process -FilePath $pyw -ArgumentList ('"' + $Script + '"') -WorkingDirectory $AppDir
Start-Sleep -Seconds 4
