param([switch]$Rollback,[switch]$CheckOnly,[switch]$VerifyFiles)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$live=Join-Path $root 'releases/latent-20261214-live'
$patch=Join-Path $root 'patches/stutter-net3.patch'
$manifest=Get-Content (Join-Path $root 'docs/stutter-second-segment/net3-files.json') -Raw | ConvertFrom-Json
$from=if($Rollback){'candidate'}else{'original'}
$to=if($Rollback){'original'}else{'candidate'}
function Assert-NetworkFiles([string]$version) {
    if ((Get-FileHash -LiteralPath $patch).Hash -ne $manifest.patch) {throw 'Patch digest changed'}
    foreach ($row in $manifest.files) {
        if ($row.name -notmatch '^(app|static)/[A-Za-z0-9_-]+\.(py|js|html)$') {throw 'Manifest path outside release source'}
        $path=Join-Path $live $row.name
        $digest=if(Test-Path -LiteralPath $path){(Get-FileHash -LiteralPath $path).Hash}else{$null}
        if($digest -ne $row.$version){throw "Release drift in $($row.name). No blind overwrite."}
    }
}
function Assert-NetworkIdle {
    $status=Invoke-RestMethod http://127.0.0.1:8870/api/health -TimeoutSec 5
    if($status.release -ne 'latent-20261214-live' -or $status.active_sessions -ne 0 -or
       $status.tela.sleeping -ne $true -or $status.selftest -or $status.handoff -ne 'latent' -or
       $status.session_timeout_s -ne 300){
        throw 'Busy or unexpected service on 8870'
    }
    Write-Host (Get-Date -Format s) 'active_sessions=0 sleeping=true'
}
function Invoke-NetworkPatch([string]$target,[switch]$DryRun) {
    $flags=@()
    if($target -eq 'original'){$flags+='-R'}
    if($DryRun){$flags+='--check'}
    git -c core.autocrlf=false apply --whitespace=nowarn @flags $patch
    if($LASTEXITCODE){throw 'git apply failed'}
}
Push-Location $root
$mutex=New-Object System.Threading.Mutex($false,'Local\H3LiveChat-Web-8870')
$locked=$false
try {
    $locked=$mutex.WaitOne(0)
    if(!$locked){throw 'Concurrent Web restart'}
    Assert-NetworkFiles $from
    Invoke-NetworkPatch $to -DryRun
    Write-Host "Verified $from and $to patch"
    if($VerifyFiles){return}
    $stateHash=(Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Assert-NetworkIdle
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    if(Get-NetTCPConnection -State Listen -LocalPort 8766 -ErrorAction SilentlyContinue){throw 'Tela still running'}
    if($CheckOnly){return}
    Start-Sleep -Seconds 2
    if(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {
        $_.CommandLine -match '(measure_continuity|bench_continuity|measure_playback_buffer)\.py'
    }){throw 'Queued QA session'}
    Assert-NetworkFiles $from
    Assert-NetworkIdle
    & "$live/Stop-Web.ps1" -Port 8870
    try {
        Assert-NetworkFiles $from
        Invoke-NetworkPatch $to
        Assert-NetworkFiles $to
    } finally {
        & "$live/Start-Web.ps1"
    }
    $status=Invoke-RestMethod http://127.0.0.1:8870/api/health -TimeoutSec 15
    $entry=(Invoke-WebRequest http://127.0.0.1:8870/ -TimeoutSec 8 -UseBasicParsing).Content
    $build=if($Rollback){'20261215-net2'}else{'20261215-net3'}
    if(!$entry.Contains($build) -or $status.asr_error -or $status.session_timeout_s -ne 300 -or
       $status.selftest -or $status.handoff -ne 'latent'){throw 'Restarted Web did not pass post-flight checks'}
    $status|Select-Object release,active_sessions,session_timeout_s,handoff,silent_idle,continuous_idle,after_speech_idle
    Assert-NetworkFiles $to
    foreach ($row in $manifest.files) {
        if ($row.name -notin 'static/app.js','static/player.js','static/speech-stream.js' -or !$row.$to) {continue}
        $http = Invoke-WebRequest ("http://127.0.0.1:8870/"+$row.name) -UseBasicParsing -TimeoutSec 8
        $sha = [Security.Cryptography.SHA256]::Create()
        try {
            $bytes = $http.RawContentStream.ToArray()
            $hash = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-','')
            if ($hash -ne $row.$to) {throw "Served file mismatch $($row.name)"}
        } finally {$sha.Dispose()}
    }
    Invoke-NetworkPatch $from -DryRun
    if((Get-FileHash -LiteralPath "$live/state/current.json").Hash -ne $stateHash){
        throw 'State changed during restart. Review activity before any follow-up.'
    }
    Write-Host "Verified $build, served scripts, reverse patch and unchanged state"
} finally {
    if($locked){$mutex.ReleaseMutex()}
    $mutex.Dispose()
    Pop-Location
}
