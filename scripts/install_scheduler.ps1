<#
建立 Windows 工作排程器的兩個排程工作：TW-Sector-Intraday（盤中每10分鐘，2026-11-04 起每輪推上網站）、
TW-Sector-DailyClose（收盤 17:00）。見 docs/scheduler.md §10。

用法：以系統管理員權限開 PowerShell，執行：
    .\scripts\install_scheduler.ps1

只建立排程工作，不會立即執行 main.py，也不會動 Git。
#>

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = (Get-Command python).Source
# 2026-09-08：改用同資料夾的 pythonw.exe（無主控台視窗版本）取代 python.exe，
# 排程每15分鐘觸發一次、6小時內共24次，用一般python.exe每次都會跳出一個終端機
# 視窗，非常擾人（Cody反映過）。這兩支排程模式(intraday/close)全程只用logging
# 寫檔(logs/scheduler.log)，沒有print()到stdout（test-notify那個互動用的例外，
# 但那支是Cody自己在終端機手動打指令執行，不受這裡影響），改pythonw.exe安全。
$PythonwPath = Join-Path (Split-Path -Parent $PythonPath) "pythonw.exe"
if (-not (Test-Path $PythonwPath)) {
    Write-Warning "找不到 $PythonwPath，退回用 python.exe（排程觸發時會跳出終端機視窗）"
    $PythonwPath = $PythonPath
}
$RunnerPath = Join-Path $ProjectRoot "scripts\run_scheduled.py"

if (-not (Test-Path $RunnerPath)) {
    Write-Error "找不到 $RunnerPath，請確認在專案根目錄執行，且 scripts/run_scheduled.py 已存在"
    exit 1
}

# ── 盤中監控 ──────────────────────────────────────────────
$IntradayAction = New-ScheduledTaskAction -Execute $PythonwPath `
    -Argument "`"$RunnerPath`" intraday" -WorkingDirectory $ProjectRoot

# New-ScheduledTaskTrigger -Once + -Repetition* 只會在建立當天重複觸發，之後永遠不再
# 觸發（-Once 本質上就是單次時間觸發，Repetition 只套用在那一次觸發的區間內）。
# -Daily/-Weekly trigger 又直接拒絕 -RepetitionInterval/-RepetitionDuration 參數，
# 所以先建一個會每天重複觸發的 -Weekly trigger，再把 -Once trigger 產生的 Repetition
# 物件接到它身上，讓「每天 09:00 開始、每15分鐘重複6小時」變成每個交易日都會發生。
# 2026-09-07：重複時長從4h45m(09:00-13:45)拉長到6h(09:00-15:00)，配合
# run_scheduled.py::is_market_hours()同步拉長的視窗，13:30 TWSE正式收盤後到15:00
# 收盤摘要之間不再是空窗期，多一層監控緩衝（intraday模式冪等，訊號沒變不會重複通知）。
$IntradayTrigger = New-ScheduledTaskTrigger -Weekly `
    -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "09:00"
$rep = (New-ScheduledTaskTrigger -Once -At "09:00" `
    -RepetitionInterval (New-TimeSpan -Minutes 10) `
    -RepetitionDuration (New-TimeSpan -Hours 6)).Repetition
$IntradayTrigger.Repetition = $rep

$IntradaySettings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun

Register-ScheduledTask -TaskName "TW-Sector-Intraday" `
    -Action $IntradayAction -Trigger $IntradayTrigger -Settings $IntradaySettings `
    -Description "台股盤中更新並推上網站，每10分鐘執行一次（09:00-15:00）" -Force

Write-Host "已建立 TW-Sector-Intraday"

# ── 收盤更新 ──────────────────────────────────────────────
$CloseAction = New-ScheduledTaskAction -Execute $PythonwPath `
    -Argument "`"$RunnerPath`" close" -WorkingDirectory $ProjectRoot

$CloseTrigger = New-ScheduledTaskTrigger -Weekly `
    -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "17:00"

