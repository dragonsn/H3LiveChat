#requires -Version 7
[CmdletBinding()]
param([switch]$CheckOnly, [switch]$Rollback, [switch]$Flex)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = "$root\releases\latent-20261214-live"
$package = "$root\docs\reply-fail-20261218"
if ($Flex) { $package = Join-Path $package 'flex' }
$work = Join-Path "$root\runtime\reply-fail-20261218\deploy" ([guid]::NewGuid().ToString('N'))
$base = 'http://127.0.0.1:8870'
$versions = Get-Content "$package\manifest.json" -Raw | ConvertFrom-Json -AsHashtable
$from, $to = 'before', 'after'
if ($Rollback) { $from, $to = $to, $from }
$files = @('app/conversation.py', 'app/director.py')

function Assert-ReplyFiles($dir, $version) {
    foreach ($file in $files) {
        if ((Get-FileHash -LiteralPath "$dir\$file").Hash -ne $versions[$version][$file]) {
            throw "Unexpected $version hash for $dir\$file"
        }
    }
}

function Copy-ReplyFiles($source, $dest, $version) {
    Assert-ReplyFiles $source $version
    foreach ($file in $files) {
        $target = "$dest\$file"
        $tmp = "$target.$([guid]::NewGuid().ToString('N')).tmp"
        Copy-Item -LiteralPath "$source\$file" -Destination $tmp
        [IO.File]::Move($tmp, $target, $true)
    }
    Assert-ReplyFiles $dest $version
}

function Get-ReplyProtected {
    $items = @(Get-ChildItem "$live\state","$live\static" -File -Recurse -Force)
    $items += @(Get-ChildItem "$live\app" -File -Filter '*.py' | Where-Object { "app/$($_.Name)" -notin $files })
    $items += @(Get-Item "$live\runtime\engine.json","$live\bin\tela-live7-split.exe","$live\characters\characters.json",
                         "$live\Start-Web.ps1","$live\Stop-Web.ps1")
    ($items | Sort-Object FullName | Get-FileHash | ForEach-Object { "$($_.Hash) $($_.Path.Substring($live.Length+1))" }) -join [Environment]::NewLine
}

function Assert-ReplyIdle {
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
    return $h
}

function Start-ReplyWeb {
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine=('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f (Get-Command pwsh.exe).Source,$live)
        CurrentDirectory=$live
        ProcessStartupInformation=$startup
    }
    if ($job.ReturnValue) { throw "Launch failed $($job.ReturnValue)" }
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 15
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly | Out-Host
    if ($h.release -ne $initial.release -or $h.selftest -or $h.asr_error -or !$h.microphone_enabled -or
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
    Assert-ReplyFiles $live $from
    $owner = Get-FileHash "$live\runtime\web-8870.owner.json"
    $protected = Get-ReplyProtected
    foreach ($slot in 'backup','target','trial') {
        New-Item -ItemType Directory -Path "$work\$slot\app" | Out-Null
    }
    Copy-ReplyFiles $live "$work\backup" $from
    Copy-ReplyFiles "$work\backup" "$work\target" $from
    foreach ($slot in 'target','trial') {
        $flags = @()
        if (($slot -eq 'target') -eq [bool]$Rollback) { $flags = @('-R') }
        Push-Location "$work\$slot"
        try {
            & git -c core.autocrlf=false apply --no-index --whitespace=nowarn @flags "$package\release.patch"
            if ($LASTEXITCODE) { throw "Patch failed in $slot" }
        } finally { Pop-Location }
        if ($slot -eq 'target') { Copy-ReplyFiles "$work\target" "$work\trial" $to }
    }
    Assert-ReplyFiles "$work\trial" $from
    Write-Host "Verified $from -> $to -> $from. Backup $work\backup"
    $protected | Set-Content "$work\protected.txt"
    Write-Host $protected
    $initial = Assert-ReplyIdle
    if ($CheckOnly) { Write-Host 'CheckOnly. Live files untouched.'; return }
    Start-Sleep -Seconds 3
    $null = Assert-ReplyIdle
    Assert-ReplyFiles $live $from
    if ((Get-FileHash $owner.Path).Hash -ne $owner.Hash -or (Get-ReplyProtected) -ne $protected) {
        throw 'Owner or protected files changed'
    }
    & "$live\Stop-Web.ps1" -Port 8870
    try {
        Copy-ReplyFiles "$work\target" $live $to
    } catch {
        Copy-ReplyFiles "$work\backup" $live $from
        throw
    } finally {
        Start-ReplyWeb
    }
    Assert-ReplyFiles $live $to
    foreach ($route in @{'/'='index.html'; '/v2/'='v2.html'; '/static/app.js'='app.js'}.GetEnumerator()) {
        $res = Invoke-WebRequest "$base$($route.Key)" -DisableKeepAlive -TimeoutSec 10
        $res.RawContentStream.Position = 0
        $hash = (Get-FileHash -InputStream $res.RawContentStream).Hash
        if ($hash -ne (Get-FileHash "$live\static\$($route.Value)").Hash) { throw "Unexpected HTTP $($route.Key)" }
        Write-Host "HTTP $($route.Key) $hash"
    }
    if ((Get-ReplyProtected) -ne $protected) { throw 'Protected files changed' }
    Write-Host "Verified $to. All protected hashes unchanged."
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
