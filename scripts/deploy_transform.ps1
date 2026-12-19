# Web only. Refuse to switch while any session, socket or GPU engine is active.
[CmdletBinding()]
param([switch]$Rollback, [switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = Join-Path $root 'releases/latent-20261214-live'
$manifest = Get-Content -Raw -LiteralPath "$root/docs/transform/files.json" | ConvertFrom-Json
$patch = "$root/patches/transform.patch"
$health = 'http://127.0.0.1:8870/api/health'
$from = if ($Rollback) {'after'} else {'before'}
$to = if ($Rollback) {'before'} else {'after'}

function Assert-TransformFiles([string]$version) {
    if ((Get-FileHash -LiteralPath $patch).Hash -ne $manifest.patch) { throw 'Patch changed' }
    foreach ($file in $manifest.files) {
        $path = Join-Path $live $file.name
        if ($file.name -notmatch '^app/[a-z_]+\.py$') { throw 'Unexpected path' }
        if (!$file.$version) {
            if (Test-Path -LiteralPath $path) { throw "Expected absent $path" }
        } elseif ((Get-FileHash -LiteralPath $path).Hash -ne $file.$version) {
            throw "Unexpected $version source $($file.name)"
        }
    }
}

function Invoke-TransformPatch([string]$version,[switch]$Check) {
    $flags = @()
    if ($version -eq 'before') { $flags += '--reverse' }
    if ($Check) { $flags += '--check' }
    git -c core.autocrlf=false apply --whitespace=nowarn @flags $patch
    if ($LASTEXITCODE) { throw 'Patch failed' }
}

function Assert-TransformIdle {
    $h = Invoke-RestMethod $health -DisableKeepAlive -TimeoutSec 10
    $sockets = @(Get-NetTCPConnection -ErrorAction Stop | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) sessions=$($h.active_sessions) sleeping=$($h.tela.sleeping) sockets=$($sockets.Count)"
    if ($h.release -ne 'latent-20261214-live' -or $h.selftest -or $h.handoff -ne 'latent' -or
        $h.active_sessions -ne 0 -or !$h.tela.sleeping -or $sockets.Count) { throw 'Busy or unexpected service' }
}

function Start-TransformWeb {
    # WMI owns the hidden launcher, so exiting the caller's job cannot reap Web.
    $shell = (Get-Command pwsh.exe).Source
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = ('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f $shell,$live)
        CurrentDirectory = $live
        ProcessStartupInformation = $startup
    }
    if ($job.ReturnValue) { throw "Independent launch failed $($job.ReturnValue)" }
    Write-Host "Independent launcher $($job.ProcessId)"
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h = Invoke-RestMethod $health -DisableKeepAlive -TimeoutSec 15
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    if ($h.release -ne 'latent-20261214-live' -or $h.selftest -or $h.handoff -ne 'latent' -or
        $h.asr_error -or $h.postprocess -ne 'color-soft-v2' -or $h.audio -ne 'generate' -or
        $h.resolution -ne '320x512') { throw 'Check Web health' }
    if (!$Rollback) {
        $roles = Invoke-RestMethod 'http://127.0.0.1:8870/api/characters' -DisableKeepAlive
        $shot = Invoke-RestMethod 'http://127.0.0.1:8870/api/director' -DisableKeepAlive
        if ($roles.id -notcontains 'einstein' -or @($h.conversation.language_targets).Count -ne 9 -or $shot.preset -ne 'einstein') {
            throw 'Role catalogue check failed'
        }
    }
    Write-Host "Verified $($h.release) $($h.resolution) $($h.handoff) $($h.audio) $($h.postprocess) LLM=$($h.llm.ok)"
}

Push-Location $root
$mutex = New-Object System.Threading.Mutex($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked = $mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent Web deployment' }
    Assert-TransformFiles $from
    Invoke-TransformPatch $to -Check
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    Assert-TransformIdle
    if ($CheckOnly) { return }
    $state = (Get-FileHash -LiteralPath "$live/state/current.json").Hash
    $owner = (Get-FileHash -LiteralPath "$live/runtime/web-8870.owner.json").Hash
    Write-Host "Before $state"
    Start-Sleep -Seconds 4
    Assert-TransformFiles $from
    Assert-TransformIdle
    if ((Get-FileHash -LiteralPath "$live/state/current.json").Hash -ne $state) { throw 'Concurrent update' }
    if ((Get-FileHash -LiteralPath "$live/runtime/web-8870.owner.json").Hash -ne $owner) { throw 'Web owner changed' }
    & "$live/Stop-Web.ps1" -Port 8870
    $changed = $false
    try {
        Invoke-TransformPatch $to
        $changed = $true
        Assert-TransformFiles $to
        Invoke-TransformPatch $from -Check
    } catch {
        if ($changed) { Invoke-TransformPatch $from }
        throw
    } finally {
        Start-TransformWeb
    }
    $after = (Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Write-Host "After  $after"
    if ($after -ne $state) { Write-Warning 'Concurrent state change, left untouched' }
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
    Pop-Location
}
