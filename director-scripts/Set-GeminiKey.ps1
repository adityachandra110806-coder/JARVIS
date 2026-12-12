# Stores your Gemini API key as a Windows user environment variable (GEMINI_API_KEY).
# Run it in your OWN PowerShell window:  powershell -ExecutionPolicy Bypass -File D:\jarvis-work\scripts\Set-GeminiKey.ps1
# The key is typed hidden, is never printed, and is never written to any file.
$secure = Read-Host 'Paste your Gemini API key (hidden), then press Enter' -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    if ([string]::IsNullOrWhiteSpace($plain)) { Write-Host 'Nothing entered; no change made.'; exit 1 }
    [Environment]::SetEnvironmentVariable('GEMINI_API_KEY', $plain.Trim(), 'User')
    Write-Host ('Saved GEMINI_API_KEY (' + $plain.Trim().Length + ' characters). Restart Claude Code so it can see the key.')
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    Remove-Variable plain -ErrorAction SilentlyContinue
}
