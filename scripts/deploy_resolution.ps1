# Deploy only the Web changes. The independent Tela process is left running.
[CmdletBinding()]
param([switch]$CheckOnly, [switch]$Rollback)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$live=Join-Path $root 'releases/latent-20261214-live'
$patch=Join-Path $root 'patches/resolution.patch'
$base='http://127.0.0.1:8870'
function Assert-ResolutionWebIdle {
    $h=Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 12
    $active=@(Get-NetTCPConnection -State Established -ErrorAction Stop | Where-Object { $_.LocalPort -in 8870,8766 })
    $listener=Get-NetTCPConnection -State Listen -LocalPort 8870
    Write-Host "$(Get-Date -Format o) Web $($listener.OwningProcess) sessions=$($h.active_sessions) connections=$($active.Count) $($h.resolution) $($h.handoff) $($h.postprocess)"
    if($listener.OwningProcess -ne $expected -or $h.release -ne 'latent-20261214-live' -or
       $h.selftest -or $h.active_sessions -ne 0 -or $active.Count){throw 'Busy or changed Web service'}
}
function Invoke-ResolutionWebPatch([bool]$Reverse,[switch]$Check) {
    $flags=@()
    if($Reverse){$flags+='--reverse'}
    if($Check){$flags+='--check'}
    git -c core.autocrlf=false apply @flags $patch
    if($LASTEXITCODE){throw 'Web patch failed'}
}
Push-Location $root
$mutex=New-Object System.Threading.Mutex($false,'Local\H3LiveChat-Web-8870')
$locked=$false
try {
    $locked=$mutex.WaitOne(0)
    if(!$locked){throw 'Concurrent Web deployment'}
    $expected=(Get-NetTCPConnection -State Listen -LocalPort 8870).OwningProcess
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    Invoke-ResolutionWebPatch $Rollback -Check
    if(!(Invoke-WebRequest "$base/" -UseBasicParsing -DisableKeepAlive -TimeoutSec 8).Content.Contains('id="comfyPath"')){throw 'Deploy ComfyUI path first'}
    $state=(Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Assert-ResolutionWebIdle
    if($CheckOnly){return}
    Start-Sleep -Seconds 5
    Invoke-ResolutionWebPatch $Rollback -Check
    Assert-ResolutionWebIdle
    & "$live/Stop-Web.ps1" -Port 8870
    try {
        Invoke-ResolutionWebPatch $Rollback
    } finally {
        & "$live/Start-Web.ps1" -Port 8870
    }
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    Invoke-ResolutionWebPatch (!$Rollback) -Check
    $after=(Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Write-Host "State $state -> $after"
    $page=Invoke-WebRequest "$base/" -UseBasicParsing -DisableKeepAlive -TimeoutSec 15
    if(!$page.Content.Contains('id="comfyPath"') -or $page.Content.Contains('id="engWidth"') -eq [bool]$Rollback){throw 'Unexpected settings UI'}
    if($state -ne $after){throw 'State changed'}
    $health=Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 12
    Write-Host "Active resolution $($health.resolution)"
    $data=Invoke-RestMethod "$base/api/engine/loras?limit=1" -DisableKeepAlive -TimeoutSec 15
    if(!$Rollback -and !$data.comfyui_path){throw 'Missing ComfyUI path in catalog'}
    $data | Select-Object comfyui_path,scanned,missing,count | Format-List
} finally {
    if($locked){$mutex.ReleaseMutex()}
    $mutex.Dispose()
    Pop-Location
}

