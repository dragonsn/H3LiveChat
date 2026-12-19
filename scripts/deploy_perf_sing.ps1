[CmdletBinding()]
param([switch]$CheckOnly,[switch]$Rollback)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = "$root\releases\latent-20261214-live"
$base = 'http://127.0.0.1:8870'
$package = "$root\docs\perf-sing-optimized-20261218"
$versions = Get-Content -Raw "$package\manifest.json" | ConvertFrom-Json -AsHashtable
$names = @('app/pipeline.py','static/v2.html','static/player.js','static/speech-stream.js')
$bundle = Join-Path 'C:\H3lab_perf\sing1218\deploy' ([guid]::NewGuid().ToString('N'))
$old,$new = 'before','after'
if ($Rollback) { $old,$new = $new,$old }
function Assert-SongFiles($dir,$version) {
    foreach ($name in $names) {
        $path = Join-Path $dir $name
        if ((Get-FileHash -LiteralPath $path).Hash -ne $versions[$version][$name]) { throw "Changed file $path" }
    }
}
function Copy-SongFiles($source,$dest,$version) {
    Assert-SongFiles $source $version
    foreach ($name in $names) {
        Copy-Item -LiteralPath "$source\$name" -Destination "$dest\$name"
    }
    Assert-SongFiles $dest $version
}
function Assert-SongProtected {
    foreach ($file in $protected) {
        if ((Get-FileHash -LiteralPath $file.Path).Hash -ne $file.Hash) { throw "Changed $($file.Path)" }
    }
    if (@(Get-ChildItem "$live\state" -Recurse -Force -File).Count -ne $state.Count) { throw 'State list changed' }
}
function Assert-SongPage($route,$hash) {
    $r = Invoke-WebRequest "$base$route" -DisableKeepAlive -TimeoutSec 10
    $r.RawContentStream.Position = 0
    if ((Get-FileHash -InputStream $r.RawContentStream).Hash -ne $hash) { throw "Unexpected HTTP $route" }
    Write-Host "HTTP $route $hash"
}
function Get-SongIdle {
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
    $h = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 15
    $busy = @(Get-NetTCPConnection | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) active_sessions=$($h.active_sessions) sleeping=$($h.tela.sleeping) busy=$($busy.Count)"
    if ($h.release -ne 'latent-20261214-live' -or $h.handoff -ne 'latent' -or $h.selftest -or
        $null -eq $h.active_sessions -or $h.active_sessions -ne 0 -or !$h.tela.sleeping -or $busy.Count) {
        throw 'Expected idle Web and sleeping Tela'
    }
    return $h
}
function Start-SongWeb {
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine=('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f (Get-Command pwsh.exe).Source,$live)
        CurrentDirectory=$live
        ProcessStartupInformation=$startup
    }
    if ($job.ReturnValue) { throw "Launch failed $($job.ReturnValue)" }
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 15
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
    if ($h.release -ne $initial.release -or $h.asr_error -or !$h.microphone_enabled -or $h.selftest -or
        $h.resolution -ne $initial.resolution -or $h.reanchor.binary -ne $initial.reanchor.binary -or
        $h.handoff -ne $initial.handoff -or $h.audio -ne $initial.audio) { throw 'Unexpected health' }
    Write-Host "Healthy $($h.release) $($h.resolution) active_sessions=$($h.active_sessions)"
}
$mutex = [Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked = $mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent deployment' }

    Assert-SongFiles $live $old
    foreach ($slot in @('before','after','trial')) {
        New-Item -ItemType Directory "$bundle\$slot\app","$bundle\$slot\static" | Out-Null
    }
    Copy-SongFiles $live "$bundle\$old" $old
    Copy-SongFiles $live "$bundle\$new" $old
    $flags = @()
    if ($Rollback) { $flags = @('-R') }
    Push-Location "$bundle\$new"
    try {
        & git -c core.autocrlf=false apply --no-index --whitespace=nowarn @flags "$package\release.patch"
        if ($LASTEXITCODE) { throw 'Patch failed in staging' }
    } finally { Pop-Location }
    foreach ($slot in @($old,$new,$old)) { Copy-SongFiles "$bundle\$slot" "$bundle\trial" $slot }
    Write-Host "Staged install and rollback verified. Backup at $bundle\$old"
    $state = @(Get-ChildItem "$live\state" -Recurse -Force -File)
    $protected = @($state | Get-FileHash)
    foreach ($name in 'runtime/engine.json','app/native_worker.py','app/server.py','static/index.html',
                       'static/app.js','static/app.css','static/pcm-worklet.js','Start-Web.ps1','Stop-Web.ps1') {
        $protected += Get-FileHash -LiteralPath "$live\$name"
    }
    foreach ($file in $protected) { Write-Host "$($file.Hash) $($file.Path)" }
    $homeHash = (Get-FileHash "$live\static\index.html").Hash
    $owner = Get-FileHash "$live\runtime\web-8870.owner.json"
    Assert-SongPage '/' $homeHash
    Assert-SongPage '/v2/' $versions[$old]['static/v2.html']
    $initial = Get-SongIdle
    if ($CheckOnly) { return }
    Start-Sleep -Seconds 3
    if ((Get-FileHash $owner.Path).Hash -ne $owner.Hash) { throw 'Web owner changed' }
    Assert-SongFiles $live $old
    Assert-SongProtected
    $null = Get-SongIdle
    & "$live\Stop-Web.ps1" -Port 8870
    try {
        Copy-SongFiles "$bundle\$new" $live $new
    } catch {
        Copy-SongFiles "$bundle\$old" $live $old
        throw
    } finally {
        Start-SongWeb
    }
    Assert-SongPage '/' $homeHash
    Assert-SongPage '/v2/' $versions[$new]['static/v2.html']
    foreach ($name in 'static/player.js','static/speech-stream.js') {
        Assert-SongPage "/${name}?v=20261218-sing" $versions[$new][$name]
    }
    Assert-SongFiles $live $new
    Assert-SongProtected
    Write-Host 'Protected hashes and state file list unchanged'
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
