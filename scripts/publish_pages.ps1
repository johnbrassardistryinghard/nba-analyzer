# Publish docs/ to the gh-pages branch as ONE commit (force-push), so site history never bloats the repo.
# Requires a git remote named origin. GitHub repo settings → Pages → "Deploy from a branch" → gh-pages / root.
param([string]$Message = "site $(Get-Date -Format 'yyyy-MM-dd HH:mm')")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (-not (git remote)) { Write-Output "no git remote; skipping publish"; exit 0 }
if (-not (Test-Path "docs/index.html")) { Write-Output "docs/ not built"; exit 1 }
$wt = Join-Path $root ".pages"
if (Test-Path $wt) { git worktree remove --force $wt 2>$null; Remove-Item -Recurse -Force $wt -ErrorAction SilentlyContinue }
git worktree prune
git worktree add --detach $wt 2>&1 | Out-Null
Push-Location $wt
git checkout --orphan gh-pages-tmp 2>&1 | Out-Null
git rm -rf . -q 2>&1 | Out-Null
Copy-Item -Recurse -Force (Join-Path $root "docs\*") .
New-Item -ItemType File -Force ".nojekyll" | Out-Null
git add -A
git commit -q -m $Message
git push -f origin gh-pages-tmp:gh-pages 2>&1
$rc = $LASTEXITCODE
Pop-Location
git worktree remove --force $wt
git branch -D gh-pages-tmp 2>&1 | Out-Null
exit $rc
