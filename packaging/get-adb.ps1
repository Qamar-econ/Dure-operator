# Downloads Android platform-tools (adb) for the Dure build and checks its fingerprint.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$url  = 'https://dl.google.com/android/repository/platform-tools_r37.0.2-win.zip'
$want = '6d93a5e63bc1654b70b7b94bec5c6ab46db113df0265beb314055dd253772b58'   # matches Google's published sha1 d7ee482b...
$root = Split-Path -Parent $PSScriptRoot
$zip  = Join-Path $root 'build-pt.zip'
$dest = Join-Path $root 'build'
Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
$got = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
if ($got -ne $want) { Remove-Item $zip; throw "adb download does not match its fingerprint ($got)" }
if (Test-Path (Join-Path $dest 'platform-tools')) { Remove-Item -Recurse -Force (Join-Path $dest 'platform-tools') }
Expand-Archive $zip -DestinationPath $dest -Force
Remove-Item $zip
Write-Host '  adb verified.'
