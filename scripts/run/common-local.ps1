$ErrorActionPreference = "Stop"

# Windows PowerShell 5.1 can decode UTF-8 output from hidden native processes
# using the legacy OEM code page. Set the encodings before Node, Maven or
# Python starts so symbols in their output are preserved in local log files.
$script:Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = $script:Utf8NoBom
[Console]::OutputEncoding = $script:Utf8NoBom
$global:OutputEncoding = $script:Utf8NoBom
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

$script:ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$script:RuntimeEnvFile = Join-Path $script:ProjectRoot ".env.phase10.local"
$script:LocalLogDirectory = Join-Path $script:ProjectRoot "logs\local"
$script:LocalRunDirectory = Join-Path $script:ProjectRoot "tmp\local-runtime"

function Import-LocalEnvFile {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [switch]$Optional,
        [string[]]$Names
    )

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        if ($Optional) { return }
        throw "Missing environment file: $Path"
    }

    foreach ($rawLine in Get-Content -LiteralPath $Path) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $parts = $line -split "=", 2
        if ($parts.Count -ne 2) { continue }
        $name = $parts[0].Trim()
        $value = $parts[1].Trim().Trim('"').Trim("'")
        if ($name -match '^[A-Za-z_][A-Za-z0-9_]*$' -and (-not $Names -or $name -in $Names)) {
            [Environment]::SetEnvironmentVariable($name, $value, "Process")
        }
    }
}

function Initialize-LocalServiceEnvironment {
    param([string]$ServiceEnvFile)

    if ($ServiceEnvFile) { Import-LocalEnvFile -Path $ServiceEnvFile -Optional }
    Import-LocalEnvFile -Path $script:RuntimeEnvFile

    # Docker DNS names are not available to processes running on the Windows host.
    $env:REDIS_HOST = "127.0.0.1"
    $env:REDIS_PORT = "6379"
    $env:REDIS_URL = "redis://127.0.0.1:6379"
    $env:RABBITMQ_ADDRESSES = "127.0.0.1:5672"

    $rabbitUser = [Uri]::EscapeDataString($env:RABBITMQ_DEFAULT_USER)
    $rabbitPassword = [Uri]::EscapeDataString($env:RABBITMQ_DEFAULT_PASS)
    $env:RABBITMQ_USERNAME = $env:RABBITMQ_DEFAULT_USER
    $env:RABBITMQ_PASSWORD = $env:RABBITMQ_DEFAULT_PASS
    $env:RABBITMQ_URL = "amqp://${rabbitUser}:${rabbitPassword}@127.0.0.1:5672/"

    $env:CATALOG_API_URL = "http://127.0.0.1:8092"
    $env:CATALOG_API_BASE_URL = "http://127.0.0.1:8092"
    $env:IDENTITY_API_BASE_URL = "http://127.0.0.1:8093"
    $env:SALES_API_BASE_URL = "http://127.0.0.1:8094"
    $env:SEARCH_API_BASE_URL = "http://127.0.0.1:8090"
    $env:BACKEND_API_BASE_URL = "http://127.0.0.1:8085"
    $env:INTERNAL_SERVICE_TOKEN = $env:SEARCH_SERVICE_INTERNAL_TOKEN
    $env:SEARCH_SERVICE_TOKEN = $env:SEARCH_SERVICE_INTERNAL_TOKEN
    $env:CATALOG_SERVICE_TOKEN = $env:CATALOG_INTERNAL_TOKEN

    # Runtime startup never applies schema migrations. Migrations remain an explicit maintenance action.
    $env:CATALOG_FLYWAY_ENABLED = "false"
    $env:IDENTITY_FLYWAY_ENABLED = "false"
    $env:SALES_FLYWAY_ENABLED = "false"

    New-Item -ItemType Directory -Force -Path $script:LocalLogDirectory | Out-Null
    New-Item -ItemType Directory -Force -Path $script:LocalRunDirectory | Out-Null
}

