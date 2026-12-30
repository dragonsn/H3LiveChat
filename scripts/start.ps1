param([int]$Width,[int]$Height,[string]$VramBudget='18gb',[string]$VaeEncoder='int8',[string]$VaeDecoder,[string]$DitQuant='w4a4',[string]$RamBudget='64gb',[string]$TextQuant='w4a8',[string]$TextEncoder='',[ValidateRange(0,37)][int]$LlmGpuLayers=37,[string]$LlmModel='D:/GITHUB/H3LiveChat/runtime/models/qwen8b-requant-Q4_K_M.gguf',[ValidateSet('f16','q8_0')][string]$LlmKvType='q8_0',[ValidateSet('none','ngram-simple')][string]$LlmSpec='ngram-simple',[int]$Steps)
$ErrorActionPreference='Stop'
# Only explicit arguments override .env and the saved engine profile.
foreach ($key in 'Width','Height','Steps') {
  if ($PSBoundParameters.ContainsKey($key)) {
    [Environment]::SetEnvironmentVariable('H3_' + $key.ToUpperInvariant(),[string]$PSBoundParameters[$key],'Process')
  }
}
$project=Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $project
New-Item -ItemType Directory -Force runtime | Out-Null
$env:COMFYUI_MODELS='D:/AI/models'
$env:TELA_MODELS=Join-Path $project 'runtime/models'
$env:H3_ENABLE_LEGACY_TTS='0'
$env:H3_MIC_ENABLED='1'
# Parse configuration as data, never execute the project .env file.
$configFile=Join-Path $project '.env'
if(Test-Path -LiteralPath $configFile){
  foreach($line in Get-Content -LiteralPath $configFile){
    $entry=$line.Trim()
    if(-not $entry -or $entry.StartsWith('#') -or -not $entry.Contains('=')){continue}
    $pair=$entry.Split('=',2);$name=$pair[0].Trim();$value=$pair[1].Trim()
    if(-not($name.StartsWith('H3_') -or $name -in @('HTTPS_PROXY','HTTP_PROXY','NO_PROXY'))){continue}
    if($value.Length -ge 2 -and $value[0] -eq $value[-1] -and $value[0] -in @([char]34,[char]39)){$value=$value.Substring(1,$value.Length-2)}
    if(-not [Environment]::GetEnvironmentVariable($name,'Process')){[Environment]::SetEnvironmentVariable($name,$value,'Process')}
  }
}
# Both profiles share the local listener. Web owns subsequent model changes.
$ref2va = $env:H3_REF_MODE -eq 'ref2va'
$camp = 'C:/AI/ComfyUI_41/ComfyUI-Easy-Install/ComfyUI/models/TTS/CosyVoice/Fun-CosyVoice3-0.5B/campplus.onnx'
if (!$env:H3_SPEAKER_EMBEDDING -and !(Test-Path 'runtime/models/campplus.onnx') -and (Test-Path -LiteralPath $camp)) {
  $env:H3_SPEAKER_EMBEDDING = $camp
}
if ($env:H3_TELA_PORT -and !$env:H3_TELA_URL) { $env:H3_TELA_URL="http://127.0.0.1:$env:H3_TELA_PORT" }
if ($ref2va) {
  if (!$env:H3_HANDOFF) { $env:H3_HANDOFF='latent' }
}
# Defaults for the balanced 384x640 production profile. .env and explicit process env still win.
foreach($pair in @(
  @('H3_CPU_PARTITION','0'), @('H3_EARLY_TAIL','1'), @('H3_POST_OVERLAP','1'),
  @('H3_FIRST_SEGMENT','1'), @('H3_BINARY_CANVAS','1'), @('H3_NVML','1'),
  @('H3_HEAD_FRAMES','100'), @('H3_WINDOW_MODE','chain124'),
  @('H3_SUBTITLE_REPAIR','0'), @('H3_TELA_URL','http://127.0.0.1:8766'),
  @('H3_LIVE_DECODE','reuse'), @('H3_PREFIX_REFRESH','pulse'), @('H3_SPLIT_HISTORY','1'),
  @('H3_TEXT_RESIDENT','6GiB'), @('H3_DLSS_DIR',(Join-Path $project 'tools/dlss'))
)){
  if(-not [Environment]::GetEnvironmentVariable($pair[0],'Process')){[Environment]::SetEnvironmentVariable($pair[0],$pair[1],'Process')}
}
if(-not $env:H3_LLM_URL){$env:H3_LLM_URL='https://api.deepseek.com/v1'}
if(-not $env:H3_LLM_MODEL){$env:H3_LLM_MODEL='deepseek-chat'}
if(-not $env:H3_LLM_KEY -and $env:H3_LLM_KEY_FILE){$env:H3_LLM_KEY=(Get-Content -LiteralPath $env:H3_LLM_KEY_FILE -Raw).Trim()}
if(-not $env:H3_EXTERNAL_LLM){$env:H3_EXTERNAL_LLM='1'}
$engine='C:/AI/ComfyUI_41/ComfyUI-Easy-Install/ComfyUI/custom_nodes/ComfyUI-Mie-Tela/.runtime/tela-v0.5.19/bin/tela.exe'
# Explicit switches override the process environment and .env. Pass the
# effective values on to Web for cold starts and settings-driven restarts.
if (!$PSBoundParameters.ContainsKey('VramBudget') -and $env:H3_VRAM_BUDGET) { $VramBudget=$env:H3_VRAM_BUDGET }
if (!$PSBoundParameters.ContainsKey('RamBudget') -and $env:H3_RAM_BUDGET) { $RamBudget=$env:H3_RAM_BUDGET }
if (!$PSBoundParameters.ContainsKey('VramBudget') -and !$env:H3_VRAM_BUDGET) {
  # Auto-size to this GPU (total - 4 GB); keep the default only if detection fails.
  $vramTotal = 0
  try { $vramTotal = [int]((& nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | Select-Object -First 1).Trim()) } catch {}
  if ($vramTotal -gt 0) { $VramBudget = '{0}gb' -f [math]::Max(8, [int][math]::Round($vramTotal / 1024) - 4) }
}
if (!$PSBoundParameters.ContainsKey('RamBudget') -and !$env:H3_RAM_BUDGET) {
  # 75% of installed host RAM.
  try { $ramGb = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB; if ($ramGb -gt 0) { $RamBudget = '{0}gb' -f [math]::Max(16, [int][math]::Floor($ramGb * 0.75)) } } catch {}
}
$dwd = $env:H3_DWD -eq '1'
if (!$PSBoundParameters.ContainsKey('DitQuant') -and $env:H3_DIT_QUANT) { $DitQuant=$env:H3_DIT_QUANT }
elseif ($dwd -and !$PSBoundParameters.ContainsKey('DitQuant')) { $DitQuant='w4a8' }
if (!$TextEncoder) { $TextEncoder=$env:H3_TEXT_ENCODER }
if (!$TextEncoder) { $TextEncoder=Join-Path $project 'runtime/models/qwen32-int4.safetensors' }
$TextEncoder=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($TextEncoder)
$env:H3_TEXT_ENCODER=$TextEncoder
$env:H3_VRAM_BUDGET=$VramBudget
$env:H3_RAM_BUDGET=$RamBudget
$env:H3_DIT_QUANT=$DitQuant
if (!$env:H3_CHECKPOINT) { $env:H3_CHECKPOINT='D:/AI/models/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors' }
# Preserve the stock launcher default when no fork was selected.
if (!$env:H3_HANDOFF) {
  $env:H3_HANDOFF=if ($env:H3_HANDOFF_TELA) { 'latent' } else { 'off' }
}
if ($dwd) {
  if (!$env:H3_TELA_EXE) { $env:H3_TELA_EXE=Join-Path $project 'bin/tela-dwd.exe' }
  $engine=(Resolve-Path -LiteralPath $env:H3_TELA_EXE).Path
} elseif ($env:H3_HANDOFF -eq 'latent') {
  $engine=$env:H3_HANDOFF_TELA
  if (!$engine) {
    $binary=if ($env:H3_SPLIT_HISTORY -eq '1') {'tela-live7-split.exe'} else {'tela-live7-anchor.exe'}
    $engine=Join-Path $project "bin/$binary"
  }
  $env:H3_HANDOFF_TELA=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($engine)
  $engine=$env:H3_HANDOFF_TELA
} else {
  if ($env:H3_TELA_EXE) { $engine=$env:H3_TELA_EXE }
  $engine=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($engine)
  $env:H3_TELA_EXE=$engine
}
$python=Join-Path $project '.venv/Scripts/python.exe'
if(-not(Test-Path -LiteralPath $python)){throw '先运行 python -m venv .venv，再用 .venv/Scripts/python -m pip install -r requirements.txt。'}
$video=& $python -B -c 'import json; from app import engine; cfg=engine.load(); engine.check_assets(cfg); print(json.dumps([*engine.resolution,engine.active_steps,cfg[''vae_dec''],engine.check_decoder(cfg),bool(engine.local_preset(cfg)),engine.startup_timeout(cfg)],default=str))'
if ($LASTEXITCODE -ne 0) { throw 'Invalid video settings.' }
$Width,$Height,$Steps,$savedPrecision,$decoder,$localBase,$startupTimeout=(ConvertFrom-Json -InputObject $video)
if (!$PSBoundParameters.ContainsKey('VaeDecoder')) { $VaeDecoder=$savedPrecision }
if ([Math]::Min($Width,$Height) -lt 320 -or [Math]::Max($Width,$Height) -lt 512) {
  throw 'Below verified face quality floor. Use at least 320x512 portrait or 512x320 landscape.'
}
function Test-Listening([int]$Port) {
  $listeners=Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
  return [bool]($listeners | Where-Object { Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue })
}
function Start-Owned([string]$Name,[string]$Executable,[string[]]$Arguments) {
  $p=Start-Process -FilePath $Executable -ArgumentList $Arguments -WorkingDirectory $project -WindowStyle Hidden -RedirectStandardOutput "$project/runtime/$Name.stdout.log" -RedirectStandardError "$project/runtime/$Name.stderr.log" -PassThru
  @{pid=$p.Id;executable=$Executable;started=$p.StartTime.ToUniversalTime().ToString('o')} | ConvertTo-Json | Set-Content -LiteralPath "$project/runtime/$Name.owner.json"
  return $p
}
# This PID belongs only to the child launched by this invocation.
$env:H3_LAUNCH_PID=$null
# An existing Web worker may be between listeners or in warm standby.
if (!$dwd -and (Test-Listening 8870)) {
  $null=Invoke-RestMethod 'http://127.0.0.1:8870/api/health' -TimeoutSec 8
  Write-Host 'Using the existing H3LiveChat service on 8870.'
  return
}
$telaPort=if ($env:H3_TELA_PORT) { [int]$env:H3_TELA_PORT } elseif ($dwd) { 8767 } else { 8766 }
if ($ref2va) {
  if ((Test-Listening 8870) -or (Test-Listening $telaPort)) { throw 'Ref2VA needs free Web and Tela ports. Check the existing service.' }
  if (!(Test-Path -LiteralPath $engine -PathType Leaf)) { throw "Missing Ref2VA Tela executable: $engine. Check H3_HANDOFF_TELA or H3_TELA_EXE." }
}
$webArgs=@('-m','uvicorn','app.server:app','--host','127.0.0.1','--port','8870','--no-access-log')
$telaHealthUrl="http://127.0.0.1:$telaPort/health"
if ($dwd) {
  if ($env:H3_TELA_URL -and $env:H3_TELA_URL.TrimEnd('/') -ne "http://127.0.0.1:$telaPort") {
    throw 'DWD 本地启动使用 8767。外部引擎请直接启动 uvicorn。'
  }
  if (Test-Listening 8870) {
    $webHealth=Invoke-RestMethod 'http://127.0.0.1:8870/api/health' -TimeoutSec 8
    if (!$webHealth.dwd) { throw '8870 正在运行普通版 Web，请在独立目录和端口测试 DWD。' }
  }
  $dwdArgs=& $python -c 'import json, subprocess; from app import engine; print(json.dumps(subprocess.list2cmdline(engine.args(engine.load())[1:])))'
  if ($LASTEXITCODE -ne 0) { throw 'DWD 参数错误，请检查 H3_DWD_ADAPTER。' }
}
if (-not (Test-Listening $telaPort)) {
  $freeText=& nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 0
  if($LASTEXITCODE -ne 0 -or -not($freeText -match '^\s*\d+\s*$')){throw '无法读取空闲显存，未启动 Tela。'}
  $freeMb=[int]$freeText.Trim()
  . (Join-Path $PSScriptRoot 'vram-guard.ps1')
  Assert-TelaVram $freeMb

  if ($ref2va) {
    Write-Host "Web will start and verify the saved Ref2VA profile on port $telaPort."
    $refWeb=Start-Owned 'web' $python $webArgs
  } elseif ($dwd) {
    $null=Start-Owned 'tela' $engine @((ConvertFrom-Json -InputObject $dwdArgs))
  } else {
    $telaArgs=@('serve','--listen',"127.0.0.1:$telaPort")
    if ($decoder) { $telaArgs+=@('--video-vae-decode',('"{0}"' -f $decoder[0])) }
    $telaArgs+=@('--checkpoint',('"{0}"' -f $env:H3_CHECKPOINT),'--text-encoder',('"{0}"' -f $TextEncoder),'--lora','D:/AI/models/loras/h3/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors:1:fold','--quant',"dit=$DitQuant",'--quant',"text=$TextQuant",'--quant',"vae-video-dec=$VaeDecoder",'--quant',"vae-video-enc=$VaeEncoder",'--steps',"$Steps",'--cfg','1','--sampler','euler','--shift','6/3','--vram-budget',$VramBudget,'--preview','off','--ram-budget',$RamBudget)
    if ($localBase) {
      # A local selection owns its checkpoint and layers, including an empty stack.
      $command=& $python -B -c 'import json, subprocess; from app import engine; cfg=engine.load(); engine.render_profiles.verify_local(cfg); print(json.dumps(subprocess.list2cmdline(engine.args(cfg)[1:])))'
      if ($LASTEXITCODE -ne 0) { throw 'Invalid local startup profile.' }
      $telaArgs=@((ConvertFrom-Json -InputObject $command))
    }
    $previousDepth=$env:H3_VAE_DEPTH
    try {
      $env:H3_VAE_DEPTH=if ($decoder) { [string]$decoder[1] } else { $null }
      $initialTela=Start-Owned 'tela' $engine $telaArgs
      $env:H3_LAUNCH_PID=[string]$initialTela.Id
    } finally { $env:H3_VAE_DEPTH=$previousDepth }
  }
} else {
  if ($ref2va -or $localBase) { throw 'This profile cannot reuse a running Tela listener.' }
  $h=Invoke-RestMethod $telaHealthUrl -TimeoutSec 3
  if($h.version -ne '0.5.19' -or ($dwd -and !$h.dwd_single_pass)){throw "$telaPort 已被其他服务占用，未改动该进程。"}
  Write-Host "复用现有 Tela $telaPort；未重启或重新加载模型。"
}
if ($env:H3_EXTERNAL_LLM -ne '1' -and -not (Test-Listening 8871)) {
  $runtimeFolder=if($LlmGpuLayers -gt 0){'tools/llama-cuda'}else{'tools/llama'}
  $llama=Join-Path $project "$runtimeFolder/llama-server.exe"
  if(-not(Test-Path -LiteralPath $llama)){throw "缺少 $llama；GPU 构建运行 scripts/setup_llama_cuda.py，CPU 构建运行 scripts/bootstrap.py。"}
  if($LlmGpuLayers -gt 0) {
    # Serialize GPU startup so a loading Tela cannot race the LLM allocation.
    $telaDeadline=(Get-Date).AddMinutes(15)
    do {
      if ($ref2va -and $refWeb.HasExited) { throw 'Ref2VA startup failed. See runtime/web.stderr.log.' }
      $telaReady=$false
      try {$telaHealth=Invoke-RestMethod $telaHealthUrl -TimeoutSec 3;$telaReady=$telaHealth.ready} catch {}
      if(-not $telaReady){Start-Sleep -Milliseconds 500}
    } until($telaReady -or (Get-Date) -gt $telaDeadline)
    if(-not $telaReady){throw 'Tela 未就绪，未启动 GPU 文本模型。'}
    $llmFree=[int]((& nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 0).Trim())
    $llmModelMiB=(Get-Item -LiteralPath $LlmModel).Length/1MB
    $llmRequired=2560+[int][math]::Ceiling($llmModelMiB*$LlmGpuLayers/36)
    if($llmFree -lt $llmRequired){throw "LLM GPU 卸载前空闲显存不足：$llmFree MiB，需至少 $llmRequired MiB。未停止任何其它进程；可用 -LlmGpuLayers 0 回退 CPU。"}
  }
  $null=Start-Owned 'llm' $llama @('-m',$LlmModel,'--host','127.0.0.1','--port','8871','-ngl',"$LlmGpuLayers",'-t','8','-c','4096','--parallel','1','--jinja','--reasoning','off','--flash-attn','on','--cache-type-k',$LlmKvType,'--cache-type-v',$LlmKvType,'--spec-type',$LlmSpec,'--spec-ngram-simple-size-n','6','--spec-ngram-simple-size-m','16')
} elseif ($env:H3_EXTERNAL_LLM -eq '1') {
  Write-Host '回复与画面指令使用同一外部文本 API、单次请求，不占用本机显存。'
} else {
  $null=Invoke-RestMethod 'http://127.0.0.1:8871/v1/models' -TimeoutSec 3
  Write-Host '复用文本服务 8871。'
}
if (!$ref2va -and !(Test-Listening 8870)) {
  $null=Start-Owned 'web' $python $webArgs
} elseif (!$ref2va) {
  $null=Invoke-RestMethod 'http://127.0.0.1:8870/api/health' -TimeoutSec 8
  Write-Host '复用网页服务 8870。'
}
$deadline=if ($ref2va -and $localBase) { (Get-Date).AddSeconds($startupTimeout+180) } elseif ($ref2va) { (Get-Date).AddSeconds(180) } else { (Get-Date).AddSeconds(30) }
$ready=$false
while((Get-Date) -lt $deadline) {
  if ($ref2va -and $refWeb.HasExited) { throw 'Ref2VA startup failed. See runtime/web.stderr.log.' }
  try { $null=Invoke-RestMethod 'http://127.0.0.1:8870/api/characters' -TimeoutSec 2; $ready=$true; break } catch { Start-Sleep -Milliseconds 200 }
}
if(-not $ready){throw '网页启动未就绪，请查看 runtime/web.stderr.log。'}
Write-Host '打开 http://127.0.0.1:8870 。模型加载期间页面会如实显示状态。'
