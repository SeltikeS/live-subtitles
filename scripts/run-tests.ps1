param(
    [ValidateSet('cpp','faster')][string[]]$Engines = @('cpp','faster'),
    [ValidateSet('small','large-v3')][string[]]$Sizes = @('small','large-v3')
)
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force results | Out-Null
foreach ($engine in $Engines) {
    foreach ($size in $Sizes) {
        foreach ($sample in 'ru','en','silence','speech') {
            $video = "samples/$sample.mp4"
            $lang = 'en'
            $extra = @()
            if ($sample -eq 'speech') {
                $video = 'samples/speech.mov'
                if (!(Test-Path $video)) { continue }
                $lang = 'auto'
            } elseif ($sample -ne 'silence') {
                $lang = $sample
                $extra = @('--reference',"samples/$sample.txt")
            }
            $base = "results/$engine-$size-$sample"
            $result = & .venv/Scripts/python src/benchmark.py $video $lang $engine $size @extra 2> "$base.log"
            if ($LASTEXITCODE) {throw "See $base.log"}
            $result | Set-Content "$base.json" -Encoding utf8
            $result | ConvertFrom-Json | Select-Object video,engine,size,seconds,baseline_mib,peak_mib,wer,@{Name='chars';Expression={$_.text.Length}}
        }
    }
}
