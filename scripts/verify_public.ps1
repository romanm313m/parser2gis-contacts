# Проверка публичного доступа к Backend через туннель.
#
# Запускает полный чек-лист из технического задания по указанному адресу:
#
#     powershell -NoProfile -ExecutionPolicy Bypass -File scripts\verify_public.ps1 -Url https://xxxx.app.lhr.life
#
# Код возврата: 0 — все проверки пройдены, иначе — количество неудачных.

param(
    [Parameter(Mandatory = $true)]
    [string]$Url,
    [string]$Origin = 'https://romanm313m.github.io',
    [string]$City = 'Москва',
    [string]$Query = 'кофейня',
    [int]$MaxRecords = 5,
    [switch]$SkipScrape
)

$ErrorActionPreference = 'Continue'
$Base = $Url.TrimEnd('/')
$failed = 0
$results = @()

function Test-Case {
    param([string]$Name, [bool]$Ok, [string]$Detail = '')
    if ($Ok) {
        Write-Host "  [OK]   $Name  $Detail" -ForegroundColor Green
    } else {
        Write-Host "  [FAIL] $Name  $Detail" -ForegroundColor Red
        $script:failed++
    }
    $script:results += [pscustomobject]@{ Name = $Name; Ok = $Ok; Detail = $Detail }
}

Write-Host ''
Write-Host "  Проверка публичного доступа: $Base" -ForegroundColor Cyan
Write-Host '  ================================================' -ForegroundColor Cyan

# --- 1. /health ---------------------------------------------------------

Write-Host ''
Write-Host '1. Проверка /health' -ForegroundColor Cyan
try {
    $health = Invoke-RestMethod -Uri "$Base/health" -TimeoutSec 30
    Test-Case 'Backend отвечает' ($health.status -eq 'ok') "status=$($health.status) mode=$($health.mode) version=$($health.version)"
} catch {
    Test-Case 'Backend отвечает' $false $_.Exception.Message
    $health = $null
}

# --- 2. CORS ------------------------------------------------------------

Write-Host ''
Write-Host '2. CORS' -ForegroundColor Cyan
try {
    $pre = Invoke-WebRequest -Uri "$Base/api/jobs" -Method Options `
        -Headers @{ Origin = $Origin; 'Access-Control-Request-Method' = 'POST' } `
        -UseBasicParsing -TimeoutSec 30
    Test-Case 'Предзапрос с разрешённым Origin' `
        ($pre.Headers['Access-Control-Allow-Origin'] -eq $Origin) `
        "allow-origin=$($pre.Headers['Access-Control-Allow-Origin'])"
} catch {
    Test-Case 'Предзапрос с разрешённым Origin' $false $_.Exception.Message
}

try {
    $foreign = Invoke-WebRequest -Uri "$Base/health" `
        -Headers @{ Origin = 'https://evil.example.com' } -UseBasicParsing -TimeoutSec 30
    Test-Case 'Чужой Origin не получает CORS-заголовок' `
        (-not $foreign.Headers['Access-Control-Allow-Origin']) `
        "allow-origin=[$($foreign.Headers['Access-Control-Allow-Origin'])]"
} catch {
    Test-Case 'Чужой Origin не получает CORS-заголовок' $false $_.Exception.Message
}

# --- 3. Справочники -----------------------------------------------------

Write-Host ''
Write-Host '3. Справочники' -ForegroundColor Cyan
try {
    $cities = Invoke-RestMethod -Uri "$Base/api/cities" -TimeoutSec 60
    Test-Case 'Справочник городов (204)' ($cities.Count -eq 204) "городов=$($cities.Count)"
} catch {
    Test-Case 'Справочник городов (204)' $false $_.Exception.Message
}

try {
    $rubrics = Invoke-RestMethod -Uri "$Base/api/rubrics" -TimeoutSec 60
    Test-Case 'Справочник рубрик' ($rubrics.Count -gt 0) "рубрик=$($rubrics.Count)"
} catch {
    Test-Case 'Справочник рубрик' $false $_.Exception.Message
}

# --- 4. Проверка параметров ----------------------------------------------

Write-Host ''
Write-Host '4. Проверка параметров API' -ForegroundColor Cyan
try {
    $body = @{ city = $City; query = $Query; unknown_field = 'x' } | ConvertTo-Json
    $bytes = [Text.Encoding]::UTF8.GetBytes($body)
    $resp = Invoke-WebRequest -Uri "$Base/api/jobs" -Method Post -ContentType 'application/json' `
        -Headers @{ Origin = $Origin } -Body $bytes -UseBasicParsing -TimeoutSec 30
    Test-Case 'Неизвестный параметр отклоняется' $false "статус=$($resp.StatusCode)"
} catch {
    Test-Case 'Неизвестный параметр отклоняется' `
        ([int]$_.Exception.Response.StatusCode -eq 400) "статус=$([int]$_.Exception.Response.StatusCode)"
}

try {
    $null = Invoke-WebRequest -Uri "$Base/api/jobs/..%2F..%2Fetc%2Fpasswd" -UseBasicParsing -TimeoutSec 30
    Test-Case 'Перебор job_id заблокирован' $false 'ожидался 404'
} catch {
    Test-Case 'Перебор job_id заблокирован' `
        ([int]$_.Exception.Response.StatusCode -eq 404) "статус=$([int]$_.Exception.Response.StatusCode)"
}

# --- 5. Реальный сбор данных --------------------------------------------

