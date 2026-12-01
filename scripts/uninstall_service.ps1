<#
.SYNOPSIS
    Удаляет службу Parser2GIS Contacts.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\uninstall_service.ps1
#>

$ErrorActionPreference = 'Stop'

$TaskName = 'Parser2GISContacts'

$Task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if (-not $Task) {
    Write-Host "Задача «$TaskName» не найдена — ничего удалять не нужно." -ForegroundColor Yellow
    exit 0
}

Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false

Write-Host "Задача «$TaskName» удалена." -ForegroundColor Green
