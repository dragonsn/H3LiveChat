[CmdletBinding()]
param([switch]$CheckOnly,[switch]$Rollback,[switch]$Deep)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = "$root\releases\latent-20261214-live"
$base = 'http://127.0.0.1:8870'
$package = "$root\docs\stutter-network-20261218"
$names = @('app/server.py','app/native_worker.py','static/app.js','static/player.js','static/speech-stream.js','static/index.html','static/v2.html')
$assetVersion = '20261218-net1'
if ($Deep) {
    $package = Join-Path $package 'deep'
    $names = @($names | Where-Object { $_ -ne 'app/native_worker.py' })
    $assetVersion = '20261218-net2'
}
$versions = Get-Content -Raw "$package\manifest.json" | ConvertFrom-Json -AsHashtable
$bundle = Join-Path 'C:\H3lab_perf\net1218\deploy' ([guid]::NewGuid().ToString('N'))
$old,$new = 'before','after'
if ($Rollback) { $old,$new = $new,$old }
function Assert-NetworkFiles($dir,$version) {
    foreach ($name in $names) {
        $path = Join-Path $dir $name
        if ((Get-FileHash -LiteralPath $path).Hash -ne $versions[$version][$name]) { throw "Changed file $path" }
    }
}
function Copy-NetworkFiles($source,$dest,$version) {
    Assert-NetworkFiles $source $version
    foreach ($name in $names) {
        $target = Join-Path $dest $name
        $tmp = "$target.$([guid]::NewGuid().ToString('N')).tmp"
        Copy-Item -LiteralPath "$source\$name" -Destination $tmp
        [System.IO.File]::Move($tmp,$target,$true)
    }
    Assert-NetworkFiles $dest $version
}
function Assert-NetworkProtected {
    foreach ($file in $protected) {
        if ((Get-FileHash -LiteralPath $file.Path).Hash -ne $file.Hash) { throw "Changed $($file.Path)" }
    }
    if (@(Get-ChildItem "$live\state" -Recurse -Force -File).Count -ne $state.Count) { throw 'State list changed' }
}
function Assert-NetworkPage($route,$hash) {
    $r = Invoke-WebRequest "$base$route" -DisableKeepAlive -TimeoutSec 10
    $r.RawContentStream.Position = 0
    if ((Get-FileHash -InputStream $r.RawContentStream).Hash -ne $hash) { throw "Unexpected HTTP $route" }
    Write-Host "HTTP $route $hash"
}
function Get-NetworkIdle {
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly | Out-Host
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
function Start-NetworkWeb {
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

    Assert-NetworkFiles $live $old
    foreach ($slot in @('before','after','trial')) {
        New-Item -ItemType Directory "$bundle\$slot\app","$bundle\$slot\static" | Out-Null
    }
    Copy-NetworkFiles $live "$bundle\$old" $old
    Copy-NetworkFiles $live "$bundle\$new" $old
    $flags = @()
    if ($Rollback) { $flags = @('-R') }
    Push-Location "$bundle\$new"
    try {
        & git -c core.autocrlf=false apply --no-index --whitespace=nowarn @flags "$package\release.patch"
        if ($LASTEXITCODE) { throw 'Patch failed in staging' }
    } finally { Pop-Location }
    foreach ($slot in @($old,$new,$old)) { Copy-NetworkFiles "$bundle\$slot" "$bundle\trial" $slot }
    Write-Host "Staged install and rollback verified. Backup at $bundle\$old"
    $state = @(Get-ChildItem "$live\state" -Recurse -Force -File)
    $protected = @($state | Get-FileHash)
    if ($Deep) { $protected += Get-FileHash -LiteralPath "$live\app\native_worker.py" }
    foreach ($name in 'runtime/engine.json','app/media.py','app/pipeline.py','app/engine.py',
                       'static/settings.js','static/app.css','static/pcm-worklet.js','Start-Web.ps1','Stop-Web.ps1') {
        $protected += Get-FileHash -LiteralPath "$live\$name"
    }
    foreach ($file in $protected) { Write-Host "$($file.Hash) $($file.Path)" }
    $owner = Get-FileHash "$live\runtime\web-8870.owner.json"
    Assert-NetworkPage '/' $versions[$old]['static/index.html']
    Assert-NetworkPage '/v2/' $versions[$old]['static/v2.html']
    $initial = Get-NetworkIdle
    if ($CheckOnly) { return }
    Start-Sleep -Seconds 3
    if ((Get-FileHash $owner.Path).Hash -ne $owner.Hash) { throw 'Web owner changed' }
    Assert-NetworkFiles $live $old
    Assert-NetworkProtected
    $null = Get-NetworkIdle
    Assert-NetworkProtected
    & "$live\Stop-Web.ps1" -Port 8870
    try {
        Copy-NetworkFiles "$bundle\$new" $live $new
    } catch {
        Copy-NetworkFiles "$bundle\$old" $live $old
        throw
    } finally {
        Start-NetworkWeb
    }
    Assert-NetworkPage '/' $versions[$new]['static/index.html']
    Assert-NetworkPage '/v2/' $versions[$new]['static/v2.html']
    foreach ($name in 'static/app.js','static/player.js','static/speech-stream.js') {
        Assert-NetworkPage "/${name}?v=$assetVersion" $versions[$new][$name]
    }
    Assert-NetworkFiles $live $new
    Assert-NetworkProtected
    Write-Host 'Protected hashes and state file list unchanged'
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