$CloseSettings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun

Register-ScheduledTask -TaskName "TW-Sector-DailyClose" `
    -Action $CloseAction -Trigger $CloseTrigger -Settings $CloseSettings `
    -Description "台股收盤每日更新，週一至週五 17:00 執行（三大法人公布後）" -Force

Write-Host "已建立 TW-Sector-DailyClose"

# ── 集保更新（2026-10-26 加）──────────────────────────────
# 集保資料日（通常週五）的資料隔天才公布，收盤版推薦拿不到；補集保，有比收盤版新就重跑推薦，
# 多出新訊號或有撤回才發 Telegram。每天 20:00（含週末：週五集保多半週末公布，Cody 前一天晚上就要看到）
# ＋平日 08:00 保險。沒有新集保時本身不做事，多跑無妨。集保新一週約 20～35 分鐘（逾時上限 50 分鐘）。
$PreopenAction = New-ScheduledTaskAction -Execute $PythonwPath `
    -Argument "`"$RunnerPath`" preopen" -WorkingDirectory $ProjectRoot

# 2026-10-29 加 22:00、23:30：證交所外資持股（MI_QFIIS）常常 20:00 還沒公布（10/28 20:00 等不到、10/27 23:16 才有），
# 已發布過或資料沒到齊時本身不做事，多跑無妨。
# 2026-11-01 加 23:45：每日報告的期限，下一個交易日前一晚資料還沒齊就發暫定版（recommend/publish.py past_deadline）。
$PreopenTriggers = @(
    (New-ScheduledTaskTrigger -Daily -At "20:00"),
    (New-ScheduledTaskTrigger -Daily -At "22:00"),
    (New-ScheduledTaskTrigger -Daily -At "23:30"),
    (New-ScheduledTaskTrigger -Daily -At "23:45"),
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "08:00")
)

$PreopenSettings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun

Register-ScheduledTask -TaskName "TW-Sector-Preopen" `
    -Action $PreopenAction -Trigger $PreopenTriggers -Settings $PreopenSettings `
    -Description "台股個股推薦發布（籌碼／集保到齊才發），每天 20:00、22:00、23:30、23:45＋週一至週五 08:00 執行" -Force

Write-Host "已建立 TW-Sector-Preopen"

# ── 開盤前訊息（2026-12-06 加）──────────────────────────────
# 交易日 08:00 發台指期夜盤＋美股＋台積電 ADR 折溢價。不跑 main.py、不寫 DB、幾秒就跑完；
# 非交易日、已過 09:00（睡過頭補跑）、今天已發過，本身不做事。
# 08:15、08:30 是送失敗的重試（2026-12-06 Debugger 🟡：只有 08:00 一個觸發，送失敗當天就沒了）；已發過會自動跳過。
$MorningAction = New-ScheduledTaskAction -Execute $PythonwPath `
    -Argument "`"$RunnerPath`" morning" -WorkingDirectory $ProjectRoot
$MorningTrigger = @(
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "08:00"),
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "08:15"),
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "08:30")
)
$MorningSettings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

Register-ScheduledTask -TaskName "TW-Sector-Morning" `
    -Action $MorningAction -Trigger $MorningTrigger -Settings $MorningSettings `
    -Description "台股開盤前訊息（夜盤＋美股＋台積電 ADR），週一至週五 08:00（08:15、08:30 失敗重試）" -Force

Write-Host "已建立 TW-Sector-Morning"
Write-Host ""
Write-Host "驗收步驟（docs/scheduler.md §11.2）："
Write-Host "  1. python scripts/run_scheduled.py test-notify   （手機應收到測試訊息）"
Write-Host "  2. python scripts/run_scheduled.py intraday      （確認不產生 git commit）"
Write-Host "  3. Get-ScheduledTask -TaskName TW-Sector-* | Format-List"
