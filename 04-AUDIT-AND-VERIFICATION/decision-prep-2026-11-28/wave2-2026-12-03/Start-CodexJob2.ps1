param([Parameter(Mandatory)][string]$Key, [string]$Workdir = 'D:\jarvis-work\wave2-b42e31e', [string]$Sandbox = 'read-only')
# Runs one Codex job (gpt-6.2-sol only) for wave2 2026-12-03. Prompt: <wave2>\<Key>\PROMPT.md. Output: RESULT.md + CLI-RUN.log.
# Run in the background; exit code = codex exit code. Exit 2 if the output shows a credit/quota failure.
$ErrorActionPreference = 'Continue'
$dir = Join-Path 'C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\wave2-2026-12-03' $Key
$prompt = Join-Path $dir 'PROMPT.md'
if (-not (Test-Path $prompt)) { "NO PROMPT $prompt"; exit 1 }
$hold = Get-Content 'C:\Users\DELL\Downloads\jarvis-audit-2026-09-25\followups\CODEX-HOLD-UNTIL.txt' -Raw
if ([datetime]::Parse($hold.Trim()) -gt (Get-Date)) { "CODEX HOLD ACTIVE until $hold"; exit 1 }
$log = Join-Path $dir 'CLI-RUN.log'
"START $(Get-Date -Format s) key=$Key workdir=$Workdir sandbox=$Sandbox" | Out-File -Encoding utf8 $log
Get-Content $prompt -Raw | codex exec --model gpt-6.2-sol --skip-git-repo-check --sandbox $Sandbox -C $Workdir --output-last-message (Join-Path $dir 'RESULT.md') - *>> $log
$rc = $LASTEXITCODE
$tail = Get-Content $log -Tail 40 | Out-String
if ($rc -ne 0 -and $tail -match '(?im)^(ERROR|error:).*(quota|insufficient|usage limit|rate limit|credits)') { "END $(Get-Date -Format s) CREDIT-FAILED rc=$rc" | Out-File -Append -Encoding utf8 $log; "CREDIT-FAILED $Key"; exit 2 }
"END $(Get-Date -Format s) rc=$rc" | Out-File -Append -Encoding utf8 $log
"$Key rc=$rc"; if (Test-Path (Join-Path $dir 'RESULT.md')) { Get-Content (Join-Path $dir 'RESULT.md') -TotalCount 5 }
exit $rc
