# Общие функции для скриптов запуска Parser2GIS Contacts.
#
# Файл подключается через dot-sourcing:
#
#     . (Join-Path $PSScriptRoot 'p2g_common.ps1')

$ErrorActionPreference = 'Stop'

# PowerShell 5.1 перенаправляет вывод в файл в кодировке консоли (OEM),
# из-за чего кириллица в журналах превращается в «????». UTF-8 решает это.
try {
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    $OutputEncoding = [Text.Encoding]::UTF8
} catch {
    # У кого-то нет доступа к кодировке консоли — не критично.
}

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

# Читает значение из файла .env (без загрузки всего файла в окружение).
function Get-DotEnvValue {
    param([string]$Name, [string]$Default = '')

    $envFile = Join-Path $ProjectRoot '.env'
    if (-not (Test-Path $envFile)) { return $Default }

    foreach ($line in Get-Content $envFile -ErrorAction SilentlyContinue) {
        if ($line -match '^\s*#') { continue }
        if ($line -match "^\s*$([regex]::Escape($Name))\s*=\s*(.*)$") {
            return $matches[1].Trim().Trim('"').Trim("'")
        }
    }
    return $Default
}

function Initialize-RuntimeDir {
    New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null
    return $RuntimeDir
}

function Get-PidFilePath  { param([string]$Name) return (Join-Path $RuntimeDir "$Name.pid") }
function Get-LogFilePath  { param([string]$Name) return (Join-Path $RuntimeDir "$Name.log") }
function Get-TunnelUrlFile { return (Join-Path $RuntimeDir 'backend-url.txt') }
function Get-TunnelProviderFile { return (Join-Path $RuntimeDir 'tunnel-provider.txt') }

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
    # taskkill без /F на консольных приложениях не работает: они не
    # обрабатывают WM_CLOSE. Поэтому сначала короткая пауза на
    # корректное завершение, затем принудительное завершение вместе
    # с дочерними процессами (/T) — так не остаётся «зависших» Chrome.
    try { taskkill /PID $pidValue /T 2>&1 | Out-Null } catch { }

    $deadline = (Get-Date).AddSeconds(5)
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

# Проверяет, что имя хоста резолвится в DNS.
function Test-DnsResolve {
    param([string]$HostName)
    if (-not $HostName) { return $false }
    try {
        $null = [System.Net.Dns]::GetHostAddresses($HostName)
        return $true
    } catch {
        return $false
    }
}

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

