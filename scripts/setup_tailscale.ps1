# Настройка Tailscale Funnel — туннель с ПОСТОЯННЫМ адресом.
#
# Остальные бесплатные туннели (Cloudflare Quick Tunnel, localhost.run,
# serveo) выдают новый адрес после каждого перезапуска, и сотрудникам
# приходится получать его заново. Tailscale Funnel даёт постоянный адрес
# вида https://<компьютер>.<хвост>.ts.net — его достаточно сохранить один
# раз.
#
# Бесплатно, без домена и без карты. Нужен только аккаунт Tailscale.
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup_tailscale.ps1

param(
    [switch]$SkipInstall,
    [int]$Port = 8000
)

$ErrorActionPreference = 'Continue'

function Find-Tailscale {
    $onPath = Get-Command 'tailscale.exe' -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }

    $candidates = @(
        (Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Tailscale\tailscale.exe'),
        (Join-Path $env:LOCALAPPDATA 'Tailscale\tailscale.exe')
    )
    foreach ($path in $candidates) {
        if ($path -and (Test-Path $path)) { return $path }
    }
    return $null
}

Write-Host ''
Write-Host '  Tailscale Funnel — постоянный публичный адрес' -ForegroundColor Cyan
Write-Host '  ==============================================' -ForegroundColor Cyan

$exe = Find-Tailscale

if (-not $exe) {
    if ($SkipInstall) {
        Write-Err 'Tailscale не установлен.'
        exit 1
    }

    Write-Step 'Устанавливаем Tailscale (winget)'
    winget install --id Tailscale.Tailscale --exact --accept-source-agreements `
        --accept-package-agreements --silent

    $exe = Find-Tailscale
    if (-not $exe) {
        Write-Err 'Не удалось установить Tailscale. Скачайте вручную: https://tailscale.com/download'
        exit 1
    }
    Write-Ok "Tailscale установлен: $exe"
}

Write-Step 'Вход в аккаунт Tailscale'
Write-Info 'Откроется браузер — войдите в аккаунт (или зарегистрируйте бесплатно).'
Write-Info 'После входа вернитесь в это окно.'

& $exe up 2>&1 | ForEach-Object { Write-Info $_ }

Write-Step 'Включаем Funnel для порта 8000'
& $exe funnel --bg $Port 2>&1 | ForEach-Object { Write-Info $_ }
Start-Sleep -Seconds 3

$status = (& $exe funnel status 2>&1 | Out-String)
$match = [regex]::Match($status, 'https://[a-zA-Z0-9\-\.]+\.ts\.net')

if (-not $match.Success) {
    Write-Err 'Funnel не выдал адрес.'
    Write-Info 'Проверьте вход: tailscale status'
    exit 1
}

$url = $match.Value
Write-Ok "Постоянный адрес: $url"

# Сохраняем адрес, чтобы его подхватил скрипт запуска.
$runtimeDir = Join-Path (Split-Path -Parent $PSScriptRoot) 'runtime'
New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
Set-Content -Path (Join-Path $runtimeDir 'backend-url.txt') -Value $url -Encoding ascii
Set-Content -Path (Join-Path $runtimeDir 'tunnel-provider.txt') -Value 'tailscale' -Encoding ascii

Write-Host ''
Write-Host '  Готово. Этот адрес не меняется при перезапусках.' -ForegroundColor Green
Write-Host "  Отправьте сотрудникам: $url" -ForegroundColor Green
Write-Host ''
Write-Host '  Чтобы Backend поднимался вместе с туннелем, запустите:' -ForegroundColor Yellow
Write-Host '    scripts\START_PARSER.bat -Watch' -ForegroundColor Yellow
Write-Host ''

exit 0
