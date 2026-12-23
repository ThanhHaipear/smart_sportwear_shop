$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
Set-Location $repoRoot
$python = Join-Path $repoRoot '.tools\python-runtime\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { $python = (Get-Command python -ErrorAction Stop).Source }
foreach ($service in @('catalog','identity','sales')) {
    & (Join-Path $repoRoot 'mvnw.cmd') -q -f "$service-service/pom.xml" -DskipTests compile dependency:build-classpath '-Dmdep.outputFile=target/acceptance-classpath.txt'
    if ($LASTEXITCODE -ne 0) { throw "Cannot prepare $service for checkout regression" }
}
$containerName = 'sportswear-checkout-test-' + [Guid]::NewGuid().ToString('N').Substring(0,12)
$containerId = & docker run -d --rm --name $containerName -e POSTGRES_PASSWORD=acceptance-local-only -e POSTGRES_DB=checkout_regression -p 127.0.0.1:55432:5432 postgres:16-alpine
if ($LASTEXITCODE -ne 0) { throw 'Cannot start the isolated checkout database on port 55432' }
try {
    $ready = $false
    for ($attempt=0; $attempt -lt 30; $attempt++) {
        & docker exec $containerName pg_isready -U postgres -d checkout_regression *> $null
        if ($LASTEXITCODE -eq 0) { $ready=$true; break }
        Start-Sleep -Milliseconds 500
    }
    if (-not $ready) { throw 'Checkout test database did not become ready' }
    & $python (Join-Path $PSScriptRoot 'qa\checkout-regression.py')
    if ($LASTEXITCODE -ne 0) { throw 'Checkout regression failed; see tmp/product-fixes-acceptance/results.json' }
} finally {
    $actualId = & docker inspect --format '{{.Id}}' $containerName
    if ($actualId -eq $containerId) { & docker stop --timeout 5 $containerName | Out-Null }
}
