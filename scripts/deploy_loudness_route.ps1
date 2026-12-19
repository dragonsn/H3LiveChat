# Static files only. Both publish and rollback leave the running worker alone.
param([switch]$Rollback, [switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = Join-Path $root 'releases/latent-20261214-live'
$patch = Join-Path $root 'patches/loudness-route.patch'
$manifest = Get-Content -Raw -LiteralPath "$root/docs/loudness-route/files.json" | ConvertFrom-Json
$base = 'http://127.0.0.1:8870'
$from = if ($Rollback) {'after'} else {'before'}
$to = if ($Rollback) {'before'} else {'after'}

function Assert-AudioRouteFiles([string]$version, [switch]$Served) {
    if ((Get-FileHash -LiteralPath $patch).Hash -ne $manifest.patch) { throw 'Patch changed' }
    if ((Get-FileHash -LiteralPath "$live/static/player.js").Hash -ne $manifest.player) { throw 'Player changed' }
    foreach ($file in $manifest.files) {
        $name = $file.name
        if ($name -notin 'app.js','index.html') { throw 'Unexpected file' }
        if ((Get-FileHash -LiteralPath "$live/static/$name").Hash -ne $file.$version) {
            throw "Unexpected $version file $name"
        }
        if ($Served) {
            $url = if ($name -eq 'index.html') {"$base/"} else {"$base/static/$name"}
            $http = Invoke-WebRequest $url -UseBasicParsing -DisableKeepAlive -TimeoutSec 8
            $digest = Get-FileHash -InputStream $http.RawContentStream
            if ($digest.Hash -ne $file.$version) { throw "HTTP mismatch for $name" }
            Write-Host "Verified $name $($digest.Hash)"
        }
    }
}

function Assert-AudioRouteIdle {
    $h = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 10
    $busy = @(Get-NetTCPConnection -ErrorAction Stop | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) sessions=$($h.active_sessions) sleeping=$($h.tela.sleeping) sockets=$($busy.Count)"
    if ($h.release -ne 'latent-20261214-live' -or $h.selftest -or $h.handoff -ne 'latent' -or
        $h.active_sessions -ne 0 -or !$h.tela.sleeping -or $busy.Count) { throw 'Busy or unexpected service' }
}

function Invoke-AudioRoutePatch([string]$target, [switch]$Check) {
    $flags = @()
    if ($target -eq 'before') { $flags += '--reverse' }
    if ($Check) { $flags += '--check' }
    git -c core.autocrlf=false apply @flags $patch
    if ($LASTEXITCODE) { throw 'Patch failed' }
}

Push-Location $root
$mutex = New-Object System.Threading.Mutex($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked = $mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent Web deployment' }
    Assert-AudioRouteFiles $from -Served
    Invoke-AudioRoutePatch $to -Check
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    Assert-AudioRouteIdle
    if ($CheckOnly) { return }
    $owner = (Get-FileHash -LiteralPath "$live/runtime/web-8870.owner.json").Hash
    $state = (Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Start-Sleep -Seconds 3
    Assert-AudioRouteFiles $from
    Assert-AudioRouteIdle
    if ((Get-FileHash -LiteralPath "$live/runtime/web-8870.owner.json").Hash -ne $owner) { throw 'Web process changed' }
    if ((Get-FileHash -LiteralPath "$live/state/current.json").Hash -ne $state) { throw 'Concurrent activity' }
    Invoke-AudioRoutePatch $to
    Assert-AudioRouteFiles $to -Served
    Invoke-AudioRoutePatch $from -Check
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    if ((Get-FileHash -LiteralPath "$live/state/current.json").Hash -ne $state) {
        throw 'Concurrent state change, left untouched'
    }
    Write-Host "Verified $to, inverse patch and unchanged state $state"
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
    Pop-Location
}

