param([Parameter(Mandatory=$true)][string]$InputJson)
$ErrorActionPreference='Stop'
$spec=Get-Content -LiteralPath $InputJson -Raw -Encoding UTF8 | ConvertFrom-Json
$speaker=New-Object -ComObject SAPI.SpVoice
$voices=$speaker.GetVoices()
foreach($voice in $voices){ if($voice.GetDescription() -like ('*'+$spec.voice+'*')) { $speaker.Voice=$voice; break } }
$stream=New-Object -ComObject SAPI.SpFileStream
$stream.Format.Type=22
$stream.Open($spec.output,3,$false)
$speaker.AudioOutputStream=$stream
$speaker.Rate=[int]$spec.rate
$escaped=[System.Security.SecurityElement]::Escape([string]$spec.text)
$xml='<pitch absmiddle="'+[int]$spec.pitch+'">'+$escaped+'</pitch>'
$null=$speaker.Speak($xml,8)
$stream.Close()
