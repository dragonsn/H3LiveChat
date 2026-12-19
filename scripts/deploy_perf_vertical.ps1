# Run with pwsh. Both directions keep all runtime preferences and state in place.
[CmdletBinding()]
param([switch]$Rollback, [switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = Join-Path $root 'releases/latent-20261214-live'
$store = Join-Path $root 'runtime/perf-vertical-20261216-1825'
$manifest = Join-Path $root 'docs/perf-20261216/deploy-vertical/files.json'
$health = 'http://127.0.0.1:8870/api/health'
$from, $to = 'before', 'after'
if ($Rollback) { $from, $to = $to, $from }
function Get-FileDigest([string]$file) { (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash }
if ((Get-FileDigest $manifest) -ne '17AB07C8A83835D50E8132F8BC1EF6FBF57E1E3C6777A978300C78D341A0D1AE') {
    throw 'Unexpected vertical manifest'
}
$files = Get-Content -Raw -LiteralPath $manifest | ConvertFrom-Json
function Assert-VerticalFiles($dir,$side) {
    foreach ($f in $files) {
        if ((Get-FileDigest "$dir/$($f.name)") -ne $f.$side) { throw "$side mismatch $dir/$($f.name)" }
    }
}
function Set-VerticalFiles($side) {
    foreach ($f in $files) {
        $target = "$live/$($f.name)"
        $stage = "$target.vertical-$([guid]::NewGuid()).tmp"
        [IO.File]::Copy("$store/$side/$($f.name)",$stage)
        if ((Get-FileDigest $stage) -ne $f.$side) { throw "Copy failed $target" }
        [IO.File]::Move($stage,$target,$true)
    }
    Assert-VerticalFiles $live $side
}
function Assert-VerticalIdle {
    $h = Invoke-RestMethod $health -DisableKeepAlive -TimeoutSec 12
    $busy = @(Get-NetTCPConnection -ErrorAction Stop | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) sessions=$($h.active_sessions) sleeping=$($h.tela.sleeping) busy=$($busy.Count)"
    if ($h.release -ne 'latent-20261214-live' -or $h.selftest -or $h.handoff -ne 'latent' -or
        $h.active_sessions -ne 0 -or !$h.tela.sleeping -or $busy.Count) { throw 'Busy or unexpected service' }
    return $h
}
function Start-VerticalWeb {
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow=[uint16]0 }
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = ('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f (Get-Command pwsh.exe).Source,$live)
        CurrentDirectory = $live
        ProcessStartupInformation = $startup
    }
    if ($job.ReturnValue) { throw "Independent launch failed $($job.ReturnValue)" }
    Write-Host "Independent launcher $($job.ProcessId)"
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h = Invoke-RestMethod $health -DisableKeepAlive -TimeoutSec 15
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    if ($h.release -ne $initial.release -or $h.handoff -ne 'latent' -or $h.selftest -or $h.asr_error -or
        $h.resolution -ne $resolution -or $h.postprocess -ne $initial.postprocess -or $h.audio -ne $initial.audio -or
        $h.continuous_idle.fps -ne 16 -or $h.after_speech_idle.fps -ne 16 -or $h.silent_idle.fps -ne 16) {
        throw 'Unexpected health after startup'
    }
    Write-Host "$(Get-Date -Format o) $($h.release) resolution=$($h.resolution) sessions=$($h.active_sessions) LLM=$($h.llm.ok)"
}
$mutex = [Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked = $mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent deployment' }
    foreach ($side in 'before','after') { Assert-VerticalFiles "$store/$side" $side }
    Assert-VerticalFiles $live $from
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    $initial = Assert-VerticalIdle
    $protected = @("$live/runtime/engine.json","$live/state/current.json")
    $hashes = Get-FileHash -LiteralPath $protected
    $cfg = Get-Content -Raw -LiteralPath $protected[0] | ConvertFrom-Json
    $resolution = "$($cfg.width)x$($cfg.height)"
    foreach ($f in $hashes) { Write-Host "$($f.Hash) $($f.Path)" }
    Write-Host "Verified $from -> $to"
    if ($CheckOnly) { return }
    Start-Sleep -Seconds 3
    Assert-VerticalFiles $live $from
    $null = Assert-VerticalIdle
    foreach ($f in $hashes) {
        if ((Get-FileDigest $f.Path) -ne $f.Hash) { throw "Concurrent change $($f.Path)" }
    }
    & "$live/Stop-Web.ps1" -Port 8870
    try {
        Set-VerticalFiles $to
        Start-VerticalWeb
    } catch {
        $failure = $_
        if (Get-NetTCPConnection -State Listen -LocalPort 8870 -ErrorAction SilentlyContinue) {
            $null = Assert-VerticalIdle
            & "$live/Stop-Web.ps1" -Port 8870
        }
        Set-VerticalFiles $from
        Start-VerticalWeb
        throw $failure
    }
    foreach ($f in $hashes) {
        if ((Get-FileDigest $f.Path) -ne $f.Hash) { throw "Changed externally, left untouched $($f.Path)" }
    }
    Write-Host "Verified $to and unchanged configuration and state"
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
