# Manage only this installation's current-user Windows Task Scheduler entry.
[CmdletBinding()]
param([ValidateSet('Install','Pause','Resume','Status','TestGuard','Uninstall')][string]$Mode = 'Status')
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$taskName = 'Naukri Morning'
$worker = Join-Path $PSScriptRoot '.venv\Scripts\pythonw.exe'
$cli = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$arguments = '-E -s -B -m naukri daily'
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$folder = $service.GetFolder('\')
$task = $null
try { $task = $folder.GetTask($taskName) }
catch { if ($_.Exception.HResult -ne -2147024894) { throw } }
if ($null -ne $task) {
    $actions = $task.Definition.Actions
    if ($actions.Count -ne 1 -or $actions.Item(1).Path -ne $worker -or
        $actions.Item(1).Arguments -ne $arguments -or $actions.Item(1).WorkingDirectory -ne $PSScriptRoot) {
        throw 'A different task already has this name. No changes made.'
    }
}
if ($Mode -in @('Install','Resume','TestGuard')) {
    if ([TimeZoneInfo]::Local.Id -ne 'India Standard Time') { throw 'Set Windows to India Standard Time first.' }
    foreach ($p in @($worker,$cli,(Join-Path $PSScriptRoot 'private\session.json'))) {
        if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { throw 'Run Sign-in.cmd first.' }
    }
    Push-Location -LiteralPath $PSScriptRoot
    try {
        & $cli -E -s -B -c "import playwright.sync_api, naukri.site, naukri.report"
        if ($LASTEXITCODE -ne 0) { throw 'Missing Python dependencies.' }
        & $cli -E -s -B -m naukri ready
        if ($LASTEXITCODE -ne 0) { throw 'App check failed.' }
    } finally { Pop-Location }
}
if ($Mode -eq 'Install') {
    $start = (Get-Date).Date.AddHours(8)
    $boundary = $start.ToString("yyyy-MM-dd'T'HH:mm:ss",[Globalization.CultureInfo]::InvariantCulture)
    $escapedPath = [System.Security.SecurityElement]::Escape($worker)
    $escapedDir = [System.Security.SecurityElement]::Escape($PSScriptRoot)
    $definition = @"
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Naukri Automation. Once per IST date from 08:00 until midnight. Catch up at sign-in, unlock or wake. Re-upload the approved resume, then apply only to matching direct listings. See Reports in the app folder.</Description></RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <Repetition><Interval>PT15M</Interval><Duration>PT16H</Duration><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <StartBoundary>$boundary</StartBoundary><Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
    <LogonTrigger><Enabled>true</Enabled><Delay>PT30S</Delay><UserId>$sid</UserId></LogonTrigger>
    <SessionStateChangeTrigger><Enabled>true</Enabled><Delay>PT30S</Delay><UserId>$sid</UserId><StateChange>SessionUnlock</StateChange></SessionStateChangeTrigger>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Subscription>&lt;QueryList&gt;&lt;Query Id="0" Path="System"&gt;&lt;Select Path="System"&gt;*[System[(Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1) or (Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=507)]]&lt;/Select&gt;&lt;/Query&gt;&lt;/QueryList&gt;</Subscription>
      <Delay>PT30S</Delay>
    </EventTrigger>
  </Triggers>
  <Principals><Principal id="Candidate">
    <UserId>$sid</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>
  </Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable><RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand><Enabled>true</Enabled><Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle><WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT4H10M</ExecutionTimeLimit><Priority>7</Priority>
  </Settings>
  <Actions Context="Candidate">
    <Exec><Command>$escapedPath</Command><Arguments>$arguments</Arguments><WorkingDirectory>$escapedDir</WorkingDirectory></Exec>
  </Actions>
</Task>
"@
    $flags = if ($null -eq $task) { 2 } else { 4 }
    # Validate the XML before registering. Logon type 3 uses only the signed-in user.
    $null = $folder.RegisterTask($taskName,$definition,1,$sid,$null,3,$null)
    $task = $folder.RegisterTask($taskName,$definition,$flags,$sid,$null,3,$null)
}
if ($null -eq $task) { throw 'Naukri Morning is not installed.' }
if ($Mode -eq 'Uninstall') {
    if ($task.State -eq 4) { throw 'Wait for the active run to finish before uninstalling.' }
    $folder.DeleteTask($taskName, 0)
    Write-Output 'Removed the schedule. Local history, settings and reports remain in this folder.'
    return
}
if ($Mode -eq 'Pause') { $task.Enabled = $false }
if ($Mode -eq 'Resume') { $task.Enabled = $true }
if ($Mode -eq 'TestGuard') {
    # This diagnostic must never invoke the live worker, even after 08:00.
    $triggers = $task.Definition.Triggers
    $calendar = $triggers.Item(1)
    if ($triggers.Count -ne 4 -or $calendar.Type -ne 2 -or $calendar.StartBoundary -notmatch 'T08:00:00' -or
        $calendar.Repetition.Duration -ne 'PT16H' -or $calendar.Repetition.Interval -ne 'PT15M' -or
        $triggers.Item(2).Type -ne 9 -or $triggers.Item(3).Type -ne 11 -or $triggers.Item(4).Type -ne 0) {
        throw 'The registered schedule is inconsistent. Reinstall this task.'
    }
    Push-Location -LiteralPath $PSScriptRoot
    try {
        & $cli -E -s -B -c "from naukri.run import now, scheduled_time; assert all(scheduled_time(now().replace(hour=h)) == (h >= 8) for h in range(24))"
        if ($LASTEXITCODE -ne 0) { throw 'The daily window failed validation.' }
    } finally { Pop-Location }
}
$task = $folder.GetTask($taskName)
[PSCustomObject]@{
    Name=$task.Name; Enabled=$task.Enabled; NextRun=$task.NextRunTime; LastRun=$task.LastRunTime;
    Result=$task.LastTaskResult; State=$task.State; Triggers=$task.Definition.Triggers.Count
    MaximumRunTime=$task.Definition.Settings.ExecutionTimeLimit
} | Format-List
