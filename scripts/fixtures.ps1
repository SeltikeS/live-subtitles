Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force samples | Out-Null
$ffmpeg = & .venv/Scripts/python -c 'import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())'
$lines = @{
    ru = @('Сегодня мы проверяем, как работают субтитры на русском языке.', 'После длинной паузы голос должен снова появиться на экране.')
    en = @('There is a small blue house across the river.', 'After a long pause, the children came back from school.')
}
foreach ($lang in $lines.Keys) {
    $voice = New-Object -ComObject SAPI.SpVoice
    $id = if ($lang -eq 'ru') {'419'} else {'409'}
    $voice.Voice = $voice.GetVoices("Language=$id").Item(0)
    foreach ($i in 0,1) {
        $stream = New-Object -ComObject SAPI.SpFileStream
        $stream.Open("$PWD\samples\$lang$i.wav", 3)
        $voice.AudioOutputStream = $stream
        [void]$voice.Speak($lines[$lang][$i])
        $stream.Close()
    }
    $lines[$lang] -join ' ' | Set-Content "samples/$lang.txt" -Encoding utf8
    & $ffmpeg -v error -y -i "samples/${lang}0.wav" -i "samples/${lang}1.wav" -f lavfi -i 'color=s=320x180:r=5' -filter_complex '[0:a]apad=pad_dur=8[a];[a][1:a]concat=n=2:v=0:a=1[out]' -map 2:v -map '[out]' -shortest -c:v libx264 -c:a aac "samples/$lang.mp4"
    if ($LASTEXITCODE) {throw 'FFmpeg failed'}
}
& $ffmpeg -v error -y -f lavfi -i 'color=s=320x180:r=5' -f lavfi -i 'anullsrc=r=16000:cl=mono' -t 12 -c:v libx264 -c:a aac samples/silence.mp4
if ($LASTEXITCODE) {throw 'FFmpeg failed'}
