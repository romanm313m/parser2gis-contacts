# Автоматический запуск Parser2GIS Contacts после входа в Windows.
#
# По умолчанию создаёт ярлык в папке автозагрузки — права администратора
# не нужны, а Backend и туннель поднимаются при каждом входе в систему.
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
#
# Вариант с задачей Планировщика Windows (нужны права администратора,
# запуск из консоли «от имени администратора»):
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_autostart.ps1 -ScheduledTask
#
# Удаление:
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_autostart.ps1 -Uninstall

param(
    [switch]$Uninstall,
    [switch]$ScheduledTask,
    [string]$TaskName = 'Parser2GIS Contacts'
)

. (Join-Path $PSScriptRoot 'p2g_common.ps1')

$wrapper = Join-Path $PSScriptRoot 'autostart.bat'
$shortcutName = 'Parser2GIS Contacts.lnk'

function Get-StartupDir {
    return [Environment]::GetFolderPath('Startup')
}

function Install-StartupShortcut {
    $startup = Get-StartupDir
    $target = Join-Path $startup $shortcutName

    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($target)
    $shortcut.TargetPath = $wrapper
    $shortcut.WorkingDirectory = $ProjectRoot
    $shortcut.WindowStyle = 7          # свёрнуто в трей
    $shortcut.Description = 'Parser2GIS Contacts: локальный Backend и публичный туннель'
    $shortcut.Save()

    return $target
}

function Remove-StartupShortcut {
    $target = Join-Path (Get-StartupDir) $shortcutName
    if (Test-Path $target) {
        Remove-Item -LiteralPath $target -Force
        return $true
    }
    return $false
}

if ($Uninstall) {
    Write-Step 'Убираем автозапуск'

    if (Remove-StartupShortcut) {
        Write-Ok 'Ярлык в папке автозагрузки удалён.'
    } else {
        Write-Info 'Ярлык в папке автозагрузки не найден.'
    }

    try {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction Stop
        Write-Ok "Задача Планировщика «$TaskName» удалена."
    } catch {
        Write-Info "Задача Планировщика «$TaskName» не найдена."
    }
    exit 0
}

if (-not (Test-Path $wrapper)) {
    throw "Не найден обёрточный скрипт: $wrapper"
}

Initialize-RuntimeDir | Out-Null
$logFile = Join-Path $RuntimeDir 'autostart.log'

if ($ScheduledTask) {
    Write-Step "Создаём задачу Планировщика «$TaskName»"

    $action = New-ScheduledTaskAction -Execute $wrapper -WorkingDirectory $ProjectRoot
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Hours 0) `
        -RestartCount 3 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -StartWhenAvailable
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME `
        -LogonType Interactive -RunLevel Limited

    Register-ScheduledTask -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Principal $principal `
        -Description 'Parser2GIS Contacts: локальный Backend и публичный туннель' `
        -Force | Out-Null

    Write-Ok "Задача создана: $TaskName"
} else {
    Write-Step 'Создаём ярлык в папке автозагрузки'
    $target = Install-StartupShortcut
    Write-Ok "Ярлык создан: $target"
}

Write-Info 'Backend и туннель поднимаются автоматически после входа в Windows.'
Write-Info "Журнал автозапуска: $logFile"
Write-Info 'Важно: адрес туннеля после перезагрузки меняется — отправьте сотрудникам новый.'

exit 0
