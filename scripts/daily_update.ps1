# Daily local job (run by Task Scheduler at 7:00 AM ET via `nba schedule install`).
# nba update -> nba check -> commit slim snapshot -> push (if a remote exists).
# Exit code != 0 makes Task Scheduler retry (3x, 15 min apart).

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
$env:PYTHONIOENCODING = "utf-8"
$env:COLUMNS = "140"
$date = Get-Date -Format "yyyy-MM-dd"
New-Item -ItemType Directory -Force (Join-Path $root "logs") | Out-Null
$log = Join-Path $root "logs\daily-$date.log"

function Write-Log([string]$msg) { "$(Get-Date -Format s) $msg" | Out-File -FilePath $log -Append -Encoding utf8 }
function Invoke-Step([string]$cmd) {
    cmd /c "$cmd >> `"$log`" 2>&1"
    return $LASTEXITCODE
}

Write-Log "=== daily update start ($date)"
$rc = Invoke-Step "uv run nba update"
if ($rc -ne 0) { Write-Log "nba update FAILED (exit $rc)"; exit $rc }

$rc = Invoke-Step "uv run nba check"
if ($rc -ne 0) { Write-Log "nba check FAILED (exit $rc) - snapshot not committed"; exit $rc }

git add data/snapshots data/runs.parquet data/ref 2>&1 | Out-Null
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
    git commit -m "snapshot $date" 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
    Write-Log "committed snapshot $date"
} else {
    Write-Log "nothing new to commit"
}

if (git remote) {
    $rc = Invoke-Step "git push"
    if ($rc -ne 0) { Write-Log "git push FAILED (exit $rc)"; exit $rc }
} else {
    Write-Log "no git remote configured; skipping push"
}
Write-Log "=== done"
exit 0
