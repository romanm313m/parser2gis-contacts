# Robust Railway login + deploy for a headless / locked workstation.
#
# Why this exists:
#   * The local desktop is locked, so the operator cannot click the browser.
#   * A Railway device code lives ~5 minutes, so a single fixed code is a race.
#   * The operator approves the code from another device (phone / laptop).
#
# This script therefore:
#   1. keeps asking Railway for a fresh device code until one is approved,
#      publishing the currently live code to $CodeFile every time it rotates;
#   2. as soon as the CLI is authenticated, uploads and deploys the project;
#   3. waits for the deployment to succeed and prints the public domain.
#
# Usage:  powershell -ExecutionPolicy Bypass -File deploy\deploy_railway.ps1
#
# NOTE: ASCII-only on purpose, so Windows PowerShell 5.1 reads it correctly
# regardless of the system code page.

$ErrorActionPreference = 'Continue'
Set-Location C:\parser2gis

$CodeFile = 'C:\Users\frm\railway_code.txt'
$LogDir   = 'C:\Users\frm\railway_logs'
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

function Get-RailwayUser {
    $out = railway whoami 2>&1 | Out-String
    if ($out -match 'Unauthorized') { return $null }
    if ($out -match 'error|Error') { return $null }
    return $out.Trim()
}

function Publish-Code($code, $url) {
    $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
    @(
        "CODE=$code"
        "URL=$url"
        "UPDATED=$stamp"
    ) | Out-File -FilePath $CodeFile -Encoding ascii
}

Write-Output '=== Phase 1: Railway login (rotating device codes) ==='

$loggedIn = $false
for ($attempt = 1; $attempt -le 60; $attempt++) {
    $existing = Get-RailwayUser
    if ($existing) {
        Write-Output "ALREADY_SIGNED_IN $existing"
        $loggedIn = $true
        break
    }

    $log = Join-Path $LogDir ("login_{0}.log" -f $attempt)
    $proc = Start-Process -FilePath 'railway' `
        -ArgumentList 'login', '--browserless' `
        -RedirectStandardOutput $log `
        -RedirectStandardError "$log.err" `
        -NoNewWindow -PassThru

    # Wait for the code to be printed.
    $code = $null
    $url = $null
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 2
        $text = Get-Content $log -Raw -ErrorAction SilentlyContinue
        if (-not $text) { $text = Get-Content "$log.err" -Raw -ErrorAction SilentlyContinue }
        if ($text) {
            if ($text -match 'user_code=([A-Z0-9\-]+)') { $code = $Matches[1] }
            if ($text -match '(https://railway\.com/activate\?user_code=[A-Z0-9\-]+)') { $url = $Matches[1] }
            if ($code -and $url) { break }
        }
        if ($proc.HasExited) { break }
    }

    if (-not $code) {
        Write-Output "ATTEMPT $attempt FAILED_TO_PRINT_CODE"
        if (-not $proc.HasExited) { $proc.Kill() }
        Start-Sleep -Seconds 5
        continue
    }

    Publish-Code $code $url
    Write-Output "ATTEMPT $attempt CODE $code URL $url"

    # Wait for approval (code dies after ~5 min) or for the process to end.
    for ($i = 0; $i -lt 80; $i++) {
        Start-Sleep -Seconds 5
        $user = Get-RailwayUser
        if ($user) {
            Write-Output "SIGNED_IN $user"
            $loggedIn = $true
            if (-not $proc.HasExited) { $proc.Kill() }
            break
        }
        if ($proc.HasExited) {
            Write-Output "ATTEMPT $attempt EXPIRED"
            break
        }
    }

    if ($loggedIn) { break }
}

if (-not $loggedIn) {
    Write-Output 'LOGIN_NOT_COMPLETED'
    exit 1
}

Write-Output ''
Write-Output '=== Phase 2: deploy ==='
$deployLog = Join-Path $LogDir 'deploy.log'
railway up -y --detach --json 2>&1 | Tee-Object -FilePath $deployLog
$deployExit = $LASTEXITCODE
Write-Output "DEPLOY_EXIT $deployExit"

if ($deployExit -ne 0) {
    Write-Output '--- retry without --detach/--json ---'
    railway up -y 2>&1 | Tee-Object -FilePath "$deployLog.retry"
    Write-Output "DEPLOY_EXIT_RETRY $LASTEXITCODE"
}

Write-Output ''
Write-Output '=== Phase 3: wait for deployment ==='
$ready = $false
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 10
    $st = railway status --json 2>&1 | Out-String
    Write-Output "STATUS $st"
    if ($st -match '"status"\s*:\s*"SUCCESS"') { $ready = $true; break }
    if ($st -match '"status"\s*:\s*"FAILED"') { Write-Output 'DEPLOYMENT_FAILED'; break }
}

Write-Output ''
Write-Output '=== Phase 4: public domain ==='
$domainLog = Join-Path $LogDir 'domain.log'
railway domain --json 2>&1 | Tee-Object -FilePath $domainLog
Write-Output "DOMAIN_EXIT $LASTEXITCODE"

Write-Output ''
Write-Output '=== Final status ==='
railway status 2>&1 | Out-String
Write-Output ''
Write-Output "READY $ready"
