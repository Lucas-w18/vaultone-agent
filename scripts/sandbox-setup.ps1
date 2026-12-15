# Optional, Windows: give agent commands their own limited Windows account.
# Needs OpenSSH Server (Settings > System > Optional features) and Git for Windows.
# Run it from the VaultOne folder (it asks for admin by itself):
#   powershell -ExecutionPolicy Bypass -File scripts\sandbox-setup.ps1
# Safe to run again (e.g. after adding an agent with a new folder). Undo: add -Undo
# More folders to keep it out of: -Protect D:\code,D:\models
#
# What the account CAN do: run any program, use the GPU and your local models, the internet,
# Python/git/pip, and read+write its agent folders.
# What it CANNOT do: read your files (documents, browser logins, keys, .env), change the
# harness code or its rules, or change Windows.
param([switch] $Undo, [string] $ForProfile, [string[]] $Protect = @())
$ErrorActionPreference = "Stop"

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
      [Security.Principal.WindowsBuiltInRole]::Administrator)) {
  $a = "-NoExit -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -ForProfile `"$env:USERPROFILE`"" +
       $(if ($Undo) { " -Undo" } else { "" }) + $(if ($Protect) { " -Protect " + ($Protect -join ",") } else { "" })
  Start-Process powershell.exe -Verb RunAs -ArgumentList $a
  return
}
if (-not $ForProfile) { $ForProfile = $env:USERPROFILE }

$user     = "vaultone-agent"
$vhome    = Join-Path $ForProfile ".vaultone"
$ops      = Join-Path $vhome "ops"
$key      = Join-Path $ops "sandbox_key"
$known    = Join-Path $ops "sandbox_known_hosts"
$sbJson   = Join-Path $vhome "sandbox.json"
$keysFile = Join-Path $env:ProgramData "ssh\vaultone_agent_keys"
$sshdCfg  = Join-Path $env:ProgramData "ssh\sshd_config"
$owner    = (Get-Acl $ForProfile).Owner                     # you
$repo     = Split-Path $PSScriptRoot -Parent                 # this VaultOne folder
$locked   = @($repo) + $Protect | Where-Object { Test-Path $_ }
$marker   = "# >>> vaultone-agent sandbox"
$endMark  = "# <<< vaultone-agent sandbox"

# agent folders: the default one and any `workspace:` an agent file names
$workspaces = @(Join-Path $vhome "workspace")
Get-ChildItem (Join-Path $vhome "agents") -Filter *.md -ErrorAction SilentlyContinue |
  Where-Object { $_.Name -ne "README.md" } | ForEach-Object {
  $m = Select-String -Path $_.FullName -Pattern '^workspace:\s*([^#]+)' | Select-Object -First 1
  if ($m) {
    $w = $m.Matches[0].Groups[1].Value.Trim().Trim('"', "'").Replace('/', '\')
    if ([IO.Path]::IsPathRooted($w) -and $w -notmatch '[<>"|?*]' -and $w.IndexOf(':', 2) -lt 0) { $workspaces += $w }
  }
}
$workspaces = $workspaces | Select-Object -Unique

function Get-EnvFiles { $locked | ForEach-Object { Get-ChildItem $_ -Recurse -Force -File -Filter ".env*" -Depth 3 -ErrorAction SilentlyContinue } }
function Restart-Gateway {
  if (Get-ScheduledTask "VaultOne Gateway" -ErrorAction SilentlyContinue) { Stop-ScheduledTask "VaultOne Gateway"; Start-ScheduledTask "VaultOne Gateway" }
  else { Write-Host "Restart 'run.cmd serve' if it is running." }
}

function Remove-SshdBlock {
  $lines = Get-Content $sshdCfg
  $out = @(); $skip = $false
  foreach ($l in $lines) {
    if ($l -eq $marker) { $skip = $true; continue }
    if ($l -eq $endMark) { $skip = $false; continue }
    if (-not $skip) { $out += $l }
  }
  $out | Set-Content -Encoding ascii $sshdCfg
}

if ($Undo) {
  foreach ($p in $locked + $workspaces) { if (Test-Path $p) { icacls $p /remove:g $user /remove:d $user /T /C /Q | Out-Null } }
  Get-EnvFiles | ForEach-Object { icacls $_.FullName /remove:d $user /Q | Out-Null }
  Remove-SshdBlock; Restart-Service sshd
  Remove-Item $keysFile, $sbJson -Force -ErrorAction SilentlyContinue
  Remove-ItemProperty "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList" -Name $user -ErrorAction SilentlyContinue
  if (Get-LocalUser $user -ErrorAction SilentlyContinue) { Remove-LocalUser $user }
  Get-CimInstance Win32_UserProfile | Where-Object { $_.LocalPath -like "*\$user" } | Remove-CimInstance -ErrorAction SilentlyContinue
  Restart-Gateway
  Write-Host "Sandbox removed: agent commands run as you again." -ForegroundColor Yellow
  return
}

if (-not (Get-Service sshd -ErrorAction SilentlyContinue)) {
  throw "OpenSSH Server is not installed: Settings > System > Optional features > Add > OpenSSH Server, then run this again."
}
$gitBash = "C:/Program Files/Git/bin/bash.exe"
if (-not (Test-Path $gitBash)) { throw "Git for Windows is not installed (https://git-scm.com/download/win)." }
Set-Service sshd -StartupType Automatic

Write-Host "1/6 the agent account ($user)"
if (-not (Get-LocalUser $user -ErrorAction SilentlyContinue)) {
  $chars = [char[]]'abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789!#%+=?'
  $pw = -join (1..32 | ForEach-Object { $chars | Get-Random })   # never saved: the account logs in with a key only
  New-LocalUser -Name $user -Password (ConvertTo-SecureString $pw -AsPlainText -Force) -PasswordNeverExpires `
    -UserMayNotChangePassword -FullName "VaultOne agent" -Description "Runs AI agent commands (VaultOne sandbox)" | Out-Null
}
try { Add-LocalGroupMember -Group "Users" -Member $user -ErrorAction Stop } catch {}
$ul = "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList"
New-Item $ul -Force | Out-Null
New-ItemProperty $ul -Name $user -Value 0 -PropertyType DWord -Force | Out-Null   # not on the sign-in screen

