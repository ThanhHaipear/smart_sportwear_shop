param(
    [switch]$NoFrontends,
    [switch]$NoAi,
    [switch]$VisibleTerminals,
    [switch]$FollowLogs
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common-local.ps1")

$localLaunchers = @{}

function Start-LocalService {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$ScriptName,
        [string[]]$Arguments = @()
    )
    $scriptPath = Join-Path $PSScriptRoot $ScriptName
    $process = Start-ManagedLocalProcess -Name $Name -ScriptPath $scriptPath -Arguments $Arguments -Visible:$VisibleTerminals
    $localLaunchers[$Name] = $process
    Write-Host "$Name launcher started (PID $($process.Id))." -ForegroundColor DarkGray
}

function Wait-LocalPort {
    param(
        [Parameter(Mandatory = $true)][int]$Port,
        [Parameter(Mandatory = $true)][string]$Name,
        [int]$TimeoutSeconds = 120
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $launcher = $localLaunchers[$Name]
    while ((Get-Date) -lt $deadline) {
        if (Test-LocalTcpPort -Port $Port) {
            Write-Host "$Name is ready on port $Port." -ForegroundColor Green
            return
        }
        if ($launcher -and $launcher.HasExited) {
            throw "$Name launcher exited (code $($launcher.ExitCode)) before port $Port was ready. Check logs/local/$Name.log."
        }
        Start-Sleep -Milliseconds 750
    }
    throw "$Name did not open port $Port within $TimeoutSeconds seconds. Check logs/local/$Name.log."
}

function Start-LocalPaymentTunnel {
    Import-LocalEnvFile -Path $script:RuntimeEnvFile -Names @("SEPAY_WEBHOOK_ENABLED", "NGROK_AUTHTOKEN")
    if ($env:SEPAY_WEBHOOK_ENABLED -ne "true") { return }
    if ([string]::IsNullOrWhiteSpace($env:NGROK_AUTHTOKEN)) {
        Write-Warning "SePay tunnel skipped. Configure NGROK_AUTHTOKEN in .env.phase10.local and rerun this command."
        return
    }

    $name = "sepay-tunnel"
    if (-not (Test-ManagedLocalProcess -Name $name)) {
        if (Test-LocalTcpPort -Port 18083) {
            Write-Warning "SePay tunnel was not started by this launcher because port 18083 is already in use."
            return
        }
        Start-LocalService -Name $name -ScriptName "start-sepay-tunnel.ps1"
    }

    $tunnel = Get-ManagedLocalProcess -Name $name
    $logPath = Join-Path $script:LocalLogDirectory "$name.log"
    $deadline = (Get-Date).AddSeconds(30)
    while ($tunnel -and -not $tunnel.HasExited -and (Get-Date) -lt $deadline) {
        $log = Get-Item -LiteralPath $logPath -ErrorAction SilentlyContinue
        if ($log -and $log.LastWriteTimeUtc -ge $tunnel.StartTime.ToUniversalTime()) {
            $endpoint = Get-Content -LiteralPath $logPath -Tail 8 -ErrorAction SilentlyContinue |
                Where-Object { $_ -match '^SePay webhook: https://\S+$' } |
                Select-Object -Last 1
            if ($endpoint) {
                Write-Host $endpoint -ForegroundColor Cyan
                return
            }
        }
        Start-Sleep -Milliseconds 500
    }
    Write-Warning "SePay tunnel readiness was not confirmed. Check logs/local/$name.log."
}

& (Join-Path $PSScriptRoot "start-infrastructure.ps1")

if (-not (Test-LocalTcpPort -Port 8092)) { Start-LocalService -Name "catalog-service" -ScriptName "start-catalog-service.ps1" }
if (-not (Test-LocalTcpPort -Port 8093)) { Start-LocalService -Name "identity-service" -ScriptName "start-identity-service.ps1" }
Wait-LocalPort -Port 8092 -Name "catalog-service"
Wait-LocalPort -Port 8093 -Name "identity-service"

if (-not (Test-LocalTcpPort -Port 8094)) { Start-LocalService -Name "sales-service" -ScriptName "start-sales-service.ps1" }
Wait-LocalPort -Port 8094 -Name "sales-service"

if (-not $NoAi) {
    if (-not (Test-LocalTcpPort -Port 8090)) { Start-LocalService -Name "search-service" -ScriptName "start-search-service.ps1" }
    if (-not (Test-LocalTcpPort -Port 8091)) { Start-LocalService -Name "recommendation-service" -ScriptName "start-recommendation-service.ps1" }
    Wait-LocalPort -Port 8090 -Name "search-service"
    Wait-LocalPort -Port 8091 -Name "recommendation-service"

    if (-not (Test-LocalProcessSlot -Name "search-worker")) {
        Start-LocalService -Name "search-worker" -ScriptName "start-search-service.ps1" -Arguments @("-Mode", "worker")
    }
    if (-not (Test-LocalProcessSlot -Name "recommendation-worker")) {
        Start-LocalService -Name "recommendation-worker" -ScriptName "start-recommendation-service.ps1" -Arguments @("-Mode", "worker")
    }

    if (-not (Test-LocalTcpPort -Port 8002)) { Start-LocalService -Name "chatbot-service" -ScriptName "start-chatbot-service.ps1" }
    Wait-LocalPort -Port 8002 -Name "chatbot-service"
}

if (-not (Test-LocalTcpPort -Port 8085)) { Start-LocalService -Name "gateway" -ScriptName "start-gateway.ps1" }
Wait-LocalPort -Port 8085 -Name "gateway"

if (-not $NoFrontends) {
    if (-not (Test-LocalTcpPort -Port 3000)) { Start-LocalService -Name "storefront" -ScriptName "start-storefront.ps1" }
    if (-not (Test-LocalTcpPort -Port 3001)) { Start-LocalService -Name "admin" -ScriptName "start-admin.ps1" }
    Wait-LocalPort -Port 3000 -Name "storefront" -TimeoutSeconds 180
    Wait-LocalPort -Port 3001 -Name "admin" -TimeoutSeconds 180
}

Write-Host ""
Write-Host "Local microservice runtime started successfully." -ForegroundColor Green
if ($NoAi) { Write-Host "AI services: disabled (Search, Recommendation, Chatbot and AI workers)." -ForegroundColor Yellow }
Write-Host "Gateway:    http://localhost:8085" -ForegroundColor Cyan
Write-Host "Storefront: http://localhost:3000" -ForegroundColor Cyan
Write-Host "Admin:      http://localhost:3001" -ForegroundColor Cyan
Write-Host "Logs:       .\logs\local" -ForegroundColor Cyan
Write-Host "Status:     .\scripts\run\status-local.cmd" -ForegroundColor Cyan
Write-Host "Stop:       .\scripts\run\stop-all-local.cmd" -ForegroundColor Cyan

Start-LocalPaymentTunnel

if ($FollowLogs) {
    & (Join-Path $PSScriptRoot "show-local-logs.ps1") -Service "active"
}
