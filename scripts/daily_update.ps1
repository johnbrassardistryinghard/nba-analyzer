# Daily local job (run by Task Scheduler at 7:00 AM ET and at logon, via `nba schedule install`).
# pull -> nba update -> nba check -> commit slim snapshot -> pull + push -> build site -> publish gh-pages.
# Already done today (full snapshot committed, nothing unpushed, site published) -> exit 0 at once, so the logon
# trigger is cheap. Snapshot done but site not published -> straight to build + publish.
# Exit code != 0 makes Task Scheduler retry (3x, 15 min apart): that includes a failed site build or publish.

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
$published = Join-Path $root "logs\published-$date"   # written after a successful gh-pages publish

# Build the site from what is on main now, check it (nba site exits non-zero if broken) and publish it.
function Publish-Site {
    $rc = Invoke-Step "uv run nba site"
    if ($rc -ne 0) {
        # A failed build leaves an old docs/ behind: publishing it would replace the cloud's newer site.
        Write-Log "site build FAILED (exit $rc); gh-pages left as it is"
        return $rc
    }
    $rc = Invoke-Step "powershell -NoProfile -ExecutionPolicy Bypass -File scripts\publish_pages.ps1"
    if ($rc -ne 0) { Write-Log "gh-pages publish FAILED (exit $rc)"; return $rc }
    New-Item -ItemType File -Force $published | Out-Null
    return 0
}

# Idempotent guard: the logon trigger fires on every sign-in.
$meta = Join-Path $root "data\snapshots\$date\meta.json"
if (Test-Path $meta) {
    $coverage = (Get-Content $meta -Raw | ConvertFrom-Json).coverage
    $dirty = git status --porcelain -- "data/snapshots/$date"
    $ahead = if (git remote) { git rev-list --count "@{u}..HEAD" 2>$null } else { "0" }
    if ($coverage -eq "full" -and -not $dirty -and "$ahead" -eq "0") {
        if (Test-Path $published) {
            Write-Log "today's full snapshot is already committed, pushed and published; nothing to do"
            exit 0
        }
        if (git remote) {
            Write-Log "today's full snapshot is pushed but the site was not published; publishing now"
            exit (Publish-Site)
        }
    }
}

Write-Log "=== daily update start ($date)"

# Start from the newest main, so today's update and site run the code that is live on GitHub. Without this
# the job ran yesterday's code and published yesterday's site over the cloud build (2026-12-17: the new
# Moneyball page was replaced by the old one). Skipped when there are local edits, which must never be lost.
if (git remote) {
    $edits = git status --porcelain --untracked-files=no
    if ($edits) {
        Write-Log "local edits present; not pulling first (this run uses the local code)"
    } else {
        $rc = Invoke-Step "git pull --rebase -X theirs"
        if ($rc -ne 0) { Write-Log "early git pull FAILED (exit $rc); going on with the local code"; git rebase --abort 2>&1 | Out-Null }
    }
}

$rc = Invoke-Step "uv run nba update"
if ($rc -ne 0) { Write-Log "nba update FAILED (exit $rc)"; exit $rc }

$rc = Invoke-Step "uv run nba check"
if ($rc -ne 0) { Write-Log "nba check FAILED (exit $rc) - snapshot not committed"; exit $rc }

git add data/snapshots data/runs.parquet data/ref data/stints data/boxscores data/shots data/shots_xy 2>&1 | Out-Null
if (Test-Path posts) { git add posts 2>&1 | Out-Null }   # Monday post (written once, on Monday snapshots)
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
    git commit -m "snapshot $date" 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
    Write-Log "committed snapshot $date"
} else {
    Write-Log "nothing new to commit"
}

if (git remote) {
    # If the cloud fallback already pushed a partial snapshot today, replay our commit on top;
    # on conflict our (full, local) snapshot wins: during a rebase "theirs" = the commit being replayed.
    # --autostash: uncommitted local edits (a work session left open overnight) are set aside and put back, so
    # they no longer block the push (2026-12-21: an open BACKLOG.md edit stopped the publish; cloud partial won).
    $rc = Invoke-Step "git pull --rebase --autostash -X theirs"
    if ($rc -ne 0) { Write-Log "git pull --rebase FAILED (exit $rc)"; git rebase --abort 2>&1 | Out-Null; exit $rc }
    $rc = Invoke-Step "git push"
    if ($rc -ne 0) { Write-Log "git push FAILED (exit $rc)"; exit $rc }
    # Build the site only now, from what is on main after the pull, so it never publishes older code.
    $rc = Publish-Site
} else {
    $rc = Invoke-Step "uv run nba site"
    if ($rc -ne 0) { Write-Log "site build FAILED (exit $rc)" }
    Write-Log "no git remote configured; skipping push and site publish (site built locally in docs/)"
}
Write-Log "=== done (exit $rc)"
exit $rc
