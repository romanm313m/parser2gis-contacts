# Копирует эталонный workflow GitHub Pages в .github/workflows/.
#
# GitHub Actions читает workflow только из .github/workflows, поэтому
# файл-эталон хранится в deploy/, а рабочая копия — рядом с кодом.
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File deploy\sync_pages_workflow.ps1

$ErrorActionPreference = 'Stop'

$source = Join-Path $PSScriptRoot 'github-pages.yml'
$projectRoot = Split-Path -Parent $PSScriptRoot
$targetDir = Join-Path $projectRoot '.github\workflows'
$target = Join-Path $targetDir 'github-pages.yml'

New-Item -ItemType Directory -Path $targetDir -Force | Out-Null
Copy-Item -Path $source -Destination $target -Force

Write-Host "Скопировано: $source -> $target" -ForegroundColor Green
