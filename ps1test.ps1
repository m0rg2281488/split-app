$ErrorActionPreference = 'Stop'
$log = Join-Path $env:TEMP 'ps1test.log'
$old = Join-Path $PSScriptRoot 'Сплит.exe'
function Say($m) { $m | Out-File -FilePath $log -Append -Encoding utf8 }
Say "begin old=$old"
Start-Sleep -Seconds 1
Say "sleep done, exists=$(Test-Path -LiteralPath $old)"
try {
  Start-Process -FilePath $old
  Say "start-process ok"
} catch {
  Say ("start-process FAILED: " + $_.Exception.Message)
}
Start-Sleep -Seconds 3
Say "children:"
Get-Process | Where-Object { $_.ProcessName -like '*плит*' } | ForEach-Object { Say ("pid " + $_.Id) }
Say "end"
Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue
