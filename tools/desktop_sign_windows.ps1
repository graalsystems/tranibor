# Authenticode signature of one file, called by Tauri's `signCommand` (tools/desktop_release.py, S89-50).
# The certificate and its password come from the environment of the build step and are written nowhere else:
# the .pfx lives in the runner's temporary directory for the length of the build.
param([Parameter(Mandatory = $true)][string]$File)
$ErrorActionPreference = "Stop"
$pfx = Join-Path $env:RUNNER_TEMP "desktop-certificate.pfx"
if (-not (Test-Path $pfx)) {
  [IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String($env:WINDOWS_CERTIFICATE_PFX_BASE64))
}
$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" | Sort-Object FullName | Select-Object -Last 1
& $signtool.FullName sign /f $pfx /p $env:WINDOWS_CERTIFICATE_PASSWORD /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $File
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $signtool.FullName verify /pa $File
exit $LASTEXITCODE
