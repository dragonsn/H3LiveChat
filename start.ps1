param([switch]$NoBrowser, [switch]$WebOnly, [int]$Port=8870, [int]$TelaPort=0,
      [int]$Width, [int]$Height, [int]$Steps)
$options = @('--port', "$Port")
if ($TelaPort) { $options += @('--tela-port', "$TelaPort") }
foreach ($key in 'Width','Height','Steps') {
    if ($PSBoundParameters.ContainsKey($key)) {
        $options += @("--$($key.ToLowerInvariant())", [string]$PSBoundParameters[$key])
    }
}
if ($WebOnly) { $options += '--web-only' }
if ($NoBrowser) { $options += '--no-browser' }
& "$PSScriptRoot\python\python.exe" -B -X utf8 "$PSScriptRoot\scripts\portable.py" @options
exit $LASTEXITCODE
