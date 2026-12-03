. (Join-Path $PSScriptRoot "common-local.ps1")
$scriptFile = Join-Path $script:ProjectRoot "scripts\sepay-ngrok-tunnel.js"
$sdkEntry = Join-Path $script:ProjectRoot ".tools\ngrok-sdk\node_modules\@ngrok\ngrok\index.js"
$node = Join-Path $script:ProjectRoot ".tools\node-v24.14.1-win-x64\node.exe"

if (-not (Test-Path -LiteralPath $scriptFile -PathType Leaf)) { throw "Missing $scriptFile" }
if (-not (Test-Path -LiteralPath $sdkEntry -PathType Leaf)) {
    throw "Ngrok SDK is missing. Run: npm install --prefix .tools\ngrok-sdk @ngrok/ngrok@1.7.0"
}

Import-LocalEnvFile -Path $script:RuntimeEnvFile -Names @("NGROK_AUTHTOKEN", "NGROK_DOMAIN", "SEPAY_WEBHOOK_SECRET")

if ([string]::IsNullOrWhiteSpace($env:NGROK_AUTHTOKEN)) {
    throw "NGROK_AUTHTOKEN is not configured."
}
if ([string]::IsNullOrWhiteSpace($env:SEPAY_WEBHOOK_SECRET) -or $env:SEPAY_WEBHOOK_SECRET -eq "change-me") {
    throw "Configure SEPAY_WEBHOOK_SECRET before exposing the payment webhook."
}

if (-not (Test-LocalTcpPort -Port 8085)) {
    throw "Gateway is not running on port 8085. Start it before the SePay tunnel."
}
if (Test-LocalTcpPort -Port 18083) {
    throw "Port 18083 is already in use. Stop the existing SePay tunnel before starting another one."
}

if (-not (Test-Path -LiteralPath $node -PathType Leaf)) {
    $node = (Get-Command node.exe).Source
}
New-Item -ItemType Directory -Force -Path $script:LocalLogDirectory | Out-Null
$code = Invoke-LoggedCommand -Name "sepay-tunnel" -WorkingDirectory $script:ProjectRoot -Executable $node -Arguments @($scriptFile)
exit $code
