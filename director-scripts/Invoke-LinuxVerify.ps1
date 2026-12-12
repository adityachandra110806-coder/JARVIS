# Invoke-LinuxVerify.ps1 (Claude, 2026-11-28) - run pytest for one commit inside WSL Ubuntu-24.04.
# git archive on Windows -> tar on D: -> extract under ~/lv-<Name> in WSL -> ~/jv_venv/bin/python -m pytest.
# Usage: -Repo <worktree> -Commit <sha> -Name <label> [-Focused 'tests/a.py tests/b.py'] [-Repeat 1] [-Full]
param(
  [Parameter(Mandatory)][string]$Repo,
  [Parameter(Mandatory)][string]$Commit,
  [Parameter(Mandatory)][string]$Name,
  [string]$Focused = '',
  [int]$Repeat = 1,
  [switch]$Full
)
$ErrorActionPreference = 'Stop'
$arch = 'D:\jarvis-work\archives'; New-Item -ItemType Directory -Force $arch | Out-Null
$logs = 'D:\jarvis-work\logs-2026-11-28'; New-Item -ItemType Directory -Force $logs | Out-Null
$tar = Join-Path $arch "$Name.tar"
git -C $Repo archive --format=tar -o $tar $Commit
if ($LASTEXITCODE) { throw "git archive failed" }
$wslTar = '/mnt/d/jarvis-work/archives/' + "$Name.tar"
$dir = "~/lv-$Name"
$script = @"
set -u
rm -rf $dir && mkdir -p $dir && tar -xf $wslTar -C $dir
cd $dir/01-CORE-ENGINE
echo "COMMIT $Commit"
for i in `$(seq 1 $Repeat); do
  if [ -n "$Focused" ]; then echo "--- focused run `$i"; ~/jv_venv/bin/python -m pytest -q -p no:cacheprovider $Focused 2>&1 | tail -n 3; fi
done
if [ "$($Full.IsPresent)" = "True" ]; then echo "--- full"; ~/jv_venv/bin/python -m pytest -q -p no:cacheprovider 2>&1 | tail -n 5; fi
"@
$log = Join-Path $logs "linux-$Name.log"
$sh = Join-Path $arch "$Name.sh"
[IO.File]::WriteAllText($sh, ($script -replace "`r", ''), (New-Object System.Text.UTF8Encoding($false)))
$ErrorActionPreference = 'Continue'
wsl -d Ubuntu-24.04 -- bash "/mnt/d/jarvis-work/archives/$Name.sh" *> $log
Get-Content $log
