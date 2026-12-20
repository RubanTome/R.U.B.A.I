# Installs R.U.B.A.I on Windows and adds the `rubai` command to every terminal.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1
#
# Then open a new terminal and run:  rubai start
# Running it again is safe: it only updates what is needed.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"

function Step($text) { Write-Host "  > $text" -ForegroundColor Cyan }

Write-Host ""
Write-Host "  R.U.B.A.I installer" -ForegroundColor Blue
Write-Host ""

# 1. An isolated Python environment in .venv
if (-not (Test-Path $Python)) {
    Step "Creating the Python environment (.venv)"
    if (Get-Command py -ErrorAction SilentlyContinue) {
        py -3 -m venv $Venv
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        python -m venv $Venv
    } else {
        throw "Python 3.11 or newer is needed: https://www.python.org/downloads/"
    }
}

# 2. Dependencies, and the `rubai` command inside .venv
Step "Installing the dependencies (this can take a few minutes the first time)"
& $Python -m pip install --quiet --upgrade pip
& $Python -m pip install --quiet -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip could not install the dependencies." }
& $Python -m pip install --quiet --no-deps -e $Root
if ($LASTEXITCODE -ne 0) { throw "pip could not install R.U.B.A.I." }

# 3. A small rubai.cmd in %USERPROFILE%\.rubai\bin, added to your PATH, so
#    `rubai` works in any terminal without activating .venv.
$Bin = Join-Path $HOME ".rubai\bin"
New-Item -ItemType Directory -Force -Path $Bin | Out-Null
$Exe = Join-Path $Venv "Scripts\rubai.exe"
Set-Content -Path (Join-Path $Bin "rubai.cmd") -Encoding ASCII -Value "@echo off`r`n`"$Exe`" %*"

$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UserPath) { $UserPath = "" }
if (($UserPath -split ";") -notcontains $Bin) {
    Step "Adding $Bin to your PATH"
    $NewPath = if ($UserPath) { "$UserPath;$Bin" } else { $Bin }
    [Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
}
if (($env:Path -split ";") -notcontains $Bin) { $env:Path = "$env:Path;$Bin" }

Write-Host ""
Write-Host "  Done. Open a new terminal and run:" -ForegroundColor Green
Write-Host ""
Write-Host "      rubai start" -ForegroundColor White
Write-Host ""
