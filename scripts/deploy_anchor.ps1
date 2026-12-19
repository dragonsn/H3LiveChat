# Only switch the verified live-7 Web release while both services are idle.
[CmdletBinding()]
param([switch]$CheckOnly, [switch]$Rollback, [switch]$RestartOnly)
$ErrorActionPreference = 'Stop'
if ($Rollback -and $RestartOnly) { throw 'Choose rollback or restart' }
$root = Split-Path $PSScriptRoot -Parent
$live = Join-Path $root 'releases/latent-20261214-live'
$patch = Join-Path $root 'patches/anchor-web.patch'
$manifest = Get-Content -Raw -LiteralPath "$root/docs/anchor-toggle/files.json" | ConvertFrom-Json
$exe = Join-Path $root 'tools/live-7-anchor/build/tela.exe'
$dest = Join-Path $live 'bin/tela-live7-anchor.exe'
$source = if ($Rollback -or $RestartOnly) {'anchor'} else {'base'}
$target = if ($Rollback) {'base'} else {'anchor'}

function Assert-AnchorFiles([string]$version) {
    if ((Get-FileHash -LiteralPath $patch).Hash -ne $manifest.web.patch) { throw 'Web patch changed' }
    foreach ($row in $manifest.web.files) {
        if ($row.name -notmatch '^(app/[a-z_]+\.py|static/(index\.html|app\.css))$') { throw 'Unexpected path' }
        if ((Get-FileHash -LiteralPath "$live/$($row.name)").Hash -ne $row.$version) {
            throw "Unexpected $version source at $($row.name)"
        }
    }
    if ($version -eq 'anchor' -and (Get-FileHash -LiteralPath $dest).Hash -ne $manifest.exe) {
        throw 'Unexpected Anchor binary'
    }
    if ((Get-FileHash -LiteralPath "$live/bin/tela-live7.exe").Hash -ne 'FB6BF923902D71793A852B929BC441A78A2EAD715E3CB89709C9EC8A20E6535D') {
        throw 'Unexpected base binary'
    }
}

function Invoke-AnchorPatch([switch]$Reverse,[switch]$Check) {
    if ($RestartOnly) { return }
    $flags = @()
    if ($Reverse) { $flags += '-R' }
    if ($Check) { $flags += '--check' }
    git -c core.autocrlf=false apply --whitespace=nowarn @flags $patch
    if ($LASTEXITCODE) { throw 'Web patch failed' }
}

function Assert-AnchorIdle {
    $health = Invoke-RestMethod http://127.0.0.1:8870/api/health -TimeoutSec 12 -DisableKeepAlive
    if ($health.release -ne 'latent-20261214-live' -or $health.selftest -or $health.handoff -ne 'latent') {
        throw 'Unexpected server'
    }
    $sockets = @(Get-NetTCPConnection -ErrorAction Stop | Where-Object {
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen') -or
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established')
    })
    Write-Host "$(Get-Date -Format o) sessions=$($health.active_sessions) sleeping=$($health.tela.sleeping) sockets=$($sockets.Count)"
    if ($health.active_sessions -ne 0 -or !$health.tela.sleeping -or $sockets.Count) {
        throw 'Occupied. No restart.'
    }
}

Push-Location $root
$mutex = New-Object System.Threading.Mutex($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked = $mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent restart' }
    Assert-AnchorFiles $source
    Invoke-AnchorPatch -Reverse:$Rollback -Check
    if ($target -eq 'anchor' -and !$RestartOnly -and (Get-FileHash -LiteralPath $exe).Hash -ne $manifest.exe) {
        throw 'Candidate build mismatch'
    }
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    Assert-AnchorIdle
    if ($CheckOnly) { return }
    if ($target -eq 'anchor' -and !(Test-Path -LiteralPath $dest)) {
        [IO.File]::Copy($exe,$dest,$false)
    }
    if ($target -eq 'anchor' -and (Get-FileHash -LiteralPath $dest).Hash -ne $manifest.exe) {
        throw 'Unexpected installed binary'
    }
    $current = (Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Write-Host "Before $current"
    Start-Sleep -Seconds 3
    Assert-AnchorFiles $source
    Assert-AnchorIdle
    & "$live/Stop-Web.ps1" -Port 8870
    $changed = $false
    try {
        Invoke-AnchorPatch -Reverse:$Rollback
        $changed = !$RestartOnly
        Assert-AnchorFiles $target
    } catch {
        if ($changed) { Invoke-AnchorPatch -Reverse:(!$Rollback) }
        throw
    } finally {
        $env:H3_SELFTEST='0'
        $env:H3_HANDOFF='latent'
        # Let the verified engine.py choose its matching binary, even after rollback.
        $env:H3_HANDOFF_TELA=$null
        & "$live/Start-Web.ps1"
    }
    $health = Invoke-RestMethod http://127.0.0.1:8870/api/health -TimeoutSec 15 -DisableKeepAlive
    $after = (Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Write-Host "After  $after"
    $health | Select-Object release,active_sessions,handoff,postprocess,selftest,asr_error,tela,llm
    if ($health.selftest -or $health.asr_error -or $health.handoff -ne 'latent' -or
        ($env:H3_POSTPROCESS -ne '0' -and $health.postprocess -ne 'color-soft-v2')) { throw 'Check Web health' }
    if ($after -ne $current) { Write-Warning 'Director state changed concurrently. Left untouched.' }
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
    Pop-Location
}