function Test-LocalProcessSlot {
    param([Parameter(Mandatory = $true)][string]$Name)
    $pidFile = Join-Path $script:LocalRunDirectory "$Name.pid"
    if (-not (Test-Path -LiteralPath $pidFile -PathType Leaf)) { return $false }
    $savedPid = Get-Content -LiteralPath $pidFile -ErrorAction SilentlyContinue
    if ($savedPid -and (Get-Process -Id $savedPid -ErrorAction SilentlyContinue)) { return $true }
    Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    return $false
}

function Enter-LocalProcessSlot {
    param([Parameter(Mandatory = $true)][string]$Name)
    if (Test-LocalProcessSlot -Name $Name) { throw "$Name is already running." }
    $pidFile = Join-Path $script:LocalRunDirectory "$Name.pid"
    Set-Content -LiteralPath $pidFile -Value $PID -Encoding ASCII
    return $pidFile
}

function Exit-LocalProcessSlot {
    param([string]$PidFile)
    if ($PidFile) { Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue }
}

function Get-ManagedLocalPidFile {
    param([Parameter(Mandatory = $true)][string]$Name)
    return Join-Path $script:LocalRunDirectory "$Name.managed.pid"
}

function Get-ManagedLocalProcess {
    param([Parameter(Mandatory = $true)][string]$Name)

    $pidFile = Get-ManagedLocalPidFile -Name $Name
    if (-not (Test-Path -LiteralPath $pidFile -PathType Leaf)) { return $null }

    $savedContent = Get-Content -LiteralPath $pidFile -Raw -ErrorAction SilentlyContinue
    $savedPid = $null
    $savedStartTimeUtc = $null
    if ($savedContent -match '^\s*\{') {
        try {
            $metadata = $savedContent | ConvertFrom-Json
            $savedPid = [int]$metadata.pid
            $savedStartTimeUtc = [datetime]$metadata.startTimeUtc
        }
        catch { $savedPid = $null }
    }
    elseif ($savedContent -match '^\s*(\d+)\s*$') {
        $savedPid = [int]$Matches[1]
    }

    if (-not $savedPid) {
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
        return $null
    }

    $process = Get-Process -Id $savedPid -ErrorAction SilentlyContinue
    if (-not $process) {
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
        return $null
    }
    if ($savedStartTimeUtc) {
        # A reused PID can belong to a process we may not inspect (StartTime is $null): not ours.
        if (-not $process.StartTime) {
            Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
            return $null
        }
        $difference = [Math]::Abs(($process.StartTime.ToUniversalTime() - $savedStartTimeUtc.ToUniversalTime()).TotalSeconds)
        if ($difference -gt 2) {
            Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
            return $null
        }
    }
    return $process
}

function Test-ManagedLocalProcess {
    param([Parameter(Mandatory = $true)][string]$Name)
    return $null -ne (Get-ManagedLocalProcess -Name $Name)
}

function Start-ManagedLocalProcess {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$ScriptPath,
        [string[]]$Arguments = @(),
        [switch]$Visible
    )

    New-Item -ItemType Directory -Force -Path $script:LocalRunDirectory | Out-Null
    New-Item -ItemType Directory -Force -Path $script:LocalLogDirectory | Out-Null

    $existing = Get-ManagedLocalProcess -Name $Name
    if ($existing) { return $existing }

    $runner = Join-Path $PSScriptRoot "run-managed-local.ps1"
    $argumentJson = ConvertTo-Json -InputObject @($Arguments) -Compress
    $argumentBase64 = [Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($argumentJson))
    $processArgs = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $runner,
        "-Name", $Name, "-TargetScript", $ScriptPath,
        "-TargetArgumentsBase64", $argumentBase64
    )

    $startArgs = @{
        FilePath = "powershell.exe"
        ArgumentList = $processArgs
        WorkingDirectory = $script:ProjectRoot
        PassThru = $true
    }
    if (-not $Visible) { $startArgs.WindowStyle = "Hidden" }

    $process = Start-Process @startArgs
    $metadata = [ordered]@{
        pid = $process.Id
        startTimeUtc = $process.StartTime.ToUniversalTime().ToString("o")
    }
    $metadata | ConvertTo-Json -Compress |
        Set-Content -LiteralPath (Get-ManagedLocalPidFile -Name $Name) -Encoding UTF8
    return $process
}

