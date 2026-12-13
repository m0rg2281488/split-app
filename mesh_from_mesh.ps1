# mesh_from_mesh.ps1
# Скачивает расписание из МЭШ (school.mos.ru) и сохраняет в формате «Меш».
# Запуск: правой кнопкой -> "Выполнить с помощью PowerShell"
# или: powershell -ExecutionPolicy Bypass -File mesh_from_mesh.ps1

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$token = $env:MESH_TOKEN
if (-not $token) {
    $tokenFile = Join-Path $PSScriptRoot "token.txt"
    if (Test-Path $tokenFile) {
        $token = Get-Content -Path $tokenFile -Raw
        Write-Host "Токен прочитан из token.txt"
    } else {
        $token = Read-Host "Вставьте aupd_token из cookies school.mos.ru"
    }
}
if (-not $token) { $token = "" }
$token = $token.Trim()
if (-not $token) {
    Write-Host "Токен не указан."
    Write-Host "Создайте файл token.txt рядом со скриптом, вставьте туда полный aupd_token, сохраните и запустите снова."
    exit 1
}
if ($token.Length -lt 1000) {
    Write-Host "ВНИМАНИЕ: токен короткий ($($token.Length) символов). Возможно, он обрезался при вставке."
    Write-Host "Сохраните полный токен в файл token.txt рядом со скриптом и запустите снова."
}

$headers = @{
    "Authorization"    = "Bearer $token"
    "Cookie"           = "aupd_token=$token"
    "Accept"           = "application/json, text/plain, */*"
    "X-mes-subsystem"  = "familypom"
    "X-Mes-RoleId"     = "32"
    "Client-Type"      = "diary-mobile"
}

# 1. Профиль (через curl, чтобы сохранить UTF-8)
$profileUrl = "https://school.mos.ru/api/profeducation/family/mobile/v1/profile"
$profileFile = Join-Path $PSScriptRoot "mesh-profile-debug.json"
$curlArgs = @("-s","-o",$profileFile,"-w","%{http_code}","-H","Authorization: Bearer $token","-H","Cookie: aupd_token=$token","-H","Accept: application/json, text/plain, */*","-H","X-mes-subsystem: familypom","-H","X-Mes-RoleId: 32","-H","Client-Type: diary-mobile",$profileUrl)
$status = & curl.exe @curlArgs
if ($status -ne "200") {
    Write-Host "Ошибка входа (HTTP $status): токен устарел или неверен."
    exit 1
}
$family = Get-Content -Path $profileFile -Raw -Encoding UTF8 | ConvertFrom-Json

    # Отладка: сохраняем ответ профиля
    try { $family | ConvertTo-Json -Depth 8 | Out-File -FilePath $profileFile -Encoding utf8 } catch {}

    $studentId = $null
    if ($family.profile) { $studentId = $family.profile.id }
    if (-not $studentId -and $family.profile) { $studentId = $family.profile.user_id }
    $children = $family.children
    if (-not $children) { $children = @() }
    Write-Host "Токен длина: $($token.Length)"
    Write-Host "Профиль: id=$($family.profile.id) user_id=$($family.profile.user_id) детей=$($children.Count)"
    if ($children.Count -gt 0) {
        $idx = 0
        if ($env:CHILD_INDEX) { $idx = [int]$env:CHILD_INDEX }
        if ($idx -lt 0 -or $idx -ge $children.Count) { $idx = 0 }
        if ($children[$idx].id) { $studentId = $children[$idx].id }
        Write-Host "Выбран ребёнок: $($children[$idx].first_name) $($children[$idx].last_name) (id=$studentId)"
    }
    if (-not $studentId) {
        Write-Host "Не удалось определить id ученика. Смотрите файл mesh-profile-debug.json"
        exit 1
    }

# 2. Даты недели (пн-вс)
$baseDate = Get-Date
if ($args.Count -gt 0) {
    try { $baseDate = [datetime]::ParseExact($args[0], "yyyy-MM-dd", $null) } catch {
        Write-Host "Дата должна быть в формате ГГГГ-ММ-ДД"
        exit 1
    }
}
$offset = ([int]$baseDate.DayOfWeek + 6) % 7
$monday = $baseDate.AddDays(-$offset)
$dates = 0..6 | ForEach-Object { $monday.AddDays($_).ToString("yyyy-MM-dd") }
$datesStr = $dates -join ","

