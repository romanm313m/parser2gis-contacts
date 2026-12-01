# Запуск Parser2GIS Contacts: локальный Backend + Cloudflare Quick Tunnel.
#
# Порядок:
#   1. проверка Python и зависимостей;
#   2. проверка Chromium;
#   3. проверка cloudflared (при необходимости — скачивание);
#   4. запуск Backend на 127.0.0.1:8000;
#   5. ожидание успешного /health;
#   6. запуск Quick Tunnel и получение HTTPS-адреса;
#   7. проверка /health через туннель;
#   8. вывод ссылки и инструкции для сотрудников.
#
# Запуск:
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start_parser.ps1

param(
    [switch]$KeepTunnel,
    [switch]$SkipDepsCheck,
    [int]$HealthTimeout = 90,
    [int]$TunnelTimeout = 120
)

. (Join-Path $PSScriptRoot 'p2g_common.ps1')

Initialize-RuntimeDir | Out-Null

Write-Host ''
Write-Host '  Parser2GIS Contacts — запуск локального Backend' -ForegroundColor Cyan
Write-Host '  ================================================' -ForegroundColor Cyan

# --- 1. Python и зависимости ------------------------------------------

Write-Step '1/8. Python'

$systemPython = Find-PythonExe
if (-not $systemPython) {
    throw ("Python $RequiredPython не найден. Установите Python 3.12 с python.org " +
           'и отметьте «Add Python to PATH», затем запустите скрипт заново.')
}

$pythonVersion = & $systemPython -c "import sys;print('%d.%d.%d' % sys.version_info[:3])"
Write-Ok "Python: $pythonVersion  ($systemPython)"

if ($SkipDepsCheck) {
    $venvPython = Join-Path $VenvDir 'Scripts\python.exe'
    if (-not (Test-Path $venvPython)) { $venvPython = $systemPython }
} else {
    $venvPython = Initialize-Environment -PythonExe $systemPython
}

# --- 2. Chromium --------------------------------------------------------

Write-Step '2/8. Chromium'

$chrome = Find-ChromePath
if (-not $chrome) {
    throw ('Google Chrome или Chromium не найден. Установите Chrome — без него ' +
           'транспорт «Браузер» работать не будет.')
}
$chromeVersion = (Get-Item $chrome).VersionInfo.ProductVersion
Write-Ok "Chrome $chromeVersion  ($chrome)"

# --- 3. cloudflared -----------------------------------------------------

Write-Step '3/8. Cloudflare Tunnel'

$cloudflared = Find-CloudflaredPath
if (-not $cloudflared) {
    Write-Warn 'cloudflared не найден — скачиваем официальный бинарник (≈40 МБ)'
    $cloudflared = Install-Cloudflared
}
Write-Ok "cloudflared: $cloudflared"

# --- 4. Запуск Backend --------------------------------------------------

Write-Step '4/8. Backend'

