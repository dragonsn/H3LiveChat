$ErrorActionPreference='Stop'
$project=Split-Path $PSScriptRoot -Parent
$owner=Get-Content -LiteralPath (Join-Path $project 'runtime/llm.owner.json') -Raw | ConvertFrom-Json
$listeners=Get-NetTCPConnection -LocalPort 8871 -State Listen -ErrorAction SilentlyContinue
if($listeners | Where-Object { $_.OwningProcess -ne $owner.pid }) { throw '8871 is not owned by the registered project LLM; refusing fallback.' }
$model=$owner.model
if(-not $model){$model=(Invoke-RestMethod 'http://127.0.0.1:8871/v1/models' -TimeoutSec 3).data[0].id}
if(-not(Test-Path -LiteralPath $model -PathType Leaf)){throw 'Cannot identify the owned LLM model; refusing to launch a different one.'}
& (Join-Path $PSScriptRoot 'stop.ps1') -Names llm
# Launch only the owned text model. Never call the all-services start script.
$exe=Join-Path $project 'tools/llama/llama-server.exe'
$p=Start-Process -FilePath $exe -ArgumentList @('-m',('"{0}"' -f $model),'--host','127.0.0.1','--port','8871','-ngl','0','-t','8','-c','4096','--parallel','1','--jinja','--reasoning','off') -WorkingDirectory $project -WindowStyle Hidden -RedirectStandardOutput "$project/runtime/llm.stdout.log" -RedirectStandardError "$project/runtime/llm.stderr.log" -PassThru
@{pid=$p.Id;executable=$exe;started=$p.StartTime.ToUniversalTime().ToString('o');model=$model;gpu_layers=0} | ConvertTo-Json | Set-Content -LiteralPath "$project/runtime/llm.owner.json"
