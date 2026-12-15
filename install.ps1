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

Say "Making your private home (~\.vaultone)"
& $vpy -m harness init
if ($LASTEXITCODE) { Stop-Setup "Setup of ~\.vaultone failed (see the error above)." }

Say "Checking Ollama (runs the AI model)"
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Stop-Setup ("Ollama is not installed. Get it from https://ollama.com/download " +
                "or run: winget install Ollama.Ollama`nThen run this again to finish.")
}
$model = & $vpy -c "import yaml; d = yaml.safe_load(open('models.yaml', encoding='utf-8')); print(d['models'][d['default']]['model'])"
if ((ollama list) -match [regex]::Escape($model)) {
    Write-Host "$model is already downloaded"
} else {
    Write-Host "The default model is $model (about 36 GB; it needs a GPU with 24 GB+ or lots of RAM)."
    Write-Host "A smaller one works too: put its name in models.yaml under 'model:' and run this again."
    if ((Read-Host "Download $model now? [Y/n]") -notmatch "^[nN]") { ollama pull $model }
}

Say "Done"
Write-Host @"
  run.cmd                chat in this window
  run.cmd serve          the phone app (needs Tailscale; see docs\GATEWAY.md)
  run.cmd serve --show-token   the login code for your phone
  run.cmd media          what the video studio still needs (docs\SETUP-MEDIA.md)
"@
