# malo_install.ps1 — install portable MaloLink on a Windows system.
# Copies the MaloLink scripts into ~/.malo/app (repo-independent), creates the
# data/staging dirs and prints the run command. Idempotent: re-running just
# refreshes the scripts. Secrets are NOT copied - each machine generates its
# own token on first run.
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$App = if ($env:MALO_APP) { $env:MALO_APP } else { Join-Path $HOME ".malo\app" }
$Data = if ($env:MALO_DATA) { $env:MALO_DATA } else { Join-Path $HOME ".malo\data" }
$Staging = if ($env:MALO_STAGING) { $env:MALO_STAGING } else { Join-Path $HOME ".malo\staging" }

$python = (Get-Command python -ErrorAction SilentlyContinue)
if (-not $python) { $python = (Get-Command python3 -ErrorAction SilentlyContinue) }
if (-not $python) {
  Write-Host "python not found - install Python 3.8+ first." -ForegroundColor Red
  exit 1
}

New-Item -ItemType Directory -Force -Path $App, $Data, $Staging | Out-Null
foreach ($f in @("malo_link.py", "malo_bundle.py", "malo_travel.py")) {
  Copy-Item -LiteralPath (Join-Path $Here $f) -Destination (Join-Path $App $f) -Force
}

Write-Host "Installed MaloLink:"
Write-Host "  scripts   -> $App (malo_link.py, malo_bundle.py, malo_travel.py)"
Write-Host "  data      -> $Data  (MALO_DATA override)"
Write-Host "  staging   -> $Staging  (MALO_STAGING override)"
Write-Host ""
Write-Host "First run auto-generates a token at ~/.config/malo_link_token (shown once)."
Write-Host "Start it:"
Write-Host "  python $App\malo_link.py"
Write-Host ""
Write-Host "Travel between systems:"
Write-Host "  python $App\malo_travel.py status"
Write-Host "  python $App\malo_travel.py vacate --to HOST:PORT"
