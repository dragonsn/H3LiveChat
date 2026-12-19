# Run in a fresh pwsh process so Web-only environment settings stay local.
[CmdletBinding()]
param([switch]$Original, [switch]$CheckOnly, [switch]$SelfTest)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$live = Join-Path $root 'releases\latent-20261214-live'
$old = Join-Path $root 'releases\director-20261213-live'
$python = Join-Path $root '.venv\Scripts\python.exe'
$target = if ($Original) { $old } else { $live }
if ($Original) { $env:H3_HANDOFF = 'off' }
if (!$env:H3_HANDOFF) { $env:H3_HANDOFF = 'latent' }
if ($env:H3_HANDOFF -cnotin 'latent','off') { throw 'Use H3_HANDOFF=latent or off' }
if ($Original -and $SelfTest) { throw 'Original Web has no isolated test state' }
$env:H3_SELFTEST = if ($SelfTest) { '1' } else { '0' }
$previousExe = Join-Path $live 'bin\tela.exe'
$live7 = Join-Path $live 'bin\tela-live7.exe'
$anchorExe = Join-Path $live 'bin\tela-live7-anchor.exe'
$splitExe = Join-Path $live 'bin\tela-live7-split.exe'
$env:H3_HANDOFF_TELA = if (!$Original -and $env:H3_HANDOFF -eq 'latent') {
    if (!$env:H3_PREFIX_REFRESH) { $env:H3_PREFIX_REFRESH='pulse' }
    if (!$env:H3_SPLIT_HISTORY) { $env:H3_SPLIT_HISTORY='1' }
    $splitExe
} elseif (Select-String -Quiet -SimpleMatch 'tela-live7-anchor.exe' -LiteralPath "$live/app/engine.py") {
    $anchorExe
} else { $live7 }
$oldExe = [IO.Path]::GetFullPath((Get-Content -Raw (Join-Path $root 'releases\backup-20261214-1816\manifest.json') | ConvertFrom-Json).source)
$newExe = $env:H3_HANDOFF_TELA
$desired = if ($env:H3_HANDOFF -eq 'latent') { $newExe } else { $oldExe }

function Get-H3Listener([int]$Port) {
    $items = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
    if (!$items.Count) { return }
    if ($items.Count -ne 1 -or $items[0].LocalAddress -ne '127.0.0.1') { throw "Unexpected listener on $Port" }
    Get-CimInstance Win32_Process -Filter "ProcessId=$($items[0].OwningProcess)"
}

$web = Get-H3Listener 8870
$tela = Get-H3Listener 8766
if ($web) {
    $current = foreach ($dir in $live,$old) {
        $record = Join-Path $dir 'runtime\web-8870.owner.json'
        if ((Test-Path $record) -and (Get-Content -Raw $record | ConvertFrom-Json).pid -eq $web.ParentProcessId) { $dir }
    }
    if (@($current).Count -ne 1) { throw 'Unknown Web owner' }
    & "$current\Stop-Web.ps1" -Port 8870 -CheckOnly
}
if ($tela) {
    if ($tela.ExecutablePath -notin $splitExe,$live7,$anchorExe,$previousExe,$oldExe -or
        $tela.CommandLine -notmatch ' serve --listen 127\.0\.0\.1:8766 ' -or
        $tela.CommandLine -notlike '*H3LiveChat/runtime/models/qwen32-int4.safetensors*') {
        throw 'Unknown Tela owner'
    }
    $status = Invoke-RestMethod 'http://127.0.0.1:8766/health' -TimeoutSec 5
    if ($status.jobs_in_progress -or $status.jobs_queued) { throw 'Wait for active renders to finish' }
    # Pixel requests are supported by both binaries. Keep a warm server on a mode-only rollback.
    if (!$Original -and $env:H3_HANDOFF -eq 'off') { $desired = $tela.ExecutablePath }
}
$hash = if ($desired -eq $splitExe) {
    '0B40E14719FB676A8E0CB92F91FDAED09CBBF333E21B1044B1D081921EBEDA29'
} elseif ($desired -eq $anchorExe) {
    (Get-Content -Raw -LiteralPath "$root/docs/anchor-toggle/files.json" | ConvertFrom-Json).exe
} elseif ($desired -eq $live7) {
    'FB6BF923902D71793A852B929BC441A78A2EAD715E3CB89709C9EC8A20E6535D'
} elseif ($desired -eq $previousExe) {
    '9F1299E0454DF66E3102832B66D5AD6D6892711BF34490099B8566F6778085CA'
} else {
    '6E06999A1CCECB6F6960AD8EDE66B9261F06DA21D2BAF8893848E6C993FD0176'
}
if ((Get-FileHash -LiteralPath $desired).Hash -ne $hash) { throw "Unexpected binary at $desired" }
foreach ($file in $python,"$target\Start-Web.ps1","$target\app\server.py") {
    if (!(Test-Path -LiteralPath $file)) { throw "Missing $file" }
}
Write-Host "Web=$target H3_HANDOFF=$env:H3_HANDOFF selftest=$env:H3_SELFTEST Tela=$desired"
if ($CheckOnly) { return }

$replaceEngine = $tela -and $tela.ExecutablePath -ne $desired
if ($web -and !$replaceEngine -and $tela -and $current -eq $target) {
    $running = Invoke-RestMethod 'http://127.0.0.1:8870/api/health' -TimeoutSec 10
    if (($Original -or ($running.handoff -eq $env:H3_HANDOFF -and $running.selftest -eq [bool]$SelfTest)) -and $running.tela.ok -and $status.ready) {
        Write-Host 'Already running'
        return
    }
}
if ($web) { & "$current\Stop-Web.ps1" -Port 8870 }
if ($replaceEngine) {
    $proc = Get-Process -Id $tela.ProcessId
    if ($proc.Path -ne $tela.ExecutablePath -or [math]::Abs(($proc.StartTime-$tela.CreationDate).TotalSeconds) -gt 0.01) {
        throw 'Tela process changed'
    }
    Stop-Process -InputObject $proc
    if (!$proc.WaitForExit(15000)) { throw 'Tela exit timeout' }
}
if (!$tela -or $replaceEngine) {
    Push-Location $target
    try {
        & $python -B -X utf8 -c "from app import engine; print(engine.start()['ready'])"
        if ($LASTEXITCODE) { throw "Tela failed. See $target\runtime\tela-current.log" }
    } finally { Pop-Location }
}
$engine = Get-H3Listener 8766
$status = Invoke-RestMethod 'http://127.0.0.1:8766/health' -TimeoutSec 5
if ($engine.ExecutablePath -ne $desired -or !$status.ready -or $status.residency.degraded_reason) {
    throw 'Tela binary or readiness check failed'
}
& "$target\Start-Web.ps1" -Port 8870
$result = Invoke-RestMethod 'http://127.0.0.1:8870/api/health' -TimeoutSec 10
if (!$result.tela.ok -or (!$Original -and ($result.selftest -ne [bool]$SelfTest -or $result.handoff -ne $env:H3_HANDOFF))) {
    throw 'Web health or mode check failed'
}
if (!$result.llm.ok -or $result.asr_error) { Write-Warning 'Check LLM / ASR in /api/health' }
Write-Host "Ready at http://127.0.0.1:8870/ with Tela $($status.version) PID $($engine.ProcessId)"
