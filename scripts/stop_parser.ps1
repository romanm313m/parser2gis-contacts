# Остановка Parser2GIS Contacts: Backend и Cloudflare Quick Tunnel.
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\stop_parser.ps1

param(
    [switch]$KeepUrl
)

. (Join-Path $PSScriptRoot 'p2g_common.ps1')

Write-Host ''
Write-Host '  Parser2GIS Contacts — остановка' -ForegroundColor Cyan
Write-Host '  ================================' -ForegroundColor Cyan

Stop-ProcessByName 'watchdog' | Out-Null
Stop-ProcessByName 'tunnel' | Out-Null
Stop-ProcessByName 'backend' | Out-Null

if (-not $KeepUrl) {
    $urlFile = Get-TunnelUrlFile
    if (Test-Path $urlFile) {
        Remove-Item -Path $urlFile -Force -ErrorAction SilentlyContinue
        Write-Info "Удалён сохранённый адрес туннеля: $urlFile"
    }
}

Write-Host ''
Write-Ok 'Все процессы остановлены.'
Write-Host ''

exit 0
