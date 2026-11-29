param([ValidateSet('Listen','Wake','Speak','SelfTest','WakeSelfTest','Probe')][string]$Action)
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$root = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal'
if ($Action -in 'Listen','Wake' -and (Test-Path (Join-Path $root 'microphone-muted'))) {
    throw 'The Jarvis microphone is muted.'
}
if ($Action -eq 'Speak') {
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try { $synth.Speak([Console]::In.ReadToEnd()) } finally { $synth.Dispose() }
    exit
}
$recognizer = New-Object System.Speech.Recognition.SpeechRecognitionEngine ([Globalization.CultureInfo]::GetCultureInfo('en-US'))
try {
    if ($Action -in 'Wake','WakeSelfTest') {
        $phrase = New-Object System.Speech.Recognition.GrammarBuilder 'Hey Jarvis'
        $phrase.Culture = [Globalization.CultureInfo]::GetCultureInfo('en-US')
        $grammar = New-Object System.Speech.Recognition.Grammar $phrase
    } else {
        $grammar = New-Object System.Speech.Recognition.DictationGrammar
    }
    $recognizer.LoadGrammar($grammar)
    $recognizer.InitialSilenceTimeout = [TimeSpan]::FromSeconds(6)
    $recognizer.EndSilenceTimeout = [TimeSpan]::FromMilliseconds(900)
    if ($Action -in 'SelfTest','WakeSelfTest') {
        $wave = New-Object IO.MemoryStream
        $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
        try {
            $synth.SelectVoice('Microsoft David Desktop')
            $synth.SetOutputToWaveStream($wave)
            $sample = if ($Action -eq 'WakeSelfTest') { 'Hey Jarvis' } else { 'Open the calculator.' }
            $synth.Speak($sample)
            $synth.SetOutputToNull()
            $wave.Position = 0
            $recognizer.SetInputToWaveStream($wave)
            $result = $recognizer.Recognize([TimeSpan]::FromSeconds(8))
            if (-not $result) { throw 'Windows speech recognizer returned no result.' }
            if ($Action -eq 'WakeSelfTest' -and ($result.Text -ne $sample -or $result.Confidence -lt 0.7)) {
                throw 'The wake phrase did not pass recognition and confidence checks.'
            }
            $result.Text
        } finally {
            $synth.Dispose()
            $wave.Dispose()
        }
    } else {
        $recognizer.SetInputToDefaultAudioDevice()
        if ($Action -eq 'Probe') {
            'Default audio input opened successfully.'
        } elseif ($Action -eq 'Wake') {
            $deadline = [DateTime]::UtcNow.AddSeconds(30)
            while ([DateTime]::UtcNow -lt $deadline) {
                if ((Test-Path (Join-Path $root 'microphone-muted')) -or (Test-Path (Join-Path $root 'paused'))) { break }
                $result = $recognizer.Recognize([TimeSpan]::FromSeconds(3))
                if ($result -and $result.Confidence -ge 0.7) { $result.Text; break }
            }
        } else {
            $result = $recognizer.Recognize([TimeSpan]::FromSeconds(6))
            if ($result -and $result.Confidence -ge 0.5) { $result.Text }
        }
    }
} finally {
    $recognizer.Dispose()
}
