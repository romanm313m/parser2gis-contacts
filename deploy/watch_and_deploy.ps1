# Waits until the Railway CLI is authenticated, then deploys the project,
# waits for the deployment to succeed and creates the public domain.
#
# Run it in the background right after `railway login --browserless`:
#   powershell -ExecutionPolicy Bypass -File deploy\watch_and_deploy.ps1
#
# NOTE: ASCII-only on purpose (Windows PowerShell 5.1 code page safety).

$ErrorActionPreference = 'Continue'
Set-Location C:\parser2gis

$LogDir = 'C:\Users\frm\railway_logs'
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

$StatusFile = 'C:\Users\frm\railway_status.txt'
function Set-Status($line) {
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    "$stamp $line" | Out-File -FilePath $StatusFile -Encoding ascii -Append
}
Set-Status 'WATCHER_STARTED'

Write-Output '=== Phase 1: wait for authentication ==='
$authed = $false
for ($i = 0; $i -lt 700; $i++) {
    Start-Sleep -Seconds 5
    $who = railway whoami 2>&1 | Out-String
    if ($who -notmatch 'Unauthorized') {
        Write-Output "AUTH_OK $who"
        Set-Status "AUTH_OK $who"
        $authed = $true
        break
    }
}

if (-not $authed) {
    Write-Output 'AUTH_TIMEOUT'
    Set-Status 'AUTH_TIMEOUT'
    exit 1
}

Write-Output ''
Write-Output '=== Phase 2: deploy ==='
Set-Status 'DEPLOY_STARTED'
$deployLog = Join-Path $LogDir 'deploy.log'
railway up -y --detach --json 2>&1 | Tee-Object -FilePath $deployLog
$deployExit = $LASTEXITCODE
Write-Output "DEPLOY_EXIT $deployExit"
Set-Status "DEPLOY_EXIT $deployExit"

if ($deployExit -ne 0) {
    Write-Output '--- retry with full output ---'
    railway up -y 2>&1 | Tee-Object -FilePath "$deployLog.retry"
    Write-Output "DEPLOY_EXIT_RETRY $LASTEXITCODE"
    Set-Status "DEPLOY_EXIT_RETRY $LASTEXITCODE"
}

Write-Output ''
Write-Output '=== Phase 3: wait for deployment status ==='
$ready = $false
for ($i = 0; $i -lt 90; $i++) {
    Start-Sleep -Seconds 10
    $st = railway status --json 2>&1 | Out-String
    Write-Output "STATUS $st"
    Set-Status "STATUS $st"
    if ($st -match '"status"\s*:\s*"SUCCESS"') { $ready = $true; Set-Status 'DEPLOY_SUCCESS'; break }
    if ($st -match '"status"\s*:\s*"FAILED"') { Write-Output 'DEPLOYMENT_FAILED'; Set-Status 'DEPLOYMENT_FAILED'; break }
}

Write-Output ''
Write-Output '=== Phase 4: public domain ==='
Set-Status 'DOMAIN_STARTED'
$domainLog = Join-Path $LogDir 'domain.log'
railway domain --json 2>&1 | Tee-Object -FilePath $domainLog
Write-Output "DOMAIN_EXIT $LASTEXITCODE"
Set-Status "DOMAIN_EXIT $LASTEXITCODE"

Write-Output ''
Write-Output '=== Final status ==='
railway status 2>&1 | Out-String
Set-Status "READY $ready"
Set-Status 'WATCHER_FINISHED'
