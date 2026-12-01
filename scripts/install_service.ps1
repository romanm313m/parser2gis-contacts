<#
.SYNOPSIS
    Устанавливает Parser2GIS Contacts как постоянно работающую службу Windows.

.DESCRIPTION
    Создаёт задачу планировщика Windows, которая запускает веб-сервис
    при входе в систему и перезапускает его при сбое. Скрипт также
    стартует задачу сразу, чтобы сервис был доступен без перезагрузки.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\install_service.ps1
#>

$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$Runner = Join-Path $ProjectRoot 'scripts\run_server.py'
$TaskName = 'Parser2GISContacts'
$LogFile = Join-Path $ProjectRoot 'logs\server.log'

Write-Host '=== Установка службы Parser2GIS Contacts ===' -ForegroundColor Cyan

# --- Проверки ---
if (-not (Test-Path $Python)) {
    Write-Host "Не найдено виртуальное окружение: $Python" -ForegroundColor Red
    Write-Host 'Создайте его: python -m venv .venv' -ForegroundColor Yellow
    exit 1
}

if (-not (Test-Path $Runner)) {
    Write-Host "Не найден файл запуска: $Runner" -ForegroundColor Red
    exit 1
}

# --- Каталоги ---
$LogDir = Split-Path -Parent $LogFile
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot 'data') | Out-Null

# --- Переменные окружения ---
if (-not $env:SECRET_KEY) {
    $env:SECRET_KEY = [System.Guid]::NewGuid().ToString()
    Write-Host "SECRET_KEY сгенерирован: $env:SECRET_KEY" -ForegroundColor Yellow
    Write-Host 'Сохраните его в .env, иначе при перезапуске сессии сбросятся.' -ForegroundColor Yellow
}

$env:PYTHONUNBUFFERED = '1'
$env:PYTHONIOENCODING = 'utf-8'

# --- Остановка прежней копии задачи ---
$Existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Existing) {
    Write-Host 'Останавливаю предыдущую версию задачи...' -ForegroundColor Yellow
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}

# --- Создание задачи ---
# Запуск при входе в систему, перезапуск при сбое каждые 5 минут.
$Action = New-ScheduledTaskAction `
    -Execute $Python `
    -Argument "`"$Runner`"" `
    -WorkingDirectory $ProjectRoot

$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 5) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -StartWhenAvailable

$Principal = New-ScheduledTaskPrincipal `
    -UserId $env:USERNAME `
    -LogonType Interactive `
    -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Description 'Парсер 2GIS: сбор базы контактов предприятий' `
    -Force | Out-Null

Write-Host "Задача «$TaskName» создана." -ForegroundColor Green

# --- Запуск ---
Start-ScheduledTask -TaskName $TaskName
Write-Host 'Сервис запущен. Подождите 5 секунд и проверьте /health.' -ForegroundColor Green
Start-Sleep -Seconds 5

$Port = if ($env:PORT) { $env:PORT } else { '8000' }
try {
    $Response = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/health" -UseBasicParsing -TimeoutSec 10
    Write-Host "Проверка /health: $($Response.StatusCode) $($Response.Content)" -ForegroundColor Green
} catch {
    Write-Host "Проверка /health не удалась: $($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "Логи: $LogFile" -ForegroundColor Yellow
}

Write-Host ''
Write-Host 'Полезные команды:' -ForegroundColor Cyan
Write-Host "  Запуск:    Start-ScheduledTask -TaskName $TaskName"
Write-Host "  Остановка: Stop-ScheduledTask -TaskName $TaskName"
Write-Host "  Статус:    Get-ScheduledTask -TaskName $TaskName"
Write-Host "  Логи:      Get-Content '$LogFile' -Tail 50"
