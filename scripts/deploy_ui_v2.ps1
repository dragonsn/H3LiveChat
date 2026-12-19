# PowerShell 7. -Microphone upgrades an existing v2, leaving the router intact.
[CmdletBinding()]
param([switch]$Rollback, [switch]$CheckOnly, [switch]$Microphone)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = Join-Path $root 'releases\latent-20261214-live'
$bundle = 'C:\H3lab048\ui-v2-20261217\bundle'
$url = 'http://127.0.0.1:8870'
$original = 'DF445F98FFAD3EBDD9A405D762C4008DC0E872655DF9A55CD46B03BB22D3A4E9'
$index = 'D91FB2BFBE186329CC4AF8FAAA52A62C4EB4FEDD830F8487620988CD14B69FE6'
$originalVoice = '10C3DA70EFF6240E39E6930B157500B6E32DB01A02DC869E2123378743D2E75F'
$originalHtml = $null
if ($Microphone) {
    $bundle = 'C:\H3lab048\ui-v2-mic-20261217\bundle'
    $original = '88AD0779C792CD59045E653FF529C25808B11CE14A7DABD44550905EDBEBF600'
    $originalHtml = 'C22951AA6990D8A863313475C24192FA6A34F329D85E117596A7563B23DC1A0B'
}

function Assert-UiFile($path,$expected) {
    if (!$expected -or (Get-FileHash -LiteralPath $path).Hash -ne $expected) {
        throw "Unexpected SHA-256 for $path"
    }
}
function Assert-UiVersion($dir,[bool]$v2) {
    if ($v2) {
        Assert-UiFile "$dir\app\server.py" $hash.server
        Assert-UiFile "$dir\static\v2.html" $hash.html
        if ($hash.voice) { Assert-UiFile "$dir\app\voice.py" $hash.voice }
    } else {
        Assert-UiFile "$dir\app\server.py" $original
        Assert-UiFile "$dir\app\voice.py" $originalVoice
        if ($Microphone) { Assert-UiFile "$dir\static\v2.html" $originalHtml }
        elseif (Test-Path -LiteralPath "$dir\static\v2.html") { throw "Unexpected v2 file in $dir" }
    }
}
function Set-UiVersion($dir,[bool]$v2) {
    # The first v2 deployment predates dictation and contains no voice file.
    if ($hash.voice) {
        $source = if ($v2) { "$bundle\app\voice.py" } else { "$bundle\before-voice.py" }
        Copy-Item -LiteralPath $source -Destination "$dir\app\voice.py"
    }
    if ($v2) {
        Copy-Item -LiteralPath "$bundle\static\v2.html" -Destination "$dir\static\v2.html"
        if (!$Microphone) { Copy-Item -LiteralPath "$bundle\app\server.py" -Destination "$dir\app\server.py" }
    } elseif ($Microphone) {
        Copy-Item -LiteralPath "$bundle\before-v2.html" -Destination "$dir\static\v2.html"
    } else {
        Copy-Item -LiteralPath "$bundle\before.py" -Destination "$dir\app\server.py"
        if (Test-Path -LiteralPath "$dir\static\v2.html") {
            Assert-UiFile "$dir\static\v2.html" $hash.html
            Remove-Item -LiteralPath "$dir\static\v2.html"
        }
    }
    Assert-UiVersion $dir $v2
}
function Get-UiIdle {
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
    $h = Invoke-RestMethod "$url/api/health" -DisableKeepAlive -TimeoutSec 15
    $busy = @(Get-NetTCPConnection | Where-Object {
        ($_.LocalPort -eq 8870 -and $_.State -eq 'Established') -or
        ($_.LocalPort -eq 8766 -and $_.State -eq 'Listen')
    })
    Write-Host "$(Get-Date -Format o) active_sessions=$($h.active_sessions) sleeping=$($h.tela.sleeping) busy=$($busy.Count)"
    if ($h.release -ne 'latent-20261214-live' -or $h.handoff -ne 'latent' -or $h.selftest -or
        $null -eq $h.active_sessions -or $h.active_sessions -ne 0 -or !$h.tela.sleeping -or $busy.Count) {
        throw 'Expected an idle 8870 with sleeping Tela. No call will be interrupted.'
    }
    return $h
}
function Assert-UiProtected {
    foreach ($item in $protected) { Assert-UiFile $item.Path $item.Hash }
    if (@(Get-ChildItem "$live\state" -File -Recurse -Force).Count -ne $state.Count) { throw 'State file list changed' }
}
function Start-UiWeb {
    # Same independent hidden launcher as deploy_world_duration.ps1.
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine=('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f (Get-Command pwsh.exe).Source,$live)
        CurrentDirectory=$live
        ProcessStartupInformation=$startup
    }
    if ($job.ReturnValue) { throw "Launch failed $($job.ReturnValue)" }
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h = Invoke-RestMethod "$url/api/health" -DisableKeepAlive -TimeoutSec 15
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
    if ($h.release -ne $initial.release -or $h.handoff -ne $initial.handoff -or $h.asr_error -or $h.selftest -or
        $h.resolution -ne $initial.resolution -or $h.reanchor.mode -ne $initial.reanchor.mode -or
        $h.reanchor.binary -ne $initial.reanchor.binary -or $h.audio -ne $initial.audio) { throw 'Unexpected Web health' }
    Write-Host "$(Get-Date -Format o) healthy $($h.release) resolution=$($h.resolution) active_sessions=$($h.active_sessions)"
}
function Assert-UiResponse($path,$expected) {
    $r = Invoke-WebRequest "$url$path" -DisableKeepAlive -TimeoutSec 10 -SkipHttpErrorCheck
    if (!$expected -and $r.StatusCode -eq 404) { return }
    $r.RawContentStream.Position = 0
    $actual = (Get-FileHash -InputStream $r.RawContentStream).Hash
    if ($actual -ne $expected -or $r.StatusCode -ne 200) { throw "Unexpected response for $path" }
    Write-Host "HTTP 200 $path $actual"
}