Write-Host "2/6 keep it out of your code, models and secrets"
foreach ($p in $locked) { icacls $p /deny "${user}:(OI)(CI)(W,D,DC,WDAC,WO)" /Q | Out-Null }
Get-EnvFiles | ForEach-Object { icacls $_.FullName /deny "${user}:(R)" /Q | Out-Null; Write-Host "    no access: $($_.FullName)" }

Write-Host "3/6 let it work in the agent folders"
foreach ($w in $workspaces) {
  New-Item -ItemType Directory -Force $w | Out-Null
  icacls $w /grant "${user}:(OI)(CI)M" /Q | Out-Null
  Write-Host "    can work in: $w"
}

Write-Host "4/6 a key only this PC can use"
if (-not (Test-Path $key)) { & ssh-keygen.exe -t ed25519 -q -N '""' -C "vaultone-agent-sandbox" -f $key }
icacls $key /setowner $owner /Q | Out-Null
icacls $key /inheritance:r /grant:r "${owner}:F" "SYSTEM:F" /Q | Out-Null
$pub = (Get-Content "$key.pub" -Raw).Trim()
"from=`"127.0.0.1,::1`",no-port-forwarding,no-agent-forwarding,no-X11-forwarding $pub" |
  Set-Content -Encoding ascii $keysFile
icacls $keysFile /inheritance:r /grant:r "SYSTEM:F" "Administrators:F" /Q | Out-Null

Write-Host "5/6 SSH: this account logs in with that key only"
Remove-SshdBlock
Add-Content -Encoding ascii $sshdCfg @"
$marker
Match User $user
       AuthorizedKeysFile __PROGRAMDATA__/ssh/vaultone_agent_keys
       PasswordAuthentication no
       AllowTcpForwarding no
       X11Forwarding no
$endMark
"@
& "$env:WINDIR\System32\OpenSSH\sshd.exe" -t
if ($LASTEXITCODE -ne 0) { Remove-SshdBlock; throw "sshd_config check failed; nothing changed in SSH" }
Restart-Service sshd

Write-Host "6/6 test"
$ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$opts = @("-i", $key, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "UserKnownHostsFile=$known",
          "-o", "LogLevel=ERROR", "$user@127.0.0.1")
$who = & $ssh @opts "whoami"
& $ssh @opts "git config --global --add safe.directory '*'" | Out-Null
$env1 = Get-EnvFiles | Select-Object -First 1
$leak = if ($env1) { & $ssh @opts "Get-Content '$($env1.FullName)' -ErrorAction SilentlyContinue | Measure-Object | % Count" } else { "0" }
$ws0 = ($workspaces[0]).Replace('\', '/')
$inWs = "cd '$ws0' && echo ok > .sandbox-test && cat .sandbox-test && rm .sandbox-test" | & $ssh @opts "& '$gitBash' -s"
if (Test-Path $known) { icacls $known /setowner $owner /Q | Out-Null }

if ($who -match $user -and "$leak".Trim() -eq "0" -and "$inWs".Trim() -eq "ok") {
  [ordered]@{ user = $user; key = $key.Replace('\', '/'); bash = $gitBash } | ConvertTo-Json |
    Set-Content -Encoding ascii $sbJson
  icacls $sbJson /setowner $owner /Q | Out-Null
  Restart-Gateway
  Write-Host ""
  Write-Host "Sandbox ON. Agent commands now run as $user." -ForegroundColor Green
  Write-Host "  login: $who | can read .env: no | can work in its folder: yes"
} else {
  Write-Host ""
  Write-Host "Test failed, so the sandbox is NOT switched on (agents keep working as before)." -ForegroundColor Red
  Write-Host "  whoami: $who | .env lines readable: $leak | workspace test: $inWs"
}
$fw = Get-NetFirewallRule -Name "OpenSSH-Server-In-TCP" -ErrorAction SilentlyContinue
if ($fw -and $fw.Enabled -eq "True" -and ($fw | Get-NetFirewallAddressFilter).RemoteAddress -contains "Any") {
  Write-Host ""
  Write-Host "Note: Windows lets other devices on your network reach SSH (port 22). The sandbox only needs this PC." -ForegroundColor Yellow
  Write-Host "  If you don't SSH in from elsewhere: Disable-NetFirewallRule -Name OpenSSH-Server-In-TCP"
}
