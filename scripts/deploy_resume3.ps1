# Static release. The independent Web process reads both files on every request.
[CmdletBinding()]
param([switch]$Rollback, [switch]$CheckOnly)
$ErrorActionPreference='Stop'
$root=Split-Path $PSScriptRoot -Parent
$live=Join-Path $root 'releases/latent-20261214-live'
$manifest=Get-Content "$root/docs/resume3/files.json" -Raw | ConvertFrom-Json
$patch="$root/patches/resume3.patch"
$base='http://127.0.0.1:8870'
$from=if($Rollback){'after'}else{'before'}
$to=if($Rollback){'before'}else{'after'}

function Assert-ResumeThreeIdle {
    $h=Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 12
    $busy=@(Get-NetTCPConnection -ErrorAction Stop | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) sessions=$($h.active_sessions) sockets=$($busy.Count) sleeping=$($h.tela.sleeping) $($h.resolution) $($h.handoff) $($h.postprocess)"
    if($h.release -ne 'latent-20261214-live' -or $h.selftest -or $h.active_sessions -ne 0 -or
       !$h.tela.sleeping -or $busy.Count){throw 'Busy or unexpected service'}
}
function Assert-ResumeThreeFiles($version) {
    if((Get-FileHash -LiteralPath $patch).Hash -ne $manifest.patch){throw 'Patch changed'}
    foreach($file in $manifest.files){
        if($file.name -notin 'static/app.js','static/index.html'){throw 'Unexpected file'}
        if((Get-FileHash -LiteralPath (Join-Path $live $file.name)).Hash -ne $file.$version){throw "Unexpected $version $($file.name)"}
    }
}
function Invoke-ResumeThreePatch($version,[switch]$Check) {
    $flags=@()
    if($version -eq 'before'){$flags+='--reverse'}
    if($Check){$flags+='--check'}
    git -c core.autocrlf=false apply @flags $patch
    if($LASTEXITCODE){throw 'Patch failed'}
}
Push-Location $root
$mutex=New-Object System.Threading.Mutex($false,'Local\H3LiveChat-Web-8870')
$locked=$false
try {
    $locked=$mutex.WaitOne(0)
    if(!$locked){throw 'Concurrent deployment'}
    Assert-ResumeThreeFiles $from
    Invoke-ResumeThreePatch $to -Check
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    $state=(Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Write-Host "Before $state"
    Assert-ResumeThreeIdle
    if($CheckOnly){return}
    Start-Sleep -Seconds 4
    Assert-ResumeThreeFiles $from
    Assert-ResumeThreeIdle
    Invoke-ResumeThreePatch $to
    Assert-ResumeThreeFiles $to
    Invoke-ResumeThreePatch $from -Check
    foreach($file in $manifest.files){
        $url=if($file.name -eq 'static/index.html'){"$base/"}else{"$base/$($file.name)"}
        $r=Invoke-WebRequest $url -DisableKeepAlive -TimeoutSec 10
        if((Get-FileHash -InputStream $r.RawContentStream).Hash -ne $file.$to){throw "HTTP content mismatch $url"}
        Write-Host "Verified $url"
    }
    & "$live/Stop-Web.ps1" -Port 8870 -CheckOnly
    $after=(Get-FileHash -LiteralPath "$live/state/current.json").Hash
    Write-Host "After  $after"
    if($after -ne $state){Write-Warning 'State changed concurrently, left untouched'}
} finally {
    if($locked){$mutex.ReleaseMutex()}
    $mutex.Dispose()
    Pop-Location
}