# Ждёт появления HTTPS-адреса в журнале туннеля.
function Wait-ForTunnelUrl {
    param([int]$TimeoutSeconds = 90, [string[]]$LogNames = @('tunnel', 'tunnel-err'))

    $pattern = 'https://[a-zA-Z0-9\-]+\.trycloudflare\.com'
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)

    while ((Get-Date) -lt $deadline) {
        foreach ($name in $LogNames) {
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

# Возвращает текущий публичный адрес туннеля по его журналу.
#
# Бесплатные провайдеры (localhost.run) периодически ротируют домен
# прямо во время работы SSH-сессии: старый адрес начинает отдавать
# 502 «no tunnel», а новый появляется в том же журнале. Поэтому
# берётся ПОСЛЕДНЕЕ вхождение — текущий адрес, а не первый.
#
# Если журнал недоступен или адрес в нём не найден, возвращается пустая
# строка: вызывающий код тогда поступает как раньше.
function Get-TunnelUrlFromLog {
    param([hashtable]$Provider)

    if (-not $Provider -or -not $Provider.UrlPattern) { return '' }

    $logPath = Get-LogFilePath ("ssh-" + $Provider.Name)
    $text = Get-Content $logPath -Raw -ErrorAction SilentlyContinue
    if (-not $text) { return '' }

    $found = [regex]::Matches($text, $Provider.UrlPattern)
    if ($found.Count -eq 0) { return '' }
    return $found[$found.Count - 1].Groups[1].Value
}

# Возвращает описание провайдера туннеля по имени.
function Get-TunnelProviderByName {
    param([string]$Name)

    if (-not $Name) { return $null }
    foreach ($provider in (Get-TunnelProviders)) {
        if ($provider.Name -eq $Name) { return $provider }
    }
    return $null
}

# Проверяет, что по адресу отвечает /health.
function Test-HealthUrl {
    param([string]$Url, [int]$TimeoutSeconds = 20)
    try {
        $response = Invoke-WebRequest -Uri "$Url/health" -UseBasicParsing -TimeoutSec $TimeoutSeconds
        return ($response.StatusCode -eq 200)
    } catch {
        return $false
    }
}

# Ждёт, пока туннель станет доступен снаружи: сначала DNS, потом /health.
function Wait-ForTunnelReady {
    param([string]$Url, [int]$TimeoutSeconds = 60)

    $hostName = ($Url -replace '^https?://', '') -replace '/.*$', ''
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)

    while ((Get-Date) -lt $deadline) {
        if ((Test-DnsResolve -HostName $hostName) -and (Test-HealthUrl -Url $Url)) {
            return $true
        }
        Start-Sleep -Seconds 2
    }
    return $false
}

# --- Туннели ------------------------------------------------------------

#: Провайдеры туннелей в порядке перебора.
#: cloudflare — Cloudflare Quick Tunnel (основной вариант).
#: localhost-run и serveo — SSH-туннели через встроенный в Windows OpenSSH
#: (регистрация не нужна). Нужны там, где соединение с ребром Cloudflare
#: обрывается: это наблюдается в части сетей.
function Get-TunnelProviders {
    $configured = (Get-DotEnvValue -Name 'TUNNEL_PROVIDER' -Default '').ToLower()
    if (-not $configured) { $configured = $env:TUNNEL_PROVIDER }

    $cloudflare = @{
        Name = 'cloudflare'
        Kind = 'cloudflare'
    }
    $localhostRun = @{
        Name = 'localhost-run'
        Kind = 'ssh'
        Args = @('-o', 'StrictHostKeyChecking=no', '-o', 'ServerAliveInterval=15',
                '-o', 'ServerAliveCountMax=3',
                '-R', '80:127.0.0.1:8000', 'nokey@localhost.run')
        Pattern = 'https://[a-zA-Z0-9\-]+\.app\.lhr\.life'
        #: Адрес из строки, которой провайдер объявляет туннель.
        #: Отдельный шаблон нужен, потому что в журнале встречаются и другие
        #: адреса (например, подсказка про аккаунт у serveo).
        UrlPattern = 'tunneled with tls termination, (https://[a-zA-Z0-9\-]+\.app\.lhr\.life)'
    }
    $serveo = @{
        Name = 'serveo'
        Kind = 'ssh'
        Args = @('-o', 'StrictHostKeyChecking=no', '-o', 'ServerAliveInterval=15',
                '-o', 'ServerAliveCountMax=3',
                '-R', '80:127.0.0.1:8000', 'serveo.net')
        Pattern = 'https://[a-zA-Z0-9\-]+\.serveousercontent\.com|https://[a-zA-Z0-9\-]+\.serveo\.net'
        UrlPattern = 'Forwarding HTTP traffic from (https://[a-zA-Z0-9\-]+\.serveousercontent\.com|https://[a-zA-Z0-9\-]+\.serveo\.net)'
    }
    # Tailscale Funnel — единственный провайдер с ПОСТОЯННЫМ адресом.
    # Требует разовой регистрации (tailscale up) — см. scripts\setup_tailscale.ps1.
    $tailscale = @{
        Name = 'tailscale'
        Kind = 'tailscale'
    }

    switch ($configured) {
        'cloudflare' { return @($cloudflare) }
        'localhost' { return @($localhostRun) }
        'localhost-run' { return @($localhostRun) }
        'serveo' { return @($serveo) }
        'tailscale' { return @($tailscale) }
        default { return @($cloudflare, $localhostRun, $serveo, $tailscale) }
    }
}

# Поднимает Tailscale Funnel — туннель с постоянным адресом.
#
# Требует установленного Tailscale и разового входа (`tailscale up`).
# Адрес не меняется при перезапусках — сотрудникам достаточно один раз
# сохранить его в браузере.
function Start-TailscaleFunnel {
    param([int]$Port = 8000)

    $exe = Get-Command 'tailscale.exe' -ErrorAction SilentlyContinue
    if (-not $exe) {
        $candidates = @(
            (Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'),
            (Join-Path ${env:ProgramFiles(x86)} 'Tailscale\tailscale.exe'),
            (Join-Path $env:LOCALAPPDATA 'Tailscale\tailscale.exe')
        )
        foreach ($path in $candidates) {
            if ($path -and (Test-Path $path)) { $exe = @{ Source = $path }; break }
        }
    }
    if (-not $exe) {
        Write-Warn 'Tailscale не установлен — постоянный адрес недоступен.'
        return $null
    }

    # Funnel работает фоновой службой в самом Tailscale.
    try {
        & $exe.Source funnel --bg $Port 2>&1 | Out-Null
    } catch {
        Write-Warn "Не удалось включить Tailscale Funnel: $($_.Exception.Message)"
        return $null
    }
    Start-Sleep -Seconds 3

    $status = (& $exe.Source funnel status 2>&1 | Out-String)
    $match = [regex]::Match($status, 'https://[a-zA-Z0-9\-\.]+\.ts\.net')
    if (-not $match.Success) {
        Write-Warn 'Tailscale Funnel не выдал адрес (возможно, не выполнен `tailscale up`).'
        return $null
    }
    return $match.Value
}

# Запускает Cloudflare Quick Tunnel. Возвращает адрес или $null.
function Start-CloudflareTunnel {
    param([string]$CloudflaredPath, [int]$TimeoutSeconds = 60)

    if (-not $CloudflaredPath) { return $null }

    $tunnelOut = Get-LogFilePath 'tunnel'
    $tunnelErr = Get-LogFilePath 'tunnel-err'

    # QUIC (UDP) в части сетей не проходит — используем HTTP/2 поверх TCP.
    $proc = Start-Process -FilePath $CloudflaredPath `
        -ArgumentList @('tunnel', '--url', $BackendUrl, '--no-autoupdate', '--protocol', 'http2') `
        -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput $tunnelOut `
        -RedirectStandardError $tunnelErr `
        -WindowStyle Hidden `
        -PassThru

    Save-Pid 'tunnel' $proc.Id

    $url = Wait-ForTunnelUrl -TimeoutSeconds $TimeoutSeconds
    if (-not $url) { return $null }

    # Cloudflare может напечатать адрес раньше, чем туннель реально зарегистрирован.
    if (-not (Wait-ForTunnelReady -Url $url -TimeoutSeconds 25)) {
        return $null
    }
    Set-Content -Path (Get-TunnelProviderFile) -Value 'cloudflare' -Encoding ascii
    return $url
}

# Запускает SSH-туннель через указанного провайдера.
function Start-SshTunnel {
    param([hashtable]$Provider, [int]$TimeoutSeconds = 90)

    $ssh = Join-Path $env:WINDIR 'System32\OpenSSH\ssh.exe'
    if (-not (Test-Path $ssh)) {
        Write-Warn 'OpenSSH-клиент не найден — SSH-туннель недоступен.'
        return $null
    }

    $outLog = Get-LogFilePath ("ssh-" + $Provider.Name)
    $errLog = Get-LogFilePath ("ssh-" + $Provider.Name + "-err")

    # Адрес указываем явно как 127.0.0.1: иначе клиент может выбрать IPv6
    # (::1), где Backend не слушает, и соединение будет отклонено.
    $proc = Start-Process -FilePath $ssh `
        -ArgumentList $Provider.Args `
        -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput $outLog `
        -RedirectStandardError $errLog `
        -WindowStyle Hidden `
        -PassThru

    Save-Pid 'tunnel' $proc.Id

    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $text = Get-Content -Path $outLog -Raw -ErrorAction SilentlyContinue
        if ($text) {
            # Берём ПОСЛЕДНЕЕ вхождение: провайдер мог ротировать домен
            # уже во время ожидания, и первый адрес в журнале устарел.
            $url = Get-TunnelUrlFromLog -Provider $Provider
            if (-not $url) {
                $match = [regex]::Match($text, $Provider.Pattern)
                $url = $match.Value
            }
            if ($url) {
                if (Wait-ForTunnelReady -Url $url -TimeoutSeconds 25) {
                    # Провайдера запоминаем только после успеха — иначе
                    # следующий запуск начал бы с заведомо нерабочего.
                    Set-Content -Path (Get-TunnelProviderFile) -Value $Provider.Name -Encoding ascii
                    return $url
                }
                Write-Warn "Адрес $url не отвечает — пробуем следующий провайдер."
                return $null
            }
        }
        Start-Sleep -Milliseconds 700
    }

    Write-Warn "Провайдер $($Provider.Name) не выдал адрес за $TimeoutSeconds с."
    return $null
}

# Поднимает туннель, перебирая провайдеров, пока не получит рабочий адрес.
#
# Провайдер, который сработал в прошлый раз, проверяется первым: если
# Cloudflare с этой сети недоступен, незачем тратить на него минуту при
# каждом восстановлении.
function Start-TunnelWithFallback {
    param([string]$CloudflaredPath, [int]$AttemptsPerProvider = 2)

    $providers = Get-TunnelProviders

    $lastProvider = ''
    $providerFile = Get-TunnelProviderFile
    if (Test-Path $providerFile) { $lastProvider = (Get-Content $providerFile -Raw).Trim() }

    if ($lastProvider) {
        $preferred = @($providers | Where-Object { $_.Name -eq $lastProvider })
        $rest = @($providers | Where-Object { $_.Name -ne $lastProvider })
        $providers = @($preferred) + @($rest)
        Write-Info "Сначала пробуем прошлый рабочий провайдер: $lastProvider"
    }

    for ($attempt = 1; $attempt -le $AttemptsPerProvider; $attempt++) {
        foreach ($provider in $providers) {
            if ($provider.Kind -eq 'cloudflare') {
                Write-Info "Пробуем Cloudflare Quick Tunnel (попытка $attempt)…"
                $url = Start-CloudflareTunnel -CloudflaredPath $CloudflaredPath -TimeoutSeconds 45
            } elseif ($provider.Kind -eq 'tailscale') {
                Write-Info "Пробуем Tailscale Funnel (постоянный адрес)…"
                $url = Start-TailscaleFunnel -Port $BackendPort
            } else {
                Write-Info "Пробуем SSH-туннель «$($provider.Name)» (попытка $attempt)…"
                $url = Start-SshTunnel -Provider $provider -TimeoutSeconds 75
            }

            if ($url) {
                return @{ Url = $url; Provider = $provider.Name }
            }

            Write-Warn "Провайдер «$($provider.Name)» не дал рабочий туннель."
            Stop-ProcessByName 'tunnel' | Out-Null
        }
    }

    return $null
}

# Следит за туннелем и поднимает его заново, если он отвалился.
#
# Бесплатные туннели обрываются сами («Port forwarding expired»,
# «Connection closed by remote host»), поэтому после перезапуска
# компьютера или сети туннель должен подняться без участия человека.
# Новый адрес пишется в runtime\backend-url.txt и в журнал.
function Start-TunnelWatchdog {
    param([string]$CloudflaredPath, [int]$IntervalSeconds = 45, [int]$MaxFailures = 2)

    Write-Step 'Сторож туннеля запущен'

    $failures = 0

    while ($true) {
        $proc = Get-LiveProcess 'tunnel'
        $url = ''
        $urlFile = Get-TunnelUrlFile
        if (Test-Path $urlFile) { $url = (Get-Content $urlFile -Raw).Trim() }

        $providerFile = Get-TunnelProviderFile
        $lastProvider = ''
        if (Test-Path $providerFile) { $lastProvider = (Get-Content $providerFile -Raw).Trim() }

        # Провайдер может ротировать домен прямо во время работы SSH-сессии:
        # старый адрес начинает отдавать 502 «no tunnel», а новый уже есть
        # в журнале туннеля. Подхватываем его, иначе записанный адрес
        # устаревает и сотрудникам раздаётся нерабочий.
        if ($lastProvider -and $lastProvider -ne 'tailscale') {
            $freshUrl = Get-TunnelUrlFromLog -Provider (Get-TunnelProviderByName -Name $lastProvider)
            if ($freshUrl -and $freshUrl -ne $url) {
                Write-Ok "Туннель сменил адрес: $url -> $freshUrl"
                $url = $freshUrl
                Set-Content -Path $urlFile -Value $freshUrl -Encoding ascii
            }
        }

        $healthy = $false
        if ($url) {
            if ($lastProvider -eq 'tailscale') {
                # Funnel — фоновая служба Tailscale, отдельного процесса нет.
                $healthy = Test-HealthUrl -Url $url
            } else {
                $healthy = ($null -ne $proc) -and (Test-HealthUrl -Url $url)
            }
        }

        if ($healthy) {
            if ($failures -gt 0) {
                Write-Ok 'Туннель снова отвечает.'
            }
            $failures = 0
        } else {
            $failures++
            if ($failures -lt $MaxFailures) {
                # Разовый сбой — обычное дело: сбор данных нагружает машину,
                # и краевой узел отвечает с задержкой. Перезапускаем
                # туннель только после нескольких неудачных проверок подряд.
                Write-Warn "Проверка туннеля не удалась ($failures из $MaxFailures) — ждём следующей."
            } else {
                $reason = if ($url) { 'туннель не отвечает' } else { 'нет адреса туннеля' }
                Write-Warn "Туннель недоступен ($reason) — поднимаем заново."
                if ($lastProvider -ne 'tailscale') {
                    Stop-ProcessByName 'tunnel' | Out-Null
                }

                $result = Start-TunnelWithFallback -CloudflaredPath $CloudflaredPath
                if ($result) {
                    Set-Content -Path $urlFile -Value $result.Url -Encoding ascii
                    Write-Ok "Новый туннель ($($result.Provider)): $($result.Url)"
                } else {
                    Write-Err 'Не удалось поднять туннель. Следующая попытка через ' +
                              "$IntervalSeconds с."
                }
                $failures = 0
            }
        }

        Start-Sleep -Seconds $IntervalSeconds
    }
}