$mutex = [Threading.Mutex]::new($false,'Local\H3LiveChat-Web-8870')
$locked = $false
try {
    $locked = $mutex.WaitOne(0)
    if (!$locked) { throw 'Concurrent deployment' }
    Assert-UiFile "$live\static\index.html" $index
    Assert-UiFile "$live\static\app.js" 'BFE61956C20ECB22B779357F584F2A49740B350231E6C8675E2DF79CBE2BCD0E'
    if (!$Rollback) {
        Assert-UiVersion $live $false
        & "$root\.venv\Scripts\python.exe" -B "$PSScriptRoot\build_ui_v2.py" $bundle
        if ($LASTEXITCODE) { throw 'Build failed' }
        Copy-Item -LiteralPath "$live\app\server.py" -Destination "$bundle\before.py"
        Copy-Item -LiteralPath "$live\app\voice.py" -Destination "$bundle\before-voice.py"
        if ($Microphone) { Copy-Item -LiteralPath "$live\static\v2.html" -Destination "$bundle\before-v2.html" }
        @{
            server=(Get-FileHash "$bundle\app\server.py").Hash
            html=(Get-FileHash "$bundle\static\v2.html").Hash
            voice=(Get-FileHash "$bundle\app\voice.py").Hash
        } | ConvertTo-Json | Set-Content -LiteralPath "$bundle\hashes.json"
    }
    $hash = Get-Content -Raw -LiteralPath "$bundle\hashes.json" | ConvertFrom-Json
    Assert-UiFile "$bundle\before.py" $original
    if ($Microphone) {
        Assert-UiFile "$bundle\before-v2.html" $originalHtml
        Assert-UiFile "$bundle\app\server.py" $original
        if (!$hash.voice) { throw 'Missing dictation patch' }
    }
    if ($hash.voice) { Assert-UiFile "$bundle\before-voice.py" $originalVoice }
    Assert-UiVersion $bundle $true
    Assert-UiVersion $live $Rollback.IsPresent

    $trial = "$bundle\trial"
    New-Item -ItemType Directory -Path "$trial\app","$trial\static" -Force | Out-Null
    if ($Microphone) { Copy-Item -LiteralPath "$bundle\before.py" -Destination "$trial\app\server.py" }
    if (!$hash.voice) { Copy-Item -LiteralPath "$live\app\voice.py" -Destination "$trial\app\voice.py" }
    Set-UiVersion $trial $false
    Set-UiVersion $trial $true
    Set-UiVersion $trial $false
    Write-Host "Round trip passed. Server $($hash.server) HTML $($hash.html) voice $($hash.voice)"
    $state = @(Get-ChildItem "$live\state" -File -Recurse -Force)
    $protected = @($state | Get-FileHash) + @(Get-FileHash -LiteralPath "$live\runtime\engine.json","$live\static\index.html")
    $protected += @(Get-FileHash -LiteralPath "$live\static\app.js","$live\static\player.js","$live\static\pcm-worklet.js")
    if ($Microphone) { $protected += Get-FileHash -LiteralPath "$live\app\server.py" }
    foreach ($item in $protected) { Write-Host "Before $($item.Hash) $($item.Path)" }
    $owner = Get-FileHash -LiteralPath "$live\runtime\web-8870.owner.json"
    Assert-UiResponse '/' $index
    if ($Rollback) { Assert-UiResponse '/v2/' $hash.html } else { Assert-UiResponse '/v2/' $originalHtml }
    $initial = Get-UiIdle
    if ($CheckOnly) { return }
    Start-Sleep -Seconds 3
    Assert-UiFile $owner.Path $owner.Hash
    Assert-UiVersion $live $Rollback.IsPresent
    Assert-UiProtected
    $null = Get-UiIdle
    & "$live\Stop-Web.ps1" -Port 8870
    try {
        Set-UiVersion $live (!$Rollback)
    } catch {
        Set-UiVersion $live $Rollback.IsPresent
        throw
    } finally {
        Start-UiWeb
    }
    Assert-UiResponse '/' $index
    if ($Rollback) { Assert-UiResponse '/v2/' $originalHtml } else { Assert-UiResponse '/v2/' $hash.html }
    Assert-UiProtected
    foreach ($item in $protected) { Write-Host "After  $($item.Hash) $($item.Path)" }
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
