[CmdletBinding()]
param([switch]$CheckOnly,[switch]$Rollback)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = "$root\releases\latent-20261214-live"
$base = 'http://127.0.0.1:8870'
$package = "$root\docs\perf-reserve-toggle-20261218"
$versions = Get-Content -Raw "$package\manifest.json" | ConvertFrom-Json -AsHashtable
$names = @('static/app.css','static/i18n.js','static/settings.js','static/app.js','static/index.html','static/v2.html')
$bundle = Join-Path 'C:\H3lab_perf\reserve1218\deploy' ([guid]::NewGuid().ToString('N'))
$old,$new = 'before','after'
if ($Rollback) { $old,$new = $new,$old }
function Assert-ReserveFiles($dir,$version) {
    foreach ($name in $names) {
        $path = Join-Path $dir $name
        if ((Get-FileHash -LiteralPath $path).Hash -ne $versions[$version][$name]) { throw "Changed file $path" }
    }
}
function Copy-ReserveFiles($source,$dest,$version) {
    Assert-ReserveFiles $source $version
    foreach ($name in $names) {
        $target = Join-Path $dest $name
        $tmp = "$target.$([guid]::NewGuid().ToString('N')).tmp"
        Copy-Item -LiteralPath "$source\$name" -Destination $tmp
        [System.IO.File]::Move($tmp,$target,$true)
    }
    Assert-ReserveFiles $dest $version
}
function Assert-ReserveProtected {
    foreach ($file in $protected) {
        if ((Get-FileHash -LiteralPath $file.Path).Hash -ne $file.Hash) { throw "Changed $($file.Path)" }
    }
    if (@(Get-ChildItem "$live\state" -Recurse -Force -File).Count -ne $state.Count) { throw 'State list changed' }
}
function Assert-ReservePage($route,$hash) {
    $r = Invoke-WebRequest "$base$route" -DisableKeepAlive -TimeoutSec 10
    $r.RawContentStream.Position = 0
    if ((Get-FileHash -InputStream $r.RawContentStream).Hash -ne $hash) { throw "Unexpected HTTP $route" }
    Write-Host "HTTP $route $hash"
}
function Assert-ReserveIdle {
    $h = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 15
    Write-Host "$(Get-Date -Format o) release=$($h.release) active_sessions=$($h.active_sessions)"
    if ($h.release -ne 'latent-20261214-live' -or $h.selftest -or
        $null -eq $h.active_sessions -or $h.active_sessions -ne 0) {
        throw 'Expected idle live Web on 8870'
    }
}
$mutex = [Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked = $mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent deployment' }

    Assert-ReserveFiles $live $old
    foreach ($slot in @('before','after','trial')) {
        New-Item -ItemType Directory "$bundle\$slot\static" | Out-Null
    }
    Copy-ReserveFiles $live "$bundle\$old" $old
    Copy-ReserveFiles $live "$bundle\$new" $old
    $flags = @()
    if ($Rollback) { $flags = @('-R') }
    Push-Location "$bundle\$new"
    try {
        & git -c core.autocrlf=false apply --no-index --whitespace=nowarn @flags "$package\release.patch"
        if ($LASTEXITCODE) { throw 'Patch failed in staging' }
    } finally { Pop-Location }
    foreach ($slot in @($old,$new,$old)) { Copy-ReserveFiles "$bundle\$slot" "$bundle\trial" $slot }
    Write-Host "Staged install and rollback verified. Backup at $bundle\$old"
    $state = @(Get-ChildItem "$live\state" -Recurse -Force -File)
    $protected = @($state | Get-FileHash)
    foreach ($name in 'runtime/engine.json','runtime/web-8870.owner.json','app/pipeline.py','app/native_worker.py',
                       'app/server.py','static/player.js','static/speech-stream.js') {
        $protected += Get-FileHash -LiteralPath "$live\$name"
    }
    foreach ($file in $protected) { Write-Host "$($file.Hash) $($file.Path)" }
    Assert-ReservePage '/' $versions[$old]['static/index.html']
    Assert-ReservePage '/v2/' $versions[$old]['static/v2.html']
    Assert-ReserveIdle
    if ($CheckOnly) { return }
    Start-Sleep -Seconds 2
    Assert-ReserveFiles $live $old
    Assert-ReserveProtected
    Assert-ReserveIdle
    try {
        Copy-ReserveFiles "$bundle\$new" $live $new
        Assert-ReservePage '/' $versions[$new]['static/index.html']
        Assert-ReservePage '/v2/' $versions[$new]['static/v2.html']
        foreach ($name in $names[0..3]) {
            Assert-ReservePage ("/{0}?v=20261218-reserve1" -f $name) $versions[$new][$name]
        }
        Assert-ReserveProtected
    } catch {
        Copy-ReserveFiles "$bundle\$old" $live $old
        throw
    }
    Write-Host 'Protected hashes and state file list unchanged. No restart.'
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
