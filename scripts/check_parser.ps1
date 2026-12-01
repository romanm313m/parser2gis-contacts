# Проверка работоспособности Parser2GIS Contacts.
#
# Показывает состояние Backend, туннеля и окружения.
# Код возврата: 0 — всё работает, 1 — есть проблема.
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check_parser.ps1

. (Join-Path $PSScriptRoot 'p2g_common.ps1')

$problems = 0

Write-Host ''
Write-Host '  Parser2GIS Contacts — проверка' -ForegroundColor Cyan
Write-Host '  ===============================' -ForegroundColor Cyan

# --- Backend ------------------------------------------------------------

Write-Step 'Backend'
$backend = Get-LiveProcess 'backend'
if ($backend) {
    Write-Ok "Процесс запущен (PID $($backend.Id))"
} else {
    Write-Err 'Процесс Backend не запущен'
    $problems++
}

if (Test-HealthUrl -Url $BackendUrl) {
    Write-Ok "Отвечает $BackendUrl/health"
    try {
        $body = Invoke-RestMethod -Uri "$BackendUrl/health" -TimeoutSec 5
        Write-Info ("Ответ: status={0}, transport={1}, version={2}" -f `
            $body.status, $body.transport, $body.version)
    } catch {
        Write-Info "Ответ получен, но не разобран: $($_.Exception.Message)"
    }
} else {
    Write-Err "Нет ответа на $BackendUrl/health"
    $problems++
}

# --- Туннель ------------------------------------------------------------

Write-Step 'Публичный туннель'
$tunnel = Get-LiveProcess 'tunnel'
if ($tunnel) {
    Write-Ok "Процесс запущен (PID $($tunnel.Id))"
} else {
    Write-Err 'Процесс cloudflared не запущен'
    $problems++
}

$tunnelUrl = $null
$urlFile = Get-TunnelUrlFile
if (Test-Path $urlFile) {
    $tunnelUrl = (Get-Content $urlFile -Raw).Trim()
}

$providerFile = Get-TunnelProviderFile
$provider = ''
if (Test-Path $providerFile) { $provider = (Get-Content $providerFile -Raw).Trim() }

if (-not $tunnelUrl) {
    foreach ($name in @('tunnel', 'tunnel-err', 'ssh-localhost-run', 'ssh-serveo')) {
        $logPath = Get-LogFilePath $name
        if (-not (Test-Path $logPath)) { continue }
        $text = Get-Content -Path $logPath -Raw -ErrorAction SilentlyContinue
        if (-not $text) { continue }
        $match = [regex]::Match($text, 'https://[a-zA-Z0-9\-]+\.trycloudflare\.com')
        if ($match.Success) { $tunnelUrl = $match.Value; break }
        $match = [regex]::Match($text, 'https://[a-zA-Z0-9\-]+\.app\.lhr\.life')
        if ($match.Success) { $tunnelUrl = $match.Value; break }
        $match = [regex]::Match($text, 'https://[a-zA-Z0-9\-]+\.serveousercontent\.com')
        if ($match.Success) { $tunnelUrl = $match.Value; break }
    }
}

if ($tunnelUrl) {
    $label = if ($provider) { " ($provider)" } else { '' }
    Write-Ok "Адрес$label : $tunnelUrl"
    if (Test-HealthUrl -Url $tunnelUrl) {
        Write-Ok "Через туннель отвечает $tunnelUrl/health"
    } else {
        Write-Err "Через туннель $tunnelUrl Backend не отвечает"
        $problems++
    }
} else {
    Write-Err 'Адрес туннеля не найден'
    $problems++
}

# --- Сторож туннеля -----------------------------------------------------

Write-Step 'Сторож туннеля'
$watchdog = Get-LiveProcess 'watchdog'
if ($watchdog) {
    Write-Ok "Сторож запущен (PID $($watchdog.Id)) — туннель восстанавливается сам"
} else {
    Write-Warn 'Сторож не запущен. Включите его: scripts\START_PARSER.bat -Watch'
}

# --- Окружение ----------------------------------------------------------

Write-Step 'Окружение'

$python = Find-PythonExe
if ($python) {
    $version = & $python -c "import sys;print('%d.%d.%d' % sys.version_info[:3])"
    Write-Ok "Python $version"
} else {
    Write-Err 'Python не найден'
    $problems++
}

$chrome = Find-ChromePath
if ($chrome) {
    Write-Ok "Chrome $((Get-Item $chrome).VersionInfo.ProductVersion)"
} else {
    Write-Err 'Chrome не найден'
    $problems++
}

$cloudflared = Find-CloudflaredPath
if ($cloudflared) {
    Write-Ok "cloudflared: $cloudflared"
} else {
    Write-Err 'cloudflared не найден'
    $problems++
}

# --- Итог ---------------------------------------------------------------

Write-Host ''
if ($problems -eq 0) {
    Write-Host '  Всё работает.' -ForegroundColor Green
} else {
    Write-Host "  Проблем: $problems. Запустите START_PARSER.bat." -ForegroundColor Red
}
Write-Host ''

exit $problems
