# Общие функции для скриптов запуска Parser2GIS Contacts.
#
# Файл подключается через dot-sourcing:
#
#     . (Join-Path $PSScriptRoot 'p2g_common.ps1')

$ErrorActionPreference = 'Stop'

#: Корень проекта.
$ProjectRoot = Split-Path -Parent $PSScriptRoot

#: Каталог для runtime-файлов (PID-файлы, логи, текущий URL туннеля).
$RuntimeDir = Join-Path $ProjectRoot 'runtime'

#: Каталог для сторонних бинарников (cloudflared).
$ToolsDir = Join-Path $ProjectRoot 'tools'

#: Виртуальное окружение Python 3.12.
$VenvDir = Join-Path $ProjectRoot '.venv312'

#: Адрес локального Backend.
$BackendHost = '127.0.0.1'
$BackendPort = 8000
$BackendUrl = "http://${BackendHost}:${BackendPort}"

#: Ожидаемая версия Python.
$RequiredPython = '3.12'

# --- Вывод в консоль ----------------------------------------------------

function Write-Step { param([string]$Text) Write-Host "`n=== $Text ===" -ForegroundColor Cyan }
function Write-Ok   { param([string]$Text) Write-Host "  [OK]   $Text" -ForegroundColor Green }
function Write-Warn { param([string]$Text) Write-Host "  [!]    $Text" -ForegroundColor Yellow }
function Write-Err  { param([string]$Text) Write-Host "  [ОШИБКА] $Text" -ForegroundColor Red }
function Write-Info { param([string]$Text) Write-Host "  $Text" -ForegroundColor Gray }

# --- Python -------------------------------------------------------------

# Ищет интерпретатор Python 3.12: сначала готовое окружение проекта,
# затем установленный Python 3.12, затем любой подходящий.
function Find-PythonExe {
    if ($VenvDir) {
        $venvPython = Join-Path $VenvDir 'Scripts\python.exe'
        if (Test-Path $venvPython) { return $venvPython }
    }

    $launcher = Get-Command 'py.exe' -ErrorAction SilentlyContinue
    if ($launcher) {
        try {
            $probe = & $launcher.Source -3.12 -c "import sys;print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $probe) { return $probe.Trim() }
        } catch { }
    }

    $python = Get-Command 'python.exe' -ErrorAction SilentlyContinue
    if ($python) {
        try {
            $version = & $python.Source -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $version) {
                $parts = $version.Trim().Split('.')
                if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 12) { return $python.Source }
                if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 10) { return $python.Source }
            }
        } catch { }
    }

    return $null
}

# Проверяет, что все необходимые модули импортируются.
function Test-Dependencies {
    param([string]$PythonExe)
    $code = 'import flask, waitress, requests, pandas, openpyxl, parser_2gis, dotenv'
    & $PythonExe -c $code 2>$null
    return ($LASTEXITCODE -eq 0)
}

# Создаёт виртуальное окружение и ставит зависимости (если нужно).
function Initialize-Environment {
    param([string]$PythonExe, [switch]$ForceInstall)

    $venvPython = Join-Path $VenvDir 'Scripts\python.exe'

    if (-not (Test-Path $venvPython)) {
        Write-Step "Создаём виртуальное окружение ($RequiredPython)"
        New-Item -ItemType Directory -Path $VenvDir -Force | Out-Null
        & $PythonExe -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) {
            throw "Не удалось создать виртуальное окружение в $VenvDir"
        }
        Write-Ok "Окружение создано: $VenvDir"
    }

    $venvPython = Join-Path $VenvDir 'Scripts\python.exe'

    if ($ForceInstall -or -not (Test-Dependencies -PythonExe $venvPython)) {
        Write-Step 'Устанавливаем зависимости'
        & $venvPython -m pip install --upgrade pip --quiet
        & $venvPython -m pip install -r (Join-Path $ProjectRoot 'backend\requirements.txt')
        if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить зависимости.' }
        Write-Ok 'Зависимости установлены'
    } else {
        Write-Ok 'Зависимости на месте'
    }

    return $venvPython
}

# --- Chromium -----------------------------------------------------------

# Ищет Chrome/Chromium: переменная окружения, потом стандартные папки.
function Find-ChromePath {
    $fromEnv = $env:CHROME_BINARY_PATH
    if ($fromEnv -and (Test-Path $fromEnv)) { return $fromEnv }

    $candidates = @(
        (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'),
        (Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe'),
        (Join-Path $env:ProgramFiles 'Chromium\Application\chrome.exe'),
        (Join-Path ${env:ProgramFiles(x86)} 'Chromium\Application\chrome.exe')
    )
    foreach ($path in $candidates) {
        if ($path -and (Test-Path $path)) { return $path }
    }

    $onPath = Get-Command 'chrome.exe' -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }

    return $null
}

# --- cloudflared --------------------------------------------------------

# Ищет cloudflared: локальная папка tools, потом PATH.
function Find-CloudflaredPath {
    $local = Join-Path $ToolsDir 'cloudflared.exe'
    if (Test-Path $local) { return $local }

    $onPath = Get-Command 'cloudflared.exe' -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }

    return $null
}

