param([ValidateSet('web','llm','tela')][string[]]$Names=@('web','llm','tela'))
$ErrorActionPreference='Stop'
$project=Split-Path $PSScriptRoot -Parent
foreach($name in $Names) {
  $file=Join-Path $project "runtime/$name.owner.json"
  if(-not(Test-Path -LiteralPath $file)){Write-Host "$name 未由启动脚本登记，跳过。";continue}
  $owner=Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
  $process=Get-Process -Id $owner.pid -ErrorAction SilentlyContinue
  if(-not $process){continue}
  $actual=[IO.Path]::GetFullPath($process.Path)
  $started=$process.StartTime.ToUniversalTime()
  if($actual -ne [IO.Path]::GetFullPath($owner.executable) -or $started -ne ([datetime]$owner.started).ToUniversalTime()){throw "$name 进程标识不一致，拒绝停止。"}
  if($name -eq 'web') {
    $children=Get-CimInstance Win32_Process -Filter "ParentProcessId=$($owner.pid)"
    foreach($child in $children) {
      if($child.CommandLine -match '-m uvicorn app\.server:app --host 127\.0\.0\.1 --port 8870' -and $child.CreationDate.ToUniversalTime() -ge $started) {
        Stop-Process -Id $child.ProcessId
        Wait-Process -Id $child.ProcessId -Timeout 15 -ErrorAction SilentlyContinue
      } elseif($child.Name -ne 'conhost.exe') { throw 'Unrecognized child process; refusing to stop it.' }
    }
  }
  Stop-Process -Id $owner.pid -ErrorAction SilentlyContinue
  Wait-Process -Id $owner.pid -Timeout 15 -ErrorAction SilentlyContinue
  Start-Sleep -Milliseconds 500
  Write-Host "已停止本项目拥有的 $name。"
}
