function Assert-TelaVram([int]$FreeMiB) {
  if($FreeMiB -lt 10240){throw "有其它进程占用显存：GPU 0 空闲 $FreeMiB MiB，启动 Tela 需要至少 10GB。请自行检查占用进程；本脚本不会停止其它服务。"}
}
