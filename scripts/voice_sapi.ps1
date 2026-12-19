param([string]$Commands, [string]$Destination, [int]$Rate = 0)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voice.SelectVoice('Microsoft Zira Desktop')
    $voice.Rate = $Rate
    $format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 16, 1)
    foreach ($row in (Get-Content -LiteralPath $Commands -Raw -Encoding UTF8 | ConvertFrom-Json)) {
        $voice.SetOutputToWaveFile((Join-Path $Destination ($row.id + '.wav')), $format)
        $voice.Speak($row.say)
        $voice.SetOutputToNull()
    }
} finally {
    $voice.Dispose()
}
