param([switch]$Rollback,[switch]$CheckOnly)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$live=Join-Path $root 'releases/latent-20261214-live'
$patch=Join-Path $root 'patches/playback-buffer.patch'
$manifest=Get-Content (Join-Path $root 'docs/stutter-buffer/files.json') -Raw | ConvertFrom-Json
$before=if($Rollback){'candidate'}else{'before'}
$after=if($Rollback){'before'}else{'candidate'}
function Assert-PlaybackFiles([string]$version) {
    foreach($entry in $manifest.PSObject.Properties){
        $file=Join-Path $live $entry.Name
        if((Get-FileHash -LiteralPath $file).Hash -ne $entry.Value.$version){throw "版本已变更，停止操作 $file"}
    }
}
function Assert-PlaybackInactive {
    $state=Invoke-RestMethod http://127.0.0.1:8870/api/health -TimeoutSec 10
    if($state.active_sessions -ne 0 -or !$state.tela.sleeping -or $state.release -ne 'latent-20261214-live' -or
       $state.session_timeout_s -ne 300 -or $state.selftest -or $state.handoff -ne 'latent'){
        throw '8870 正在使用、引擎未休眠或版本不符'
    }
}
Push-Location $root
$mutex=[System.Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked=$false
try {
    $locked=$mutex.WaitOne(0)
    if(!$locked){throw 'Another restart is in progress'}
    $flags=@()
    if($Rollback){$flags+='-R'}
    Assert-PlaybackFiles $before
    git -c core.autocrlf=false apply --check @flags $patch
    if($LASTEXITCODE){throw '补丁校验失败'}
    Assert-PlaybackInactive
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    if(Get-NetTCPConnection -State Listen -LocalPort 8766 -ErrorAction SilentlyContinue){throw 'Engine still in use'}
    if($CheckOnly){return}
    Start-Sleep -Seconds 2
    Assert-PlaybackFiles $before
    Assert-PlaybackInactive
    & "$live/Stop-Web.ps1" -Port 8870
    try {
        Assert-PlaybackFiles $before
        git -c core.autocrlf=false apply @flags $patch
        if($LASTEXITCODE){throw '应用补丁失败'}
        Assert-PlaybackFiles $after
    } finally {
        & "$live/Start-Web.ps1"
    }
    Invoke-RestMethod http://127.0.0.1:8870/api/health | Select-Object release,active_sessions,session_timeout_s,handoff,silent_idle,latent_handoff,tela
} finally {
    if($locked){$mutex.ReleaseMutex()}
    $mutex.Dispose()
    Pop-Location
}
