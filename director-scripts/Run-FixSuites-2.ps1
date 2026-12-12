$ErrorActionPreference='Continue'; $L='D:\jarvis-work\logs-2026-11-28'
foreach($w in 'f129','f019','f025','f027','f124','f028','f110'){ $wd="D:\jarvis-work\$w-fix"; $c=git -C $wd log -1 --format=%h
  & D:\jarvis-work\scripts\Invoke-LinuxVerify.ps1 -Repo $wd -Commit $c -Name "$w" -Full *> "$L\$w-linux.log"
  Push-Location "$wd\01-CORE-ENGINE"; $env:TMP="D:\jarvis-work\pytest-tmp\tmp-$w"; $env:TEMP=$env:TMP; New-Item -ItemType Directory -Force $env:TMP | Out-Null
  python -m pytest -q -p no:cacheprovider --basetemp "D:\jarvis-work\pytest-tmp\$w-full" *> "$L\$w-windows-full.log"; Pop-Location
  "$w $c linux: $((Get-Content "$L\$w-linux.log" | Select-String 'passed|failed' | Select-Object -Last 1)) | windows: $((Get-Content "$L\$w-windows-full.log" -Tail 1))" }