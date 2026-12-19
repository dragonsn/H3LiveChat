param([switch]$NoBrowser, [switch]$WebOnly, [int]$Port=8870, [int]$TelaPort=0)
$options = @('--port', "$Port")
if ($TelaPort) { $options += @('--tela-port', "$TelaPort") }
if ($WebOnly) { $options += '--web-only' }
if ($NoBrowser) { $options += '--no-browser' }
& "$PSScriptRoot\python\python.exe" -B -X utf8 "$PSScriptRoot\scripts\portable.py" @options
exit $LASTEXITCODE
