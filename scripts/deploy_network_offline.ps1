[CmdletBinding()]
param([switch]$CheckOnly,[switch]$Rollback)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = "$root\releases\latent-20261214-live"
$patch = "$root\docs\stutter-network-20261218\deep\offline.patch"
$file = "$live\static\speech-stream.js"
$base = 'http://127.0.0.1:8870'
$old='F222BE4C2CB9A11F7391EBC514B6727EAC405E59245643D11C1E24CEF5DB619E'
$new='7E6F104D261161945436F6F16D86C0852EF69159A7D9A8BAEA839A3CFDE100B3'
$flags=@()
if ($Rollback) { $flags=@('-R'); $old,$new=$new,$old }
$work = Join-Path 'C:\H3lab_perf\net1218\deploy' ([guid]::NewGuid().ToString('N'))
function Assert-OfflineIdle {
    $h=Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 10
    Write-Host "$(Get-Date -Format o) active_sessions=$($h.active_sessions) release=$($h.release)"
    if($null -eq $h.active_sessions -or $h.active_sessions -ne 0 -or $h.release -ne 'latent-20261214-live' -or $h.selftest){ throw 'Not idle' }
}
function Get-OfflineHashes {
    $files=@((Get-Item "$live\runtime\engine.json"))+@(Get-ChildItem "$live\state" -File -Force -Recurse)
    return (($files|Sort-Object FullName|Get-FileHash|ForEach-Object {"$($_.Hash) $($_.Path)"}) -join [Environment]::NewLine)
}
$mutex = [Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked=$mutex.WaitOne(0)
    if(!$locked){throw 'Concurrent deployment'}
    if ((Get-FileHash $file).Hash -ne $old){throw 'Unexpected release'}
    New-Item -ItemType Directory -Path $work | Out-Null
    Copy-Item $file "$work\backup.js"
    Copy-Item $file "$work\speech-stream.js"
    Push-Location $work
    try {
        & git -c core.autocrlf=false apply --no-index --whitespace=nowarn @flags $patch
        if ($LASTEXITCODE -or (Get-FileHash "$work\speech-stream.js").Hash -ne $new){throw 'Patch mismatch'}
    } finally { Pop-Location }
    Write-Host "Staged $new backup $work\backup.js"
    $initial=Get-OfflineHashes
    Write-Host $initial
    Assert-OfflineIdle
    if($CheckOnly){return}
    Assert-OfflineIdle
    if((Get-FileHash $file).Hash -ne $old -or (Get-OfflineHashes) -ne $initial){throw 'Changed during check'}
    $tmp="$file.$([guid]::NewGuid().ToString('N')).tmp"
    Copy-Item "$work\speech-stream.js" $tmp
    [System.IO.File]::Move($tmp,$file,$true)
    $r=Invoke-WebRequest "$base/static/speech-stream.js?v=20261218-net2" -DisableKeepAlive -TimeoutSec 10
    $r.RawContentStream.Position=0
    if((Get-FileHash -InputStream $r.RawContentStream).Hash -ne $new -or (Get-OfflineHashes) -ne $initial){throw 'Verify HTTP and protected hashes'}
    Write-Host "HTTP $new protected hashes unchanged"
} finally {
    if($locked){$mutex.ReleaseMutex()}
    $mutex.Dispose()
}
