# Keeps a live Railway device code available on a locked workstation.
#
# A Railway device code is valid for about 5 minutes, so a single code is a
# race against the clock. This rotator publishes the currently live code to
# $CodeFile and refreshes it automatically, then exits as soon as the CLI is
# authenticated (the deploy watcher takes over from there).
#
# Usage:  powershell -ExecutionPolicy Bypass -File deploy\rotate_login.ps1
#
# NOTE: ASCII-only on purpose (Windows PowerShell 5.1 code page safety).

$ErrorActionPreference = 'Continue'

$Cli      = 'C:\Users\frm\AppData\Roaming\npm\node_modules\@railway\cli\bin\railway.js'
$LogDir   = 'C:\Users\frm\railway_logs'
$CodeFile = 'C:\Users\frm\railway_code.txt'

if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

function Get-RailwayUser {
    $out = railway whoami 2>&1 | Out-String
    if ($out -match 'Unauthorized') { return $null }
    return $out.Trim()
}

for ($attempt = 1; $attempt -le 80; $attempt++) {
    $existing = Get-RailwayUser
    if ($existing) {
        Write-Output "AUTH_OK $existing"
        exit 0
    }

    $log = Join-Path $LogDir ("rot_{0}.log" -f $attempt)
    $proc = Start-Process -FilePath 'node' `
        -ArgumentList $Cli, 'login', '--browserless' `
        -RedirectStandardOutput $log `
        -RedirectStandardError "$log.err" `
        -NoNewWindow -PassThru

    $code = $null
    $url  = $null
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 2
        $text = Get-Content $log -Raw -ErrorAction SilentlyContinue
        if ($text) {
            if ($text -match 'user_code=([A-Z0-9\-]+)') { $code = $Matches[1] }
            if ($text -match '(https://railway\.com/activate\?user_code=[A-Z0-9\-]+)') { $url = $Matches[1] }
            if ($code -and $url) { break }
        }
        if ($proc.HasExited) { break }
    }

    if ($code) {
        $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        @("CODE=$code", "URL=$url", "UPDATED=$stamp") | Out-File -FilePath $CodeFile -Encoding ascii
        Write-Output "CODE $code $url $stamp"
    } else {
        Write-Output "ATTEMPT $attempt NO_CODE"
    }

    # Wait for the approval (or for the code to die).
    while (-not $proc.HasExited) {
        Start-Sleep -Seconds 5
        $user = Get-RailwayUser
        if ($user) {
            Write-Output "AUTH_OK $user"
            exit 0
        }
    }

    Write-Output "ATTEMPT $attempt EXPIRED"
    Start-Sleep -Seconds 3
}

Write-Output 'ROTATOR_FINISHED'
exit 1
