# Publish docs/ to the gh-pages branch as ONE commit (force-push), so site history never bloats the repo.
# Requires a git remote named origin. GitHub repo settings → Pages → "Deploy from a branch" → gh-pages / root.
# Note: ErrorActionPreference stays "Continue" — under Windows PowerShell 5.1, "Stop" turns git's normal
# stderr progress output into terminating errors. Failures are detected from $LASTEXITCODE instead.
param([string]$Message = "site $(Get-Date -Format 'yyyy-MM-dd HH:mm')")
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (git remote)) { Write-Output "no git remote; skipping publish"; exit 0 }
if (-not (Test-Path "docs/index.html")) { Write-Output "docs/ not built"; exit 1 }
# gh-pages is replaced wholesale, so never push a broken build (src/nba/site/validate.py).
$env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
& uv run nba site-check
if ($LASTEXITCODE -ne 0) { Write-Output "site check FAILED (exit $LASTEXITCODE); gh-pages left as it is"; exit 1 }

function Invoke-Git([string[]]$GitArgs) {
    $out = & git @GitArgs 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { throw "git $($GitArgs -join ' ') failed (exit $LASTEXITCODE): $($out -join ' | ')" }
    return $out
}

$wt = Join-Path $root ".pages"
function Remove-Worktree {
    git worktree remove --force $wt 2>&1 | Out-Null
    if (Test-Path $wt) { Remove-Item -Recurse -Force $wt -ErrorAction SilentlyContinue }
    git worktree prune 2>&1 | Out-Null
    git branch -D gh-pages-tmp 2>&1 | Out-Null
}

$rc = 0
Remove-Worktree
try {
    Invoke-Git @("worktree", "add", "--detach", $wt) | Out-Null
    Push-Location $wt
    try {
        Invoke-Git @("checkout", "--orphan", "gh-pages-tmp") | Out-Null
        Invoke-Git @("rm", "-rf", "-q", ".") | Out-Null
        Copy-Item -Recurse -Force (Join-Path $root "docs\*") .
        # Branch previews (.github/workflows/preview.yml) live in gh-pages' preview/ folder: carry them over.
        & git fetch -q origin gh-pages 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) {
            & git cat-file -e "FETCH_HEAD:preview" 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) { Invoke-Git @("checkout", "FETCH_HEAD", "--", "preview") | Out-Null }
        }
        New-Item -ItemType File -Force ".nojekyll" | Out-Null
        Invoke-Git @("add", "-A") | Out-Null
        Invoke-Git @("commit", "-q", "-m", $Message) | Out-Null
        Invoke-Git @("push", "-f", "origin", "gh-pages-tmp:gh-pages") | Write-Output
        Write-Output "published docs/ to gh-pages"
    } finally {
        Pop-Location
    }
} catch {
    Write-Output "publish FAILED: $_"
    $rc = 1
} finally {
    Remove-Worktree
}
exit $rc