# Скачивает официальный бинарник cloudflared в tools/ (без установки в систему).
function Install-Cloudflared {
    $target = Join-Path $ToolsDir 'cloudflared.exe'
    $url = 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe'

    Write-Step 'Скачиваем cloudflared (официальный релиз, без установки в систему)'
    New-Item -ItemType Directory -Path $ToolsDir -Force | Out-Null
    Write-Info $url

    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $progress = $ProgressPreference
    $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest -Uri $url -OutFile $target -UseBasicParsing -TimeoutSec 180
    } catch {
        $ProgressPreference = $progress
        throw "Не удалось скачать cloudflared: $($_.Exception.Message)"
    }
    $ProgressPreference = $progress

    if (-not (Test-Path $target)) { throw 'Файл cloudflared не найден после загрузки.' }
    Write-Ok "cloudflared установлен: $target"
    return $target
}

# --- Runtime-файлы ------------------------------------------------------

function Initialize-RuntimeDir {
    New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null
    return $RuntimeDir
}

function Get-PidFilePath  { param([string]$Name) return (Join-Path $RuntimeDir "$Name.pid") }
function Get-LogFilePath  { param([string]$Name) return (Join-Path $RuntimeDir "$Name.log") }
function Get-TunnelUrlFile { return (Join-Path $RuntimeDir 'backend-url.txt') }

function Save-Pid {
    param([string]$Name, [int]$ProcessId)
    Set-Content -Path (Get-PidFilePath $Name) -Value $ProcessId -Encoding ascii
}

# Читает PID-файл и проверяет, что процесс жив.
function Get-LiveProcess {
    param([string]$Name)
    $path = Get-PidFilePath $Name
    if (-not (Test-Path $path)) { return $null }

    $raw = (Get-Content -Path $path -Raw -ErrorAction SilentlyContinue)
    if (-not $raw) { return $null }
    $pidValue = 0
    if (-not [int]::TryParse($raw.Trim(), [ref]$pidValue)) { return $null }
    if ($pidValue -le 0) { return $null }

    $proc = Get-Process -Id $pidValue -ErrorAction SilentlyContinue
    if ($proc) { return $proc }
    return $null
}

function Remove-PidFile {
    param([string]$Name)
    $path = Get-PidFilePath $Name
    if (Test-Path $path) {
        Remove-Item -Path $path -Force -ErrorAction SilentlyContinue
    }
}

# Останавливает процесс по имени (сначала мягко, затем принудительно).
function Stop-ProcessByName {
    param([string]$Name)
    $proc = Get-LiveProcess $Name
    if (-not $proc) {
        Write-Warn "$Name не запущен"
        Remove-PidFile $Name
        return $false
    }

    $pidValue = $proc.Id
    Write-Info "Останавливаем $Name (PID $pidValue)…"
    try { taskkill /PID $pidValue /T 2>&1 | Out-Null } catch { }

    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        if (-not (Get-Process -Id $pidValue -ErrorAction SilentlyContinue)) {
            Write-Ok "$Name остановлен"
            Remove-PidFile $Name
            return $true
        }
        Start-Sleep -Milliseconds 300
    }

    Write-Warn "$Name не завершился — принудительная остановка"
    try { taskkill /PID $pidValue /T /F 2>&1 | Out-Null } catch { }
    Start-Sleep -Seconds 1
    Remove-PidFile $Name
    return $true
}

# --- Проверки доступности ----------------------------------------------

# Ждёт ответа /health от локального Backend.
function Wait-ForHealth {
    param([int]$TimeoutSeconds = 60, [string]$Url = $BackendUrl)

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri "$Url/health" -UseBasicParsing -TimeoutSec 3
            if ($response.StatusCode -eq 200) { return $true }
        } catch { }
        Start-Sleep -Milliseconds 500
    }
    return $false
}

# Ждёт появления HTTPS-адреса Quick Tunnel в журнале cloudflared.
function Wait-ForTunnelUrl {
    param([int]$TimeoutSeconds = 90)

    $pattern = 'https://[a-zA-Z0-9\-]+\.trycloudflare\.com'
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)

    while ((Get-Date) -lt $deadline) {
        foreach ($name in @('tunnel', 'tunnel-err')) {
            $logPath = Get-LogFilePath $name
            if (-not (Test-Path $logPath)) { continue }
            $text = Get-Content -Path $logPath -Raw -ErrorAction SilentlyContinue
            if (-not $text) { continue }
            $match = [regex]::Match($text, $pattern)
            if ($match.Success) { return $match.Value }
        }
        Start-Sleep -Milliseconds 700
    }
    return $null
}

# Проверяет, что по адресу отвечает /health.
function Test-HealthUrl {
    param([string]$Url)
    try {
        $response = Invoke-WebRequest -Uri "$Url/health" -UseBasicParsing -TimeoutSec 10
        return ($response.StatusCode -eq 200)
    } catch {
        return $false
    }
}
