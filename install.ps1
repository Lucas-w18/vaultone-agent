# One-step setup on Windows. Double-click install.cmd, or run: powershell -ExecutionPolicy Bypass -File install.ps1
# Safe to run again: it only adds what is missing.
$ErrorActionPreference = "Continue"   # "Stop" would abort on any pip warning (PowerShell 5.1 treats stderr as an error)
Set-Location $PSScriptRoot

function Say($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }
function Stop-Setup($msg) { Write-Host "`n$msg" -ForegroundColor Yellow; exit 1 }

Say "Checking Python (3.12 or newer)"
$py = $null
foreach ($c in @("py -3", "python")) {
    $exe, $arg = $c.Split(" ")
    if (Get-Command $exe -ErrorAction SilentlyContinue) {
        $ok = & $exe @($arg | Where-Object { $_ }) -c "import sys; print(sys.version_info >= (3, 12))" 2>$null
        if ($ok -eq "True") { $py = $c; break }
    }
}
if (-not $py) {
    Stop-Setup ("Python 3.12+ is not installed. Get it from https://www.python.org/downloads/ " +
                "(tick 'Add python.exe to PATH'), or run: winget install Python.Python.3.13`nThen run this again.")
}
Write-Host "using $py"

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Say "Making a private Python environment (.venv)"
    $exe, $arg = $py.Split(" ")
    & $exe @($arg | Where-Object { $_ }) -m venv .venv
}
$vpy = ".venv\Scripts\python.exe"

Say "Installing VaultOne"
$log = ".venv\pip.log"                                 # pip's warnings, shown only if it fails
& $vpy -m pip install --quiet --upgrade pip 2> $log
& $vpy -m pip install --quiet -e . 2>> $log
if ($LASTEXITCODE) { Get-Content $log; Stop-Setup "Installing failed (the messages above say why)." }

Say "Setting up: your model, what the agent may do, and your own context"
& $vpy -m harness setup
if ($LASTEXITCODE) { Stop-Setup "Setup failed (see the error above). Run it again with: run.cmd setup" }

Say "Done"
Write-Host @"
  run.cmd                chat in this window
  run.cmd setup          change the model or your context again
  run.cmd permissions    see or change what the agent may do without asking
  run.cmd serve          the phone app (needs Tailscale; see docs\GATEWAY.md)
  run.cmd serve --show-token   the login code for your phone
  run.cmd media          what the video studio still needs (docs\SETUP-MEDIA.md)
"@
