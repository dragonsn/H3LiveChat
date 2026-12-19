#requires -Version 7
[CmdletBinding()]
param([switch]$CheckOnly,[switch]$Rollback)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$live="$root\releases\latent-20261214-live"
$bundle="$root\docs\world-continuity-20261218\wait"
$manifest=Get-Content "$bundle\manifest.json" -Raw | ConvertFrom-Json -AsHashtable
# Limit inverse deployment to the verified jump-fix release.
$continuity=(Get-Content "$bundle\..\manifest.json" -Raw | ConvertFrom-Json -AsHashtable).after
foreach($name in $continuity.Keys){
    if($name.StartsWith('app/')){
        if((Get-FileHash "$live\$name").Hash -ne $continuity[$name]){throw "Continuity backend changed $name"}
    }elseif($manifest.before[$name] -ne $continuity[$name]){throw "Wrong rollback target $name"}
}
$from=$manifest.before
$to=$manifest.after
$flags=@()
if($Rollback){$from,$to=$to,$from; $flags=@('-R')}
$routes=[ordered]@{'static/player.js'='/static/player.js';'static/app.js'='/static/app.js';'static/index.html'='/';'static/v2.html'='/v2/'}
$work=Join-Path 'C:\H3lab_perf\continuity1218\wait\deploy' ([guid]::NewGuid().ToString('N'))
$base='http://127.0.0.1:8870'
function Get-ProtectedHashes {
    $items=@(Get-Item "$live\runtime\engine.json","$live\runtime\web-8870.owner.json","$live\static\speech-stream.js","$live\static\settings.js")
    $items+=@(Get-ChildItem "$live\state" -File -Recurse -Force)
    $items+=@(Get-ChildItem "$live\app" -File -Filter '*.py')
    return (($items | Sort-Object FullName | Get-FileHash | ForEach-Object {"$($_.Hash) $($_.Path)"}) -join [Environment]::NewLine)
}
function Assert-WorldIdle {
    $h=Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 5
    Write-Host "$(Get-Date -Format o) active_sessions=$($h.active_sessions) release=$($h.release) pid=$ownerPid"
    if($null -eq $h.active_sessions -or $h.active_sessions -ne 0 -or $h.release -ne 'latent-20261214-live' -or $h.selftest){throw '8870 is not idle'}
}
function Assert-WorldFiles($dir,$hashes){
    foreach($f in $routes.Keys){
        if((Get-FileHash "$dir\$f").Hash -ne $hashes[$f]){throw "Hash mismatch $dir\$f"}
    }
}
function Set-WorldFile($dir,$f){
    $target="$live\$f"
    $tmp="$target.$([guid]::NewGuid().ToString('N')).tmp"
    Copy-Item -LiteralPath "$dir\$f" -Destination $tmp
    [IO.File]::Move($tmp,$target,$true)
}
function Test-WorldHttp($hashes){
    foreach($f in $routes.Keys){
        $r=Invoke-WebRequest ($base+$routes[$f]) -DisableKeepAlive -TimeoutSec 5
        $r.RawContentStream.Position=0
        $sha=(Get-FileHash -InputStream $r.RawContentStream).Hash
        if($sha -ne $hashes[$f]){throw "HTTP mismatch $f"}
        Write-Host "HTTP $f $sha"
    }
}
function Invoke-WorldPatch($dir,$options,$expected){
    Push-Location $dir
    try {
        & git -c core.autocrlf=false apply --no-index --whitespace=nowarn @options "$bundle\release.patch"
        if($LASTEXITCODE){throw 'Patch failed'}
        Assert-WorldFiles $dir $expected
    } finally {Pop-Location}
}
$mutex=[Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked=$false
try {
    $locked=$mutex.WaitOne(0)
    if(!$locked){throw 'Concurrent deployment'}
    $ownerPid=(Get-Content "$live\runtime\web-8870.owner.json" -Raw|ConvertFrom-Json).pid
    $protected=Get-ProtectedHashes
    Assert-WorldFiles $live $from
    foreach($folder in 'before','target','roundtrip'){
        New-Item -ItemType Directory -Path "$work\$folder\static" -Force | Out-Null
    }
    foreach($f in $routes.Keys){
        Copy-Item -LiteralPath "$live\$f" -Destination "$work\before\$f"
        Copy-Item -LiteralPath "$work\before\$f" -Destination "$work\target\$f"
    }
    Assert-WorldFiles "$work\before" $from
    Invoke-WorldPatch "$work\target" $flags $to
    foreach($f in $routes.Keys){Copy-Item -LiteralPath "$work\target\$f" -Destination "$work\roundtrip\$f"}
    $inverse=@('-R')
    if($Rollback){$inverse=@()}
    Invoke-WorldPatch "$work\roundtrip" $inverse $from
    Write-Host "Patch and inverse verified. Rollback=$Rollback Backup=$work\before"
    $protected.Split([Environment]::NewLine,[StringSplitOptions]::RemoveEmptyEntries) | Where-Object { $_ -match 'engine\.json|[\\/]state[\\/]' } | ForEach-Object { Write-Host "Protected $_" }
    $protected | Set-Content "$work\protected.txt"
    Test-WorldHttp $from
    $listener=Get-NetTCPConnection -LocalPort 8870 -State Listen
    # The venv launcher is the direct parent of the listening interpreter on Windows.
    $process=Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    if(!$process -or ($process.ProcessId -ne $ownerPid -and $process.ParentProcessId -ne $ownerPid)){throw 'Owner changed'}
    Write-Host "Listener=$($process.ProcessId) owner=$ownerPid"
    if($CheckOnly){Write-Host 'CheckOnly. No live writes.';return}
    Assert-WorldIdle
    Assert-WorldFiles $live $from
    if((Get-ProtectedHashes) -ne $protected){throw 'Protected hashes changed'}
    $done=@()
    Assert-WorldIdle
    try {
        foreach($f in $routes.Keys){
            Set-WorldFile "$work\target" $f
            $done+=$f
        }
        Assert-WorldFiles $live $to
        Test-WorldHttp $to
        if((Get-ProtectedHashes) -ne $protected){throw 'Protected hashes changed'}
        if((Get-NetTCPConnection -LocalPort 8870 -State Listen).OwningProcess -ne $process.ProcessId){throw 'Listener changed'}
        Write-Host "$(Get-Date -Format o) OK. Same owner, engine, state, backend, settings and speech stream."
    } catch {
        foreach($f in $done){Set-WorldFile "$work\before" $f}
        Assert-WorldFiles $live $from
        throw
    }
} finally {
    if($locked){$mutex.ReleaseMutex()}
    $mutex.Dispose()
}