if (-not $SkipScrape) {
    Write-Host ''
    Write-Host "5. Реальный сбор данных 2GIS ($City / $Query, до $MaxRecords записей)" -ForegroundColor Cyan

    $jobId = $null
    try {
        $payload = @{
            city = $City
            query = $Query
            file_format = 'json'
            max_records = $MaxRecords
            transport = 'browser'
        } | ConvertTo-Json
        $bytes = [Text.Encoding]::UTF8.GetBytes($payload)
        $created = Invoke-RestMethod -Uri "$Base/api/jobs" -Method Post -ContentType 'application/json' `
            -Headers @{ Origin = $Origin } -Body $bytes -TimeoutSec 60
        $jobId = $created.id
        Test-Case 'Задача создана' ($null -ne $jobId) "id=$jobId"
    } catch {
        Test-Case 'Задача создана' $false $_.Exception.Message
    }

    if ($jobId) {
        $final = $null
        for ($i = 0; $i -lt 180; $i++) {
            Start-Sleep -Seconds 2
            try {
                $status = Invoke-RestMethod -Uri "$Base/api/jobs/$jobId" -TimeoutSec 30
            } catch {
                continue
            }
            if ($status.status -notin @('pending', 'running')) {
                $final = $status
                break
            }
        }

        if ($final) {
            Test-Case 'Сбор завершён' ($final.status -eq 'done') `
                "статус=$($final.status) записей=$($final.count) ошибок=$($final.stats.errors)"
            Test-Case 'Записи содержат поле website' `
                ($final.preview.Count -gt 0 -and $null -ne $final.preview[0].website) `
                "website=$($final.preview[0].website)"

            foreach ($format in @('json', 'csv', 'xlsx')) {
                try {
                    $file = Join-Path $env:TEMP "p2g_verify_$jobId.$format"
                    Invoke-WebRequest -Uri "$Base/api/jobs/$jobId/download?format=$format" `
                        -OutFile $file -TimeoutSec 60
                    $size = (Get-Item $file).Length
                    $bytes = [IO.File]::ReadAllBytes($file)

                    if ($format -eq 'xlsx') {
                        # XLSX — это zip-контейнер: сигнатура «PK».
                        $ok = ($bytes.Length -gt 4 -and $bytes[0] -eq 0x50 -and $bytes[1] -eq 0x4B)
                        $detail = "байт=$size сигнатура=" + [char]$bytes[0] + [char]$bytes[1]
                    } elseif ($format -eq 'csv') {
                        $text = [Text.Encoding]::UTF8.GetString($bytes)
                        $ok = ($text -match 'website' -and $text -match ',')
                        $detail = "байт=$size колонок=" + (($text -split "`n")[0] -split ',').Count
                    } else {
                        $text = [Text.Encoding]::UTF8.GetString($bytes)
                        $ok = ($text.TrimStart().StartsWith('{') -or $text.TrimStart().StartsWith('['))
                        $detail = "байт=$size"
                    }

                    Test-Case "Выгрузка $format" ($ok -and $size -gt 0) $detail
                } catch {
                    Test-Case "Выгрузка $format" $false $_.Exception.Message
                }
            }
        } else {
            Test-Case 'Сбор завершён' $false 'задача не завершилась за отведённое время'
        }
    }
}

# --- 6. Два сотрудника одновременно -------------------------------------

Write-Host ''
Write-Host '6. Два сотрудника одновременно' -ForegroundColor Cyan
try {
    $payload = @{ city = $City; query = $Query; max_records = 2; transport = 'http' } | ConvertTo-Json
    $bytes = [Text.Encoding]::UTF8.GetBytes($payload)

    $jobA = $null
    $jobB = $null
    try {
        $jobA = Invoke-RestMethod -Uri "$Base/api/jobs" -Method Post -ContentType 'application/json' `
            -Headers @{ Origin = $Origin; 'X-Employee' = 'A' } -Body $bytes -TimeoutSec 30
    } catch { }
    Start-Sleep -Milliseconds 300
    try {
        $jobB = Invoke-RestMethod -Uri "$Base/api/jobs" -Method Post -ContentType 'application/json' `
            -Headers @{ Origin = $Origin; 'X-Employee' = 'B' } -Body $bytes -TimeoutSec 30
    } catch { }

    Test-Case 'Оба сотрудника получили свои задачи' `
        ($null -ne $jobA -and $null -ne $jobB) "A=$($jobA.id) B=$($jobB.id)"

    if ($jobA -and $jobB) {
        $seenA = $false
        $seenB = $false
        for ($i = 0; $i -lt 60; $i++) {
            Start-Sleep -Seconds 2
            try {
                $sA = Invoke-RestMethod -Uri "$Base/api/jobs/$($jobA.id)" -TimeoutSec 20
                $sB = Invoke-RestMethod -Uri "$Base/api/jobs/$($jobB.id)" -TimeoutSec 20
            } catch { continue }
            if ($sA.status -notin @('pending', 'running')) { $seenA = $true }
            if ($sB.status -notin @('pending', 'running')) { $seenB = $true }
            if ($seenA -and $seenB) { break }
        }
        Test-Case 'Обе задачи завершились' ($seenA -and $seenB) "A завершена=$seenA, B завершена=$seenB"
    }
} catch {
    Test-Case 'Два сотрудника одновременно' $false $_.Exception.Message
}

# --- Итог ---------------------------------------------------------------

Write-Host ''
if ($failed -eq 0) {
    Write-Host '  Все проверки пройдены.' -ForegroundColor Green
} else {
    Write-Host "  Неудачных проверок: $failed" -ForegroundColor Red
}
Write-Host ''

exit $failed
