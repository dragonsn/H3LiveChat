# Run from a fresh pwsh. Recheck occupancy before every stop.
param([switch]$CheckOnly,[switch]$Rollback,[switch]$RestartOnly,[switch]$UpgradeV1,[switch]$UpgradeV2)
$ErrorActionPreference='Stop'
if(@(@($Rollback,$RestartOnly,$UpgradeV1,$UpgradeV2) | Where-Object {$_}).Count -gt 1){throw 'Choose one deployment mode'}
$root=Split-Path $PSScriptRoot -Parent
$live=Join-Path $root 'releases/latent-20261214-live'
$patch=if($UpgradeV1){Join-Path $root 'patches/tela-postprocess-v1-v2.patch'}elseif($UpgradeV2){Join-Path $root 'patches/tela-postprocess-idle-guard.patch'}else{Join-Path $root 'patches/tela-postprocess.patch'}
$manifest=Get-Content (Join-Path $root 'docs/tela-postprocess/files.json') -Raw | ConvertFrom-Json
$from=if($Rollback -or $RestartOnly){'candidate'}elseif($UpgradeV1){'v1'}elseif($UpgradeV2){'v2'}else{'original'}
$to=if($Rollback){'original'}else{'candidate'}
function Assert-ReleaseFiles([string]$version) {
    $expected=if($UpgradeV1){$manifest.upgrade}elseif($UpgradeV2){$manifest.guard}else{$manifest.patch}
    if((Get-FileHash $patch).Hash -ne $expected){throw 'Patch changed'}
    foreach($row in $manifest.files){
        if($row.name -notmatch '^app/[a-z_]+\.py$'){throw 'Unexpected source path'}
        $file=Join-Path $live $row.name
        $hash=if(Test-Path -LiteralPath $file){(Get-FileHash $file).Hash}else{$null}
        if($hash -ne $row.$version){throw "Release changed at $file"}
    }
}
function Test-ReleaseIdle {
    $h=Invoke-RestMethod http://127.0.0.1:8870/api/health -TimeoutSec 10 -DisableKeepAlive
    if($h.release -ne 'latent-20261214-live' -or $h.selftest -or $h.handoff -ne 'latent'){throw 'Unexpected release'}
    $busy=Get-NetTCPConnection -ErrorAction Stop | Where-Object {
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen') -or
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established')
    }
    Write-Host "$(Get-Date -Format o) sessions=$($h.active_sessions) sleeping=$($h.tela.sleeping) sockets=$(@($busy).Count)"
    return ($h.active_sessions -eq 0 -and $h.tela.sleeping -and !$busy)
}
function Invoke-ReleasePatch([switch]$DryRun){
    if($RestartOnly){return}
    $flags=@()
    if($Rollback){$flags+='-R'}
    if($DryRun){$flags+='--check'}
    git -c core.autocrlf=false apply --whitespace=nowarn @flags $patch
    if($LASTEXITCODE){throw 'Patch failed'}
}
Push-Location $root
$mutex=New-Object System.Threading.Mutex($false,'Local\H3LiveChat-Web-8870')
$locked=$false
try {
    $locked=$mutex.WaitOne(0)
    if(!$locked){throw 'Concurrent restart'}
    Assert-ReleaseFiles $from
    Invoke-ReleasePatch -DryRun
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    do {
        while(!(Test-ReleaseIdle)){Write-Host 'Waiting for users and renders';Start-Sleep -Seconds 5}
        if($CheckOnly){return}
        Assert-ReleaseFiles $from
    } until(Test-ReleaseIdle)
    & "$live/Stop-Web.ps1" -Port 8870
    try {
        Invoke-ReleasePatch
        Assert-ReleaseFiles $to
    } finally {
        & "$live/Start-Web.ps1"
    }
    $h=Invoke-RestMethod http://127.0.0.1:8870/api/health -TimeoutSec 15
    $expect=(!$Rollback -and (!$env:H3_POSTPROCESS -or $env:H3_POSTPROCESS -eq '1'))
    if($h.selftest -or $h.asr_error -or $h.handoff -ne 'latent' -or
        ($h.postprocess -eq 'color-soft-v2') -ne $expect -or
        (!$expect -and $h.postprocess)){throw 'Check Web health'}
    $h | Select-Object release,active_sessions,handoff,postprocess,selftest,asr_error,tela,llm
} finally {
    if($locked){$mutex.ReleaseMutex()}
    $mutex.Dispose()
    Pop-Location
}
