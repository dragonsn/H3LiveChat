# Run with pwsh. Only change the reviewed files for latent-20261214-live.
[CmdletBinding()]
param([switch]$Rollback,[switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = Join-Path $root 'releases\latent-20261214-live'
$work = 'C:\H3lab048\reanchor-live-20261217'
$bundle = Join-Path $root 'docs\reanchor-20261217\live'
$files = Get-Content -Raw -LiteralPath "$bundle\files.json" | ConvertFrom-Json
$url = 'http://127.0.0.1:8870/api/health'
$from,$to = 'backup','stage'
if ($Rollback) { $from,$to = $to,$from }
$names = @('app/engine.py','app/handoff.py','app/idle.py','app/native_worker.py',
           'app/refresh.py','app/server.py','static/app.js','static/index.html',
           'Start-Web.ps1','live-latent.ps1','bin/tela-live7-split.exe')
if ($files.Count -ne $names.Count -or (Compare-Object $names $files.name)) { throw 'Unexpected manifest' }

function Get-ReleasePath($name) {
    if ($name -eq 'live-latent.ps1') { return (Join-Path $PSScriptRoot $name) }
    return (Join-Path $live $name)
}
function Assert-ReleaseFile($path,$expected) {
    if (!$expected) {
        if (Test-Path -LiteralPath $path) { throw "Expected absent file $path" }
    } elseif ((Get-FileHash -LiteralPath $path).Hash -ne $expected) { throw "SHA-256 mismatch $path" }
}
function Assert-Bundle {
    foreach ($file in $files) {
        foreach ($side in 'backup','stage') {
            Assert-ReleaseFile "$work\$side\$($file.name)" $file.$side
        }
        Assert-ReleaseFile (Get-ReleasePath $file.name) $file.$from
    }
    Assert-ReleaseFile "$live\bin\tela-live7-anchor.exe" 'C9F9EE80CE04226E8CAD3CBFCCA97A9ED5629388E167123D411604991F83E6D9'
}
function Set-Bundle($side) {
    foreach ($file in $files) {
        $dst = Get-ReleasePath $file.name
        if ($file.$side) {
            Copy-Item -LiteralPath "$work\$side\$($file.name)" -Destination $dst -Force
        } elseif (Test-Path -LiteralPath $dst) {
            if ($file.name -notin 'app/refresh.py','bin/tela-live7-split.exe') { throw "Unexpected new file $dst" }
            Assert-ReleaseFile $dst $file.stage
            Remove-Item -LiteralPath $dst
        }
        Assert-ReleaseFile $dst $file.$side
    }
}
function Get-IdleRelease {
    $health = Invoke-RestMethod $url -DisableKeepAlive -TimeoutSec 15
    $busy = @(Get-NetTCPConnection -ErrorAction Stop | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) active_sessions=$($health.active_sessions) sleeping=$($health.tela.sleeping) busy=$($busy.Count)"
    if ($null -eq $health.active_sessions -or $health.active_sessions -ne 0 -or
        !$health.tela.sleeping -or $busy.Count -or $health.release -ne 'latent-20261214-live' -or
        $health.selftest -or $health.handoff -ne 'latent') { throw 'Need idle 8870 with sleeping Tela. No active call will be stopped.' }
    return $health
}
function Start-ReleaseWeb($side) {
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow=[uint16]0 }
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine=('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f (Get-Command pwsh.exe).Source,$live)
        CurrentDirectory=$live
        ProcessStartupInformation=$startup
    }
    if ($job.ReturnValue) { throw "Web launcher creation failed $($job.ReturnValue)" }
    Write-Host "Independent launcher $($job.ProcessId)"
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h=Invoke-RestMethod $url -DisableKeepAlive -TimeoutSec 15
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
    if ($h.release -ne $initial.release -or $h.selftest -or $h.asr_error -or $h.handoff -ne 'latent' -or
        $h.resolution -ne $initial.resolution -or $h.postprocess -ne $initial.postprocess -or
        $h.audio -ne $initial.audio) { throw 'Unexpected Web health' }
    if ($side -eq 'stage' -and (!$h.reanchor.enabled -or $h.reanchor.mode -ne 'pulse' -or
        !$h.reanchor.split -or $h.reanchor.binary -ne 'tela-live7-split.exe')) { throw 'Wrong reanchor mode' }
    if ($side -eq 'backup' -and $h.reanchor) { throw 'Expected original Web' }
    Write-Host "$(Get-Date -Format o) ready $side $($h.resolution) llm=$($h.llm.ok) mode=$($h.reanchor.mode) split=$($h.reanchor.split) binary=$($h.reanchor.binary)"
}
$mutex=[Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked=$false
try {
    $locked=$mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent deployment' }
    Assert-Bundle
    $protected=Get-FileHash -LiteralPath "$live\runtime\engine.json","$live\state\current.json"
    foreach ($item in $protected) { Write-Host "Before $($item.Hash) $($item.Path)" }
    $owner=Get-FileHash -LiteralPath "$live\runtime\web-8870.owner.json"
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
    $initial=Get-IdleRelease
    if ($CheckOnly) { return }
    Start-Sleep -Seconds 2
    Assert-Bundle
    foreach ($item in @($protected)+$owner) { Assert-ReleaseFile $item.Path $item.Hash }
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
    $null=Get-IdleRelease
    & "$live\Stop-Web.ps1" -Port 8870
    try {
        Set-Bundle $to
        Start-ReleaseWeb $to
    } catch {
        $failure=$_
        Write-Warning "Switch failed: $failure"
        if (Get-NetTCPConnection -LocalPort 8870 -State Listen -ErrorAction SilentlyContinue) {
            $null=Get-IdleRelease
            & "$live\Stop-Web.ps1" -Port 8870
        }
        Set-Bundle $from
        Start-ReleaseWeb $from
        throw $failure
    }
    foreach ($item in $protected) {
        Assert-ReleaseFile $item.Path $item.Hash
        Write-Host "After $($item.Hash) $($item.Path)"
    }
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
