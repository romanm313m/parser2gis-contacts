# Автоматический запуск Parser2GIS Contacts после входа в Windows.
#
# Создаёт задачу Планировщика Windows, которая при входе в систему
# поднимает Backend и Quick Tunnel в фоновом режиме (без окна).
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
#
# Удаление задачи:
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_autostart.ps1 -Uninstall

param(
    [switch]$Uninstall,
    [string]$TaskName = 'Parser2GIS Contacts'
)

. (Join-Path $PSScriptRoot 'p2g_common.ps1')

if ($Uninstall) {
    Write-Step "Удаляем задачу «$TaskName»"
    schtasks /Delete /TN "$TaskName" /F 2>&1 | Out-Null
    Write-Ok 'Задача удалена.'
    exit 0
}

Write-Step "Создаём задачу Планировщика «$TaskName»"

$logFile = Join-Path $RuntimeDir 'autostart.log'
$command = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden " +
           "-Command `"& '$PSScriptRoot\start_parser.ps1' *>> '$logFile'`""

# schtasks не умеет скрытое окно, поэтому запускаем через powershell -WindowStyle Hidden.
$result = schtasks /Create /TN "$TaskName" /SC ONLOGON /TR $command /RL LIMITED /F 2>&1
$result | ForEach-Object { Write-Info $_ }

if ($LASTEXITCODE -ne 0) {
    throw 'Не удалось создать задачу Планировщика. Нужны права администратора.'
}

Write-Ok "Задача создана: $TaskName"
Write-Info 'Backend и туннель будут подниматься автоматически после входа в Windows.'
Write-Info "Журнал автозапуска: $logFile"
Write-Info 'Важно: адрес туннеля после перезагрузки меняется — отправьте сотрудникам новый.'

exit 0
