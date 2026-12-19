# Web only. Single attempt, never hangs up a session. Run with pwsh.
[CmdletBinding()]
param([switch]$Rollback,[switch]$CheckOnly)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$live=Join-Path $root 'releases/latent-20261214-live'
$bundle=Get-Content -LiteralPath "$root/docs/world-duration/files.json" -Raw | ConvertFrom-Json
$patch=Join-Path $root 'patches/world-duration.patch'
$base='http://127.0.0.1:8870'
$from,$to='before','after'
if ($Rollback) { $from,$to=$to,$from }

function Assert-WorldFiles($side) {
    if ((Get-FileHash -LiteralPath $patch).Hash -ne $bundle.patch) { throw 'Patch has changed' }
    foreach ($file in $bundle.files) {
        if ($file.name -notmatch '^(app/(conversation|engine|media|native_worker|pipeline)\.py|static/(index\.html|settings\.js|i18n\.js))$') { throw 'Unexpected file' }
        if ((Get-FileHash -LiteralPath "$live/$($file.name)").Hash -ne $file.$side) {
            throw "Unexpected $side source $($file.name)"
        }
    }
}
function Invoke-WorldPatch($side,[switch]$Check) {
    $flags=@()
    if ($side -eq 'before') { $flags+='--reverse' }
    if ($Check) { $flags+='--check' }
    git -c core.autocrlf=false apply --whitespace=nowarn @flags $patch
    if ($LASTEXITCODE) { throw 'Patch did not apply' }
}
function Assert-WorldIdle {
    $h=Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 10
    if ($h.release -ne 'latent-20261214-live' -or $h.handoff -ne 'latent' -or $h.selftest) { throw 'Unexpected service' }
    $busy=@(Get-NetTCPConnection -ErrorAction Stop | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) sessions=$($h.active_sessions) sleeping=$($h.tela.sleeping) busy=$($busy.Count)"
    if ($null -eq $h.active_sessions -or $h.active_sessions -ne 0 -or !$h.tela.sleeping -or $busy.Count) { throw 'Busy, leaving service untouched' }
    return $h
}
function Start-WorldWeb {
    # The WMI launcher keeps the server independent of the invoking shell.
    $startup=New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow=[uint16]0 }
    $job=Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine=('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f (Get-Command pwsh.exe).Source,$live)
        CurrentDirectory=$live
        ProcessStartupInformation=$startup
    }
    if ($job.ReturnValue) { throw "Launcher creation failed $($job.ReturnValue)" }
    Write-Host "Independent launcher $($job.ProcessId)"
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h=Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 15
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    if ($h.release -ne $initial.release -or $h.selftest -or $h.asr_error -or $h.handoff -ne 'latent' -or
        $h.resolution -ne $resolution -or $h.audio -ne $initial.audio -or $h.postprocess -ne $initial.postprocess -or
        $h.conversation.language_targets.Count -ne 9) { throw 'Unexpected Web health' }
    Write-Host "$(Get-Date -Format o) healthy $($h.release) $($h.resolution) $($h.postprocess) LLM=$($h.llm.ok)"
}
Push-Location $root
$mutex=[Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked=$false
try {
    $locked=$mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent deployment' }
    Assert-WorldFiles $from
    Invoke-WorldPatch $to -Check
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    $initial=Assert-WorldIdle
    $protected=Get-FileHash -LiteralPath "$live/state/current.json","$live/runtime/engine.json"
    $owner=Get-FileHash -LiteralPath "$live/runtime/web-8870.owner.json"
    $cfg=Get-Content -LiteralPath "$live/runtime/engine.json" -Raw | ConvertFrom-Json
    $resolution="$($cfg.width)x$($cfg.height)"
    foreach ($f in $protected) { Write-Host "Before $($f.Hash) $($f.Path)" }
    if ($CheckOnly) { return }
    Start-Sleep -Seconds 4
    Assert-WorldFiles $from
    foreach ($f in @($protected)+$owner) {
        if ((Get-FileHash -LiteralPath $f.Path).Hash -ne $f.Hash) { throw "Concurrent change $($f.Path)" }
    }
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    $null=Assert-WorldIdle
    & "$live/Stop-Web.ps1" -Port 8870
    $applied=$false
    try {
        Invoke-WorldPatch $to
        $applied=$true
        Assert-WorldFiles $to
        Invoke-WorldPatch $from -Check
    } catch {
        if ($applied) { Invoke-WorldPatch $from }
        throw
    } finally {
        Start-WorldWeb
    }
    foreach ($f in $protected) {
        $hash=(Get-FileHash -LiteralPath $f.Path).Hash
        Write-Host "After  $hash $($f.Path)"
        if ($hash -ne $f.Hash) { throw "Concurrent change, left untouched $($f.Path)" }
    }
    Write-Host "Verified $to, inverse patch and unchanged state and engine"
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
    Pop-Location
}

