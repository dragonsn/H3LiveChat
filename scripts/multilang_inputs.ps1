param([string]$Folder=(Join-Path (Split-Path $PSScriptRoot -Parent) 'qa-records/multilang'))
# Test microphone input only. Character audio is always generated natively by H3.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
New-Item -ItemType Directory -Path $folder -Force | Out-Null
$lines='说普通话','Switch to English','用四川话说','说英文','切换到中文四川话','Please switch to English',
       '讲四川话','换回普通话','挂断','stop','continue','Wave once','说日语'
$i=0
foreach($line in $lines){
    $i++
    $synth=New-Object System.Speech.Synthesis.SpeechSynthesizer
    try{
        $voice=if($line -match '[a-zA-Z]'){'Microsoft Zira Desktop'}else{'Microsoft Huihui Desktop'}
        $synth.SelectVoice($voice)
        $synth.SetOutputToWaveFile((Join-Path $folder "input$i.wav"))
        $synth.Speak($line)
    }finally{
        $synth.Dispose()
    }
}
