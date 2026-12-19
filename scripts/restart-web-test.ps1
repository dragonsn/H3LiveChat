# Test-only restart: checks ownership and touches neither Tela nor LLM.
$ErrorActionPreference='Stop'
$project=Split-Path $PSScriptRoot -Parent
& (Join-Path $PSScriptRoot 'stop.ps1') -Names web
$python=Join-Path $project '.venv/Scripts/python.exe'
$env:H3_MIC_ENABLED='1'
$env:H3_ENABLE_LEGACY_TTS='0'
$p=Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','app.server:app','--host','127.0.0.1','--port','8870','--no-access-log') -WorkingDirectory $project -WindowStyle Hidden -RedirectStandardOutput "$project/runtime/web.stdout.log" -RedirectStandardError "$project/runtime/web.stderr.log" -PassThru
@{pid=$p.Id;executable=$python;started=$p.StartTime.ToUniversalTime().ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath "$project/runtime/web.owner.json"
