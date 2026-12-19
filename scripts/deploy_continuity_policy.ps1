#requires -Version 7
[CmdletBinding()]
param([switch]$CheckOnly, [switch]$Rollback)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = "$root\releases\latent-20261214-live"
$package = "$root\docs\continuity-policy-20261218"
$work = Join-Path "$root\runtime\continuity-policy-20261218\deploy" ([guid]::NewGuid().ToString('N'))
$base = 'http://127.0.0.1:8870'
$versions = Get-Content "$package\manifest.json" -Raw | ConvertFrom-Json -AsHashtable
$from, $to = 'before', 'after'
if ($Rollback) { $from, $to = $to, $from }
$files = @('app/director.py',
           'app/conversation.py',
           'app/dialogue.py',
           'app/playout.py',
           'app/idle.py',
           'app/native_worker.py',
           'app/server.py',
           'static/app.js',
           'static/index.html',
           'static/player.js',
           'static/v2.html')

function Assert-ContinuityFiles($dir, $version) {
    foreach ($file in $files) {
        if ((Get-FileHash -LiteralPath "$dir\$file").Hash -ne $versions[$version][$file]) {
            throw "Unexpected $version hash for $dir\$file"
        }
    }
}

function Copy-ContinuityFiles($source, $dest, $version) {
    Assert-ContinuityFiles $source $version
    foreach ($file in $files) {
        $target = "$dest\$file"
        $tmp = "$target.$([guid]::NewGuid().ToString('N')).tmp"
        Copy-Item -LiteralPath "$source\$file" -Destination $tmp
        [IO.File]::Move($tmp, $target, $true)
    }
    Assert-ContinuityFiles $dest $version
}

function Get-ContinuityProtected {
    $items = @(Get-ChildItem "$live\state" -File -Recurse -Force)
    $items += @(Get-ChildItem "$live\static" -File -Recurse -Force | Where-Object { "static/$($_.Name)" -notin $files })
    $items += @(Get-ChildItem "$live\app" -File -Filter '*.py' | Where-Object { "app/$($_.Name)" -notin $files })
    $items += @(Get-Item "$live\runtime\engine.json","$live\bin\tela-live7-split.exe","$live\characters\characters.json",
                         "$live\Start-Web.ps1","$live\Stop-Web.ps1")
    ($items | Sort-Object FullName | Get-FileHash | ForEach-Object { "$($_.Hash) $($_.Path.Substring($live.Length+1))" }) -join [Environment]::NewLine
}

function Assert-ContinuityIdle {
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly | Out-Host
    $h = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 15
    $busy = @(Get-NetTCPConnection | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) active_sessions=$($h.active_sessions) sleeping=$($h.tela.sleeping) busy=$($busy.Count)"
    if ($h.release -ne 'latent-20261214-live' -or $h.selftest -or $h.handoff -ne 'latent' -or
        $null -eq $h.active_sessions -or $h.active_sessions -ne 0 -or !$h.tela.sleeping -or $busy.Count) {
        throw '8870 is busy or the wrong release'
    }
    if ($h.reanchor.policy -ne 'all-scenes' -or $h.reanchor.world_camera -ne 2) { throw 'Unexpected world policy' }
    return $h
}

function Start-ContinuityWeb {
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine=('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f (Get-Command pwsh.exe).Source,$live)
        CurrentDirectory=$live
        ProcessStartupInformation=$startup
    }
    if ($job.ReturnValue) { throw "Launch failed $($job.ReturnValue)" }
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h = $null
    for ($i=0; $i -lt 30; $i++) {
        try { $h = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 8; break }
        catch { Start-Sleep -Milliseconds 500 }
    }
    if (!$h) { throw 'Web startup timed out' }
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly | Out-Host
    if ($h.release -ne $initial.release -or $h.selftest -or $h.asr_error -or !$h.microphone_enabled -or
        $h.reanchor.policy -ne 'all-scenes' -or $h.reanchor.world_camera -ne 2 -or
        $h.reanchor.binary -ne $initial.reanchor.binary -or $h.handoff -ne $initial.handoff -or
        $h.resolution -ne $initial.resolution -or $h.audio -ne $initial.audio -or $h.llm.model -ne $initial.llm.model) {
        throw 'Unexpected post-restart health'
    }
    Write-Host "$(Get-Date -Format o) ready=$($h.release) resolution=$($h.resolution) active_sessions=$($h.active_sessions) llm=$($h.llm.model) llm_ok=$($h.llm.ok)"
}