function Test-LocalTcpPort {
    param([Parameter(Mandatory = $true)][int]$Port)
    $client = [System.Net.Sockets.TcpClient]::new()
    try {
        $task = $client.ConnectAsync("127.0.0.1", $Port)
        return $task.Wait(1000) -and $client.Connected
    }
    catch { return $false }
    finally { $client.Dispose() }
}

function Assert-LocalPortAvailable {
    param(
        [Parameter(Mandatory = $true)][int]$Port,
        [Parameter(Mandatory = $true)][string]$ServiceName
    )
    if (Test-LocalTcpPort -Port $Port) {
        throw "$ServiceName cannot start because port $Port is already in use."
    }
}

function Get-LocalPython {
    param([string]$PreferredPath)
    if ($PreferredPath -and (Test-Path -LiteralPath $PreferredPath -PathType Leaf)) {
        return (Resolve-Path -LiteralPath $PreferredPath).Path
    }
    $python = Get-Command python -ErrorAction Stop
    return $python.Source
}

function Initialize-LocalJava {
    $pathJavac = Get-Command javac.exe -CommandType Application -ErrorAction SilentlyContinue
    $candidates = @($env:JAVA_HOME, (Join-Path $script:ProjectRoot ".tools\jdk-21"))
    if ($pathJavac) { $candidates += Split-Path -Parent (Split-Path -Parent $pathJavac.Source) }

    foreach ($candidate in $candidates) {
        if ([string]::IsNullOrWhiteSpace($candidate)) { continue }
        $javaHome = $candidate.Trim().Trim('"')
        if (-not $javaHome -or -not (Test-Path -LiteralPath $javaHome -PathType Container)) { continue }
        $release = Join-Path $javaHome "release"
        if ((Test-Path -LiteralPath (Join-Path $javaHome "bin\java.exe") -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $javaHome "bin\javac.exe") -PathType Leaf) -and
            (Test-Path -LiteralPath $release -PathType Leaf)) {
            $version = Select-String -LiteralPath $release -Pattern '^JAVA_VERSION="(\d+)[.+\-"]' | Select-Object -First 1
            if ($version -and [int]$version.Matches[0].Groups[1].Value -ge 21) {
                $env:JAVA_HOME = (Resolve-Path -LiteralPath $javaHome).Path
                return
            }
        }
    }

    throw 'JDK 21 or later is required. Run .\scripts\setup\setup-local-tools.cmd or set JAVA_HOME to a valid JDK directory.'
}

function Invoke-LoggedCommand {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [Parameter(Mandatory = $true)][string]$Executable,
        [string[]]$Arguments = @()
    )

    $logFile = Join-Path $script:LocalLogDirectory "$Name.log"
    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    "[$timestamp] Starting $Name" | Tee-Object -FilePath $logFile | Out-Host
    Push-Location $WorkingDirectory
    $previousErrorActionPreference = $ErrorActionPreference
    try {
        # Uvicorn and Maven write normal INFO lines to stderr. Windows PowerShell 5
        # otherwise promotes those lines to terminating NativeCommandError records.
        $ErrorActionPreference = "Continue"
        & $Executable @Arguments 2>&1 |
            ForEach-Object { $_.ToString() } |
            Tee-Object -FilePath $logFile -Append | Out-Host
        return $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousErrorActionPreference
        Pop-Location
    }
}
