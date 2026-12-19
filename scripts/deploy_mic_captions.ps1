# PowerShell 7. Only the 2026-12-17 dictation release is an upgrade target.
[CmdletBinding()]
param([switch]$CheckOnly,[switch]$Rollback)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = "$root\releases\latent-20261214-live"
$base = 'http://127.0.0.1:8870'
$bundle = 'C:\H3lab_asr\integration-20261217\bundle'
$model = 'C:\H3lab_asr\q06'
$before = @{
    'app/voice.py' = 'F5DB3E07B920967E71FE5091F34B97D6D4C83719F3B60C1A21159F21850B1A34'
    'app/audio_input.py' = '6C850FB229F72CD0245360D0D79ADCCA36B9D6737C301E25CAA9F1421ABD151D'
    'static/v2.html' = '2A4F91B8DD2F2C39F4CB541EA9DD5F0500CA6C97782BE229A8F242B40F404545'
    'app/mic_asr.py' = $null
}
$homeHash = 'D91FB2BFBE186329CC4AF8FAAA52A62C4EB4FEDD830F8487620988CD14B69FE6'
function Assert-MicFiles($dir,$hashes) {
    foreach ($name in $before.Keys) {
        $path = Join-Path $dir $name
        if ($hashes[$name]) {
            if ((Get-FileHash -LiteralPath $path).Hash -ne $hashes[$name]) { throw "Changed file $path" }
        } elseif (Test-Path -LiteralPath $path) { throw "Unexpected $path" }
    }
}
function Set-MicFiles($dir,$version) {
    foreach ($name in $before.Keys) {
        $path = Join-Path $dir $name
        if ($version -eq 'before' -and $name -eq 'app/mic_asr.py') {
            if (Test-Path -LiteralPath $path) {
                if ((Get-FileHash -LiteralPath $path).Hash -ne $after[$name]) { throw "Unknown $path" }
                Remove-Item -LiteralPath $path
            }
        } else {
            Copy-Item -LiteralPath "$bundle\$version\$name" -Destination $path
        }
    }
    Assert-MicFiles $dir $versions[$version]
}
function Assert-MicProtected {
    foreach ($file in $protected) {
        if ((Get-FileHash -LiteralPath $file.Path).Hash -ne $file.Hash) { throw "Changed $($file.Path)" }
    }
    if (@(Get-ChildItem "$live\state" -Recurse -Force -File).Count -ne $state.Count) { throw 'State list changed' }
}
function Assert-MicPage($route,$hash) {
    $r = Invoke-WebRequest "$base$route" -DisableKeepAlive -TimeoutSec 10
    $r.RawContentStream.Position = 0
    if ((Get-FileHash -InputStream $r.RawContentStream).Hash -ne $hash) { throw "Unexpected HTTP $route" }
    Write-Host "HTTP $route $hash"
}
function Get-MicIdle {
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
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
function Start-MicWeb {
    $startup = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}
    $job = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine=('"{0}" -NoProfile -NonInteractive -WindowStyle Hidden -File "{1}\Start-Web.ps1" -Port 8870' -f (Get-Command pwsh.exe).Source,$live)
        CurrentDirectory=$live
        ProcessStartupInformation=$startup
    }
    if ($job.ReturnValue) { throw "Launch failed $($job.ReturnValue)" }
    Wait-Process -Id $job.ProcessId -Timeout 60 -ErrorAction SilentlyContinue
    $h = Invoke-RestMethod "$base/api/health" -DisableKeepAlive -TimeoutSec 15
    & "$live\Stop-Web.ps1" -Port 8870 -CheckOnly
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
    $old,$new = 'before','after'
    if ($Rollback) {
        $old,$new = $new,$old
    } else {
        Assert-MicFiles $live $before
        New-Item -ItemType Directory "$bundle\before\app","$bundle\before\static" -Force | Out-Null
        foreach ($name in $before.Keys) {
            if ($before[$name]) { Copy-Item -LiteralPath "$live\$name" -Destination "$bundle\before\$name" }
        }
        & "$root\.venv\Scripts\python.exe" -B "$PSScriptRoot\build_ui_v2.py" --mic-asr "$bundle\after"
        if ($LASTEXITCODE) { throw 'Build failed' }
        $after = @{}
        foreach ($name in $before.Keys) { $after[$name]=(Get-FileHash "$bundle\after\$name").Hash }
        $after | ConvertTo-Json | Set-Content "$bundle\after.json"
        if (!(Test-Path -LiteralPath "$model\decoder.int8.onnx")) { throw 'Missing Qwen3 model' }
    }
    $after = Get-Content -Raw "$bundle\after.json" | ConvertFrom-Json -AsHashtable
    $versions = @{before=$before;after=$after}
    Assert-MicFiles "$bundle\before" $before
    Assert-MicFiles "$bundle\after" $after
    Assert-MicFiles $live $versions[$old]
    New-Item -ItemType Directory "$bundle\trial\app","$bundle\trial\static" -Force | Out-Null
    foreach ($v in 'before','after','before') { Set-MicFiles "$bundle\trial" $v }
    Write-Host 'Stage install and rollback passed'
    $state = @(Get-ChildItem "$live\state" -Recurse -Force -File)
    $protected = @($state | Get-FileHash)
    foreach ($name in 'runtime/engine.json','app/native_asr.py','app/server.py','static/index.html',
                       'static/app.js','static/player.js','static/pcm-worklet.js') {
        $protected += Get-FileHash -LiteralPath "$live\$name"
    }
    foreach ($file in $protected) { Write-Host "$($file.Hash) $($file.Path)" }
    $owner = Get-FileHash "$live\runtime\web-8870.owner.json"
    Assert-MicPage '/' $homeHash
    Assert-MicPage '/v2/' $versions[$old]['static/v2.html']
    $initial = Get-MicIdle
    if ($CheckOnly) { return }
    Start-Sleep -Seconds 3
    if ((Get-FileHash $owner.Path).Hash -ne $owner.Hash) { throw 'Web owner changed' }
    Assert-MicFiles $live $versions[$old]
    Assert-MicProtected
    $link = "$live\runtime\asr-qwen3"
    if (!$Rollback -and !(Test-Path -LiteralPath $link)) {
        New-Item -ItemType Junction -Path $link -Target $model | Out-Null
    }
    if (!$Rollback -and (Get-Item $link).Target -ne $model) { throw 'Unexpected model link' }
    $null = Get-MicIdle
    & "$live\Stop-Web.ps1" -Port 8870
    try {
        Set-MicFiles $live $new
    } catch {
        Set-MicFiles $live $old
        throw
    } finally {
        Start-MicWeb
    }
    Assert-MicPage '/' $homeHash
    Assert-MicPage '/v2/' $versions[$new]['static/v2.html']
    Assert-MicProtected
    Write-Host 'Protected hashes and state file list unchanged'
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