$mutex = [Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked = $mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent deployment' }
    Assert-ContinuityFiles $live $from
    $owner = Get-FileHash "$live\runtime\web-8870.owner.json"
    $protected = Get-ContinuityProtected
    foreach ($slot in 'backup','target','trial') {
        New-Item -ItemType Directory -Path "$work\$slot\app","$work\$slot\static" | Out-Null
    }
    Copy-ContinuityFiles $live "$work\backup" $from
    Copy-ContinuityFiles "$work\backup" "$work\target" $from
    foreach ($slot in 'target','trial') {
        $flags = @()
        if (($slot -eq 'target') -eq [bool]$Rollback) { $flags = @('-R') }
        Push-Location "$work\$slot"
        try {
            & git -c core.autocrlf=false apply --no-index --whitespace=nowarn @flags "$package\release.patch"
            if ($LASTEXITCODE) { throw "Patch failed in $slot" }
        } finally { Pop-Location }
        if ($slot -eq 'target') { Copy-ContinuityFiles "$work\target" "$work\trial" $to }
    }
    Assert-ContinuityFiles "$work\trial" $from
    Write-Host "Verified $from -> $to -> $from. Backup $work\backup"
    $protected | Set-Content "$work\protected.txt"
    $protected -split [Environment]::NewLine | Where-Object { $_ -match 'engine.json|state\\' } | Write-Host
    if ($CheckOnly) { Write-Host 'CheckOnly. Live files untouched.'; return }
    $initial = Assert-ContinuityIdle
    Start-Sleep -Seconds 3
    $null = Assert-ContinuityIdle
    Assert-ContinuityFiles $live $from
    if ((Get-FileHash $owner.Path).Hash -ne $owner.Hash -or (Get-ContinuityProtected) -ne $protected) {
        throw 'Owner or protected files changed'
    }
    # Stop-Web -CheckOnly already verified the process identity. Recheck the
    # listener, outstanding connections and session count immediately before stop.
    $listener = Get-NetTCPConnection -LocalPort 8870 -State Listen
    $expected = (Get-Content $owner.Path -Raw | ConvertFrom-Json).pid
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    if (!$process -or $process.ParentProcessId -ne $expected) { throw 'Listener changed' }
    $worker = Get-Process -Id $process.ProcessId
    $launcher = Get-Process -Id $expected
    $null = $worker.Handle
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly | Out-Host
    if ((Get-FileHash $owner.Path).Hash -ne $owner.Hash -or (Get-ContinuityProtected) -ne $protected) { throw 'Preflight changed' }
    $last = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 5
    $connections = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpConnections()
    if ($null -eq $last.active_sessions -or $last.active_sessions -ne 0 -or !$last.tela.sleeping -or
        ($connections | Where-Object { $_.LocalEndPoint.Port -eq 8870 -and $_.State -eq 'Established' }) -or
        $worker.HasExited -or $launcher.HasExited) { throw 'Session or process changed before stop' }
    Write-Host "$(Get-Date -Format o) final active_sessions=0 sleeping=True pid=$($worker.Id)"
    Stop-Process -InputObject $worker -ErrorAction Stop
    if (!$worker.WaitForExit(15000) -or !$launcher.WaitForExit(15000)) { throw 'Web exit timeout' }
    try {
        Copy-ContinuityFiles "$work\target" $live $to
    } catch {
        Copy-ContinuityFiles "$work\backup" $live $from
        throw
    } finally {
        Start-ContinuityWeb
    }
    Assert-ContinuityFiles $live $to
    foreach ($route in @{'/'='index.html'; '/v2/'='v2.html'; '/static/app.js'='app.js'; '/static/player.js'='player.js'}.GetEnumerator()) {
        $res = Invoke-WebRequest "$base$($route.Key)" -DisableKeepAlive -TimeoutSec 10
        $res.RawContentStream.Position = 0
        $hash = (Get-FileHash -InputStream $res.RawContentStream).Hash
        if ($hash -ne (Get-FileHash "$live\static\$($route.Value)").Hash) { throw "Unexpected HTTP $($route.Key)" }
        Write-Host "HTTP $($route.Key) $hash"
    }
    if ((Get-ContinuityProtected) -ne $protected) { throw 'Protected files changed' }
    (Get-ContinuityProtected) | Set-Content "$work\protected-after.txt"
    Write-Host "Verified $to. Engine, state and protected hashes unchanged. world_camera=2 policy=all-scenes"
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