$backend = Get-LiveProcess 'backend'
if ($backend) {
    Write-Ok "Backend уже запущен (PID $($backend.Id)) — используем его"
    $backendStarted = $false
} else {
    $env:HOST = $BackendHost
    $env:PORT = "$BackendPort"

    $outLog = Get-LogFilePath 'backend'
    $errLog = Get-LogFilePath 'backend-err'
    $backend = Start-Process -FilePath $venvPython `
        -ArgumentList 'backend\wsgi.py' `
        -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput $outLog `
        -RedirectStandardError $errLog `
        -WindowStyle Hidden `
        -PassThru

    Save-Pid 'backend' $backend.Id
    Write-Ok "Backend запущен (PID $($backend.Id)), журнал: $outLog"
    $backendStarted = $true
}

# --- 5. Ожидание /health ------------------------------------------------

Write-Step '5/8. Проверка /health'

$healthy = Wait-ForHealth -TimeoutSeconds $HealthTimeout
if (-not $healthy) {
    Write-Err "Backend не отвечает на $BackendUrl/health"
    Write-Info "Журнал: $(Get-LogFilePath 'backend-err')"
    if (Test-Path (Get-LogFilePath 'backend-err')) {
        Get-Content (Get-LogFilePath 'backend-err') -Tail 30 | ForEach-Object { Write-Info $_ }
    }
    throw 'Backend не запустился корректно.'
}
Write-Ok "Backend отвечает: $BackendUrl/health"

# --- 6. Quick Tunnel ----------------------------------------------------

Write-Step '6/8. Cloudflare Quick Tunnel'

if ($KeepTunnel) {
    $existing = Get-LiveProcess 'tunnel'
    if ($existing) {
        Write-Ok "Туннель уже запущен (PID $($existing.Id)) — не перезапускаем"
    }
}

$existingTunnel = Get-LiveProcess 'tunnel'
if ($existingTunnel -and -not $KeepTunnel) {
    Write-Info 'Перезапускаем туннель (адрес изменится)'
    Stop-ProcessByName 'tunnel' | Out-Null
    $existingTunnel = $null
}

if (-not $existingTunnel) {
    $tunnelOut = Get-LogFilePath 'tunnel'
    $tunnelErr = Get-LogFilePath 'tunnel-err'

    $tunnel = Start-Process -FilePath $cloudflared `
        -ArgumentList @('tunnel', '--url', $BackendUrl, '--no-autoupdate') `
        -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput $tunnelOut `
        -RedirectStandardError $tunnelErr `
        -WindowStyle Hidden `
        -PassThru

    Save-Pid 'tunnel' $tunnel.Id
    Write-Ok "cloudflared запущен (PID $($tunnel.Id))"

    $tunnelUrl = Wait-ForTunnelUrl -TimeoutSeconds $TunnelTimeout
    if (-not $tunnelUrl) {
        throw ('Не удалось получить HTTPS-адрес туннеля. Журнал: ' + $tunnelErr)
    }
} else {
    $tunnelUrl = $null
    foreach ($name in @('tunnel', 'tunnel-err')) {
        $logPath = Get-LogFilePath $name
        if (Test-Path $logPath) {
            $text = Get-Content -Path $logPath -Raw -ErrorAction SilentlyContinue
            if ($text) {
                $match = [regex]::Match($text, 'https://[a-zA-Z0-9\-]+\.trycloudflare\.com')
                if ($match.Success) { $tunnelUrl = $match.Value; break }
            }
        }
    }
    if (-not $tunnelUrl) { throw 'Туннель запущен, но адрес в журнале не найден.' }
}

Set-Content -Path (Get-TunnelUrlFile) -Value $tunnelUrl -Encoding ascii
Write-Ok "Адрес туннеля: $tunnelUrl"

# --- 7. Проверка через туннель -----------------------------------------

Write-Step '7/8. Проверка доступности через туннель'

$tunnelHealthy = $false
$deadline = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $deadline) {
    if (Test-HealthUrl -Url $tunnelUrl) { $tunnelHealthy = $true; break }
    Start-Sleep -Seconds 1
}

if (-not $tunnelHealthy) {
    throw "Через туннель $tunnelUrl Backend не отвечает."
}
Write-Ok "Туннель работает: $tunnelUrl/health"

# --- 8. Инструкция ------------------------------------------------------

$pagesUrl = $env:PAGES_URL
if (-not $pagesUrl) {
    $pagesFile = Join-Path $RuntimeDir 'pages-url.txt'
    if (Test-Path $pagesFile) { $pagesUrl = (Get-Content $pagesFile -Raw).Trim() }
}

Write-Step '8/8. Готово'
Write-Host ''
Write-Host '  ССЫЛКА ДЛЯ СОТРУДНИКОВ' -ForegroundColor Green
Write-Host '  ----------------------' -ForegroundColor Green
Write-Host ''
Write-Host "    Интерфейс (GitHub Pages):  $pagesUrl" -ForegroundColor White
Write-Host "    Backend (вставляют в форму): $tunnelUrl" -ForegroundColor White
Write-Host ''
Write-Host '  Инструкция для сотрудников:' -ForegroundColor Green
Write-Host '  1. Открыть ссылку GitHub Pages.'
Write-Host '  2. Вставить адрес Backend в поле «Адрес Backend».'
Write-Host '  3. Нажать «Проверить соединение».'
Write-Host '  4. Запустить сбор и дождаться результата.'
Write-Host ''
Write-Host '  Адрес туннеля меняется при каждом перезапуске Backend.' -ForegroundColor Yellow
Write-Host "  Текущий адрес сохранён: $(Get-TunnelUrlFile)" -ForegroundColor Yellow
Write-Host "  Остановить: scripts\STOP_PARSER.bat    Проверить: scripts\CHECK_PARSER.bat" -ForegroundColor Yellow
Write-Host ''

exit 0