# 3. Расписание
$schedUrl = "https://school.mos.ru/api/profeducation/family/mobile/v1/schedule/short?student_id=$studentId&dates=$datesStr"
$schedFile = Join-Path $PSScriptRoot "mesh-schedule-debug.json"
$curlArgs = @("-s","-o",$schedFile,"-w","%{http_code}","-H","Authorization: Bearer $token","-H","Cookie: aupd_token=$token","-H","Accept: application/json, text/plain, */*","-H","X-mes-subsystem: familypom","-H","X-Mes-RoleId: 32","-H","Client-Type: diary-mobile",$schedUrl)
$status = & curl.exe @curlArgs
if ($status -ne "200") {
    Write-Host "Не удалось получить расписание (HTTP $status)."
    exit 1
}
$resp = Get-Content -Path $schedFile -Raw -Encoding UTF8 | ConvertFrom-Json
$payload = $resp.payload
if (-not $payload) { $payload = $resp.response }
if (-not $payload) { $payload = $resp.report.data.payload }

# 4. Сборка
$subjectIds = @{}
$subjects = @()
$lessons = @()
$counter = 0
function New-Id { $script:counter++; return "m$script:counter" }

foreach ($dayObj in $payload) {
    $dayDateStr = $dayObj.date
    try { $d = [datetime]::ParseExact($dayDateStr, "yyyy-MM-dd", $null) } catch { continue }
    $dayIdx = [int]$d.DayOfWeek
    # .NET: Sunday=0..Saturday=6 ; Меш: Пн=0..Вс=6
    if ($dayIdx -eq 0) { $dayIdx = 6 } else { $dayIdx = $dayIdx - 1 }

    foreach ($les in $dayObj.lessons) {
        $subjectName = ($les.subject_name).Trim()
        if (-not $subjectName) { continue }
        if (-not $subjectIds.ContainsKey($subjectName)) {
            $sid = New-Id
            $subjectIds[$subjectName] = $sid
            $subjects += @{ id = $sid; name = $subjectName }
        }
        $bt = $les.begin_time
        $et = $les.end_time
        $start = ""
        $end = ""
        if ($bt -is [string]) {
            if ($bt -match "T") { $start = $bt.Split("T")[1].Substring(0,5) } else { $start = $bt.Substring(0,5) }
        } elseif ($bt -is [datetime]) { $start = $bt.ToString("HH:mm") }
        if ($et -is [string]) {
            if ($et -match "T") { $end = $et.Split("T")[1].Substring(0,5) } else { $end = $et.Substring(0,5) }
        } elseif ($et -is [datetime]) { $end = $et.ToString("HH:mm") }
        if (-not $start) { continue }
        if (-not $end -or $end -le $start) {
            $hh = [int]$start.Split(":")[0]; $mm = [int]$start.Split(":")[1]
            $total = $hh*60 + $mm + 45
            $end = "{0:D2}:{1:D2}" -f ([math]::Floor($total/60)), ($total % 60)
        }
        $lessons += @{
            id = (New-Id)
            subjectId = $subjectIds[$subjectName]
            day = $dayIdx
            type = "Урок"
            start = $start
            end = $end
            room = ""
            homework = ""
            done = $false
        }
    }
}

$state = @{ subjects = $subjects; lessons = $lessons }

$outPath = if ($env:MESH_OUTPUT) { $env:MESH_OUTPUT } else { "mesh-from-mesh.json" }
$json = $state | ConvertTo-Json -Depth 6
[System.IO.File]::WriteAllText($outPath, $json, (New-Object System.Text.UTF8Encoding($false)))

Write-Host "Сохранено: $($lessons.Count) занятий, $($subjects.Count) предметов -> $outPath"
Write-Host "Теперь в «Меше» нажмите «Открыть копию» и выберите этот файл."
