# Downloads Android platform-tools (adb) for the Dure build and checks it against Google's
# own published checksum list. A file whose SHA-1 is not listed by Google for a Windows
# platform-tools release is rejected.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$root = Split-Path -Parent $PSScriptRoot
$zip  = Join-Path $root 'build-pt.zip'
$dest = Join-Path $root 'build'
Invoke-WebRequest 'https://dl.google.com/android/repository/platform-tools-latest-windows.zip' -OutFile $zip -UseBasicParsing
$xmlFile = Join-Path $root 'build-pt.xml'
Invoke-WebRequest 'https://dl.google.com/android/repository/repository2-3.xml' -OutFile $xmlFile -UseBasicParsing
$repo = New-Object System.Xml.XmlDocument
$repo.Load($xmlFile)
Remove-Item $xmlFile
$sha1 = (Get-FileHash $zip -Algorithm SHA1).Hash.ToLower()
$match = $repo.SelectNodes('//archive') | Where-Object {
    $_.complete.checksum.'#text' -eq $sha1 -and $_.complete.url -like 'platform-tools_*-win.zip' }
if (-not $match) { Remove-Item $zip; throw "adb download ($sha1) is not in Google's published checksum list" }
Write-Host ('  adb verified: ' + @($match)[0].complete.url)
if (Test-Path (Join-Path $dest 'platform-tools')) { Remove-Item -Recurse -Force (Join-Path $dest 'platform-tools') }
New-Item -ItemType Directory -Force $dest | Out-Null
Expand-Archive $zip -DestinationPath $dest -Force
Remove-Item $zip
