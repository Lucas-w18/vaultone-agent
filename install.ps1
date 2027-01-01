# One-step setup on Windows. Double-click install.cmd, or run: powershell -ExecutionPolicy Bypass -File install.ps1
# Without a checkout: irm https://raw.githubusercontent.com/Lucas-w18/vaultone-agent/main/install.ps1 | iex
#   needs nothing installed first: uv (astral.sh) brings its own Python, and puts `vaultone` on your PATH.
#   With VAULTONE_DIR set (or an older clone in %LOCALAPPDATA%\vaultone) it uses a git clone there instead.
# Safe to run again: it only adds what is missing.
$ErrorActionPreference = "Continue"   # "Stop" would abort on any pip warning (PowerShell 5.1 treats stderr as an error)

function Say($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }
function Stop-Setup($msg) { Write-Host "`n$msg" -ForegroundColor Yellow; exit 1 }

if (-not $PSScriptRoot) {      # piped into iex: `return`, because `exit` would close the user's window
    $dest = if ($env:VAULTONE_DIR) { $env:VAULTONE_DIR } else { Join-Path $env:LOCALAPPDATA "vaultone" }
    $from = if ($env:VAULTONE_REPO) { $env:VAULTONE_REPO } else { "https://github.com/Lucas-w18/vaultone-agent" }
    if (-not $env:VAULTONE_DIR -and -not $env:VAULTONE_REPO -and -not (Test-Path (Join-Path $dest ".git"))) {
        $env:PATH = (Join-Path $HOME ".local\bin") + ";" + $env:PATH
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
            Say "Getting uv, which brings Python along"
            powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        }
        if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {      # went on without it and said it was done
            Write-Host "uv could not be installed (the messages above say why). Get it from https://docs.astral.sh/uv/ and run this again." -ForegroundColor Yellow
            return
        }
        Say "Installing VaultOne"
        $what = if ($env:VAULTONE_PACKAGE) { $env:VAULTONE_PACKAGE } else { "vaultone" }
        uv tool install --quiet --upgrade --python 3.12 $what
        if ($LASTEXITCODE) { Write-Host "Installing failed (the messages above say why)." -ForegroundColor Yellow; return }
        uv tool update-shell 2>$null | Out-Null
        $mine = if ($env:VAULTONE_HOME) { $env:VAULTONE_HOME } else { Join-Path $HOME ".vaultone" }
        if (Test-Path (Join-Path $mine "models.yaml")) { Write-Host "Your settings are kept." }
        elseif ([Console]::IsInputRedirected) {
            vaultone setup --yes
            if (-not $?) { Write-Host "Setup failed. Run vaultone setup to try again." -ForegroundColor Yellow; return }
        }
        else { $start = $true }
        Write-Host "`nFrom now on, in a new terminal: vaultone     (update later: uv tool upgrade vaultone)" -ForegroundColor Cyan
        if ($start) { vaultone }      # the same few questions as any first start, and then straight in
        return
    }
    Say "Getting VaultOne into $dest"
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Write-Host "git is not installed. Get it from https://git-scm.com/download/win, then run this again." -ForegroundColor Yellow
        return
    }
    if (Test-Path (Join-Path $dest ".git")) { git -C $dest pull --ff-only } else { git clone --depth 1 $from $dest }
    if ($LASTEXITCODE) {
        Write-Host "Could not get or update $dest (git says why above)." -ForegroundColor Yellow
        return
    }
    powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dest "install.ps1")
    return
}
Set-Location -LiteralPath $PSScriptRoot -ErrorAction Stop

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
    if ($LASTEXITCODE -or -not (Test-Path ".venv\Scripts\python.exe")) { Stop-Setup "Could not make .venv. Check free space and write access." }
}
$vpy = ".venv\Scripts\python.exe"

Say "Installing VaultOne"
$log = ".venv\pip.log"                                 # pip's warnings, shown only if it fails
& $vpy -m pip install --quiet --upgrade pip 2> $log
& $vpy -m pip install --quiet -e . 2>> $log
if ($LASTEXITCODE) { Get-Content $log; Stop-Setup "Installing failed (the messages above say why)." }

Say "Setting up: your model, what the agent may do, and your own context"
& $vpy -m harness setup
if ($LASTEXITCODE) { Stop-Setup "Setup failed (see the error above). Run it again with: .\run.cmd setup" }

Say "Done"
Write-Host @"
  .\run.cmd                chat in this window
  .\run.cmd setup          change the model or your context again
  .\run.cmd permissions    see or change what the agent may do without asking
  .\run.cmd serve          the phone app (needs Tailscale; see docs\GATEWAY.md)
  .\run.cmd serve --show-token   the login code for your phone
  .\run.cmd media          what the video studio still needs (docs\SETUP-MEDIA.md)
"@
