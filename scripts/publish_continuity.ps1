# Publish or revert only the measured files. Default is validation only.
[CmdletBinding()]
param([switch]$Apply,[switch]$Rollback)
$ErrorActionPreference='Stop'
$base=Split-Path $PSScriptRoot -Parent
$live=Join-Path $base 'releases\latent-20261214-live'
$patch=Join-Path $base 'patches\continuity-4090-final.patch'
$manifest=Get-Content (Join-Path $base 'docs\continuity-4090\files.json') -Raw | ConvertFrom-Json
$web='http://127.0.0.1:8870'
$state=Join-Path $live 'state\current.json'
$before=(Get-FileHash -LiteralPath $state).Hash

function Test-ContinuityFiles([int]$slot){
    foreach($file in $manifest.PSObject.Properties){
        $path=Join-Path $live $file.Name
        if(!(Test-Path -LiteralPath $path)){
            if($slot -eq 0 -and $file.Name -eq 'app/motion.py'){continue}
            throw "Missing $path"
        }
        if((Get-FileHash -LiteralPath $path).Hash -ne $file.Value[$slot]){
            throw "Concurrent change at $path, cannot apply the measured patch"
        }
    }
}
function Test-ContinuityIdle {
    $h=Invoke-RestMethod "$web/api/health" -TimeoutSec 10
    if($h.active_sessions -ne 0 -or !$h.tela.sleeping -or $h.selftest -or $h.handoff -ne 'latent' -or
       $h.release -ne 'latent-20261214-live' -or $h.session_timeout_s -ne 300){
        throw 'Wait for an idle, sleeping live deployment'
    }
    if(Get-NetTCPConnection -State Listen -LocalPort 8766 -ErrorAction SilentlyContinue){throw 'Engine in use'}
}
function Invoke-ContinuityPatch([bool]$reverse,[bool]$check){
    $flags=@('-c','core.autocrlf=false','-c','core.whitespace=cr-at-eol','apply')
    if($reverse){$flags+='-R'}
    if($check){$flags+='--check'}
    & git @flags $patch
    if($LASTEXITCODE){throw 'Patch application failed'}
}

Push-Location $base
$mutex=[System.Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$owned=$false
try {
    $owned=$mutex.WaitOne(0)
    if(!$owned){throw 'Web restart already in progress'}
    Test-ContinuityFiles ([int]$Rollback.IsPresent)
    Invoke-ContinuityPatch $Rollback.IsPresent $true
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
    Test-ContinuityIdle
    if(!$Apply){Write-Host 'Verified. No files changed.';return}
    if(Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {
        $_.CommandLine -match '(measure_continuity|bench_continuity|measure_playback_buffer)\.py'
    }){throw 'A playback test is still active or in the queue'}
    Test-ContinuityFiles ([int]$Rollback.IsPresent)
    $h=Invoke-RestMethod "$web/api/health" -TimeoutSec 10
    if($h.active_sessions -ne 0 -or !$h.tela.sleeping){throw 'A call started'}
    & "$live\Stop-Web.ps1" -Port 8870
    try {
        Test-ContinuityFiles ([int]$Rollback.IsPresent)
        Invoke-ContinuityPatch $Rollback.IsPresent $false
        Test-ContinuityFiles (1-[int]$Rollback.IsPresent)
    } finally {
        & "$live\Start-Web.ps1" -Port 8870
    }
    $h=Invoke-RestMethod "$web/api/health" -TimeoutSec 10
    $entry=(Invoke-WebRequest "$web/" -TimeoutSec 6).Content
    $expected=if($Rollback){'20261215-idle2'}else{'20261215-continuous7'}
    if(!$entry.Contains($expected) -or $h.selftest -or $h.asr_error -or $h.session_timeout_s -ne 300 -or
       $h.handoff -ne 'latent' -or !$h.llm.ok){throw 'Inspect the live Web health'}
    if((Get-FileHash -LiteralPath $state).Hash -ne $before){throw 'Director state changed during deployment'}
    $h | Select-Object release,active_sessions,session_timeout_s,continuous_idle,tela,llm
} finally {
    if($owned){$mutex.ReleaseMutex()}
    $mutex.Dispose()
    Pop-Location
}
