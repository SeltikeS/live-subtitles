param(
    [ValidateSet('auto','cpu','cuda')][string]$Device='auto',
    [ValidateSet('small','large-v3')][string]$Model='small',
    [ValidateSet('small','large-v3','nllb','gigaam','gigaam-cuda','punctuation')][string]$Download,
    [switch]$Translation
)
$ErrorActionPreference='Stop'
$env:PSModulePath = "$PSHOME\Modules;$env:PSModulePath"
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$env:PYTHONPATH = Join-Path $PWD 'src'
if (![Environment]::Is64BitOperatingSystem) {throw 'Windows x64 required'}
function Fetch-Verified($url,$path,$sha) {
    if ((Test-Path -LiteralPath $path) -and ((Get-FileHash -LiteralPath $path).Hash -eq $sha)) {return}
    Write-Host "Downloading $path"
    curl.exe --fail --location --retry 3 --connect-timeout 30 --output "$path.part" "$url"
    if ($LASTEXITCODE -or (Get-FileHash -LiteralPath "$path.part").Hash -ne $sha) {throw "Download or checksum failed: $path"}
    Move-Item -LiteralPath "$path.part" -Destination $path -Force
}

function Install-Weights([string]$name) {
    if ($name -in 'gigaam','gigaam-cuda') {
        $manifest = Get-Content -Raw config/gigaam.json | ConvertFrom-Json
        $repo = $manifest.repo
        if ($name -eq 'gigaam-cuda') {
            $tool = if (Test-Path .runtime/uv.exe) {'.runtime/uv.exe'} else {'uv.exe'}
            if (!(Test-Path .venv/Lib/site-packages/nvidia/cudnn/bin)) {
                throw 'Run install.cmd -Device cuda first.'
            }
            & $tool pip install --python .venv/Scripts/python.exe --target .runtime/giga-cuda --only-binary :all: --no-deps -r config/requirements-giga-cuda.txt
            if ($LASTEXITCODE) {throw 'GPU runtime installation failed'}
            $manifest.files.psobject.Properties.Remove('v3_e2e_ctc.int8.onnx')
            $manifest.files | Add-Member -NotePropertyName 'v3_e2e_ctc.onnx' -NotePropertyValue $manifest.cuda
            $name = 'gigaam'
        }
    } elseif ($name -eq 'punctuation') {
        $manifest = Get-Content -Raw config/punctuation.json | ConvertFrom-Json
        $repo = $manifest.repo
        New-Item -ItemType Directory -Force models/punctuation/onnx | Out-Null
    } elseif ($name -eq 'nllb') {
        Write-Host 'NLLB-200 INT8 (~643 MB). CC BY-NC 4.0, non-commercial use only.'
        $manifest = Get-Content -Raw config/translation-model.json | ConvertFrom-Json
        $repo = $manifest.repo
    } else {
        $manifest = (Get-Content -Raw config/models.json | ConvertFrom-Json).$name
        $repo = "Systran/faster-whisper-$name"
    }
    New-Item -ItemType Directory -Force "models/$name" | Out-Null
    foreach ($file in $manifest.files.psobject.Properties) {
        Fetch-Verified "https://huggingface.co/$repo/resolve/$($manifest.revision)/$($file.Name)" "models/$name/$($file.Name)" $file.Value
    }
}
if ($Download) {
    Install-Weights $Download
    exit 0
}

$automatic = $Device -eq 'auto'
if ($automatic) {
    $Device = 'cpu'
    if (Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue) {
        $driver = nvidia-smi.exe --query-gpu=driver_version --format=csv,noheader | Select-Object -First 1
        if ($driver -and ([version]$driver -ge [version]'528.33')) {$Device='cuda'}
    }
}
Write-Host "Installing Live Subtitles ($Model, $Device)"
New-Item -ItemType Directory -Force .runtime,"models/$Model" | Out-Null
$uv = '.runtime\uv.exe'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $PSScriptRoot '.runtime\python'
Fetch-Verified 'https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip' '.runtime\uv.zip' '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
Expand-Archive -LiteralPath .runtime\uv.zip -DestinationPath .runtime -Force
$python = '.venv\Scripts\python.exe'
if (!(Test-Path $python)) {
    & $uv venv --managed-python --python 3.12 .venv
    if ($LASTEXITCODE) {throw 'Failed to prepare Python 3.12'}
}
$req = if ($Device -eq 'cuda') {'config/requirements.txt'} else {'config/requirements-ui.txt'}
& $uv pip install --python $python --only-binary :all: -r $req
if ($LASTEXITCODE) {throw 'Package installation failed. For CPU try install.cmd -Device cpu'}
& $uv pip check --python $python
if ($LASTEXITCODE) {throw 'Package check failed'}
New-Item -ItemType Directory -Force models/vosk | Out-Null
$models = Get-Content -Raw config/live-models.json | ConvertFrom-Json
foreach ($entry in $models.psobject.Properties) {
    $name = $entry.Value.name
    $archive = "models/vosk/$name.zip"
    Fetch-Verified "https://alphacephei.com/vosk/models/$name.zip" $archive $entry.Value.sha256
    Expand-Archive -LiteralPath $archive -DestinationPath models/vosk -Force
}
& $python -X utf8 src/live.py --check
if ($LASTEXITCODE) {throw 'Model check failed'}

Install-Weights $Model
if ($Translation) {Install-Weights 'nllb'}
& $python -X utf8 src/transcribe.py --init-settings --check $Model $Device
if ($LASTEXITCODE -and $automatic -and $Device -eq 'cuda') {
    Write-Warning 'CUDA check failed. Switching to CPU.'
    & $python -X utf8 src/transcribe.py --init-settings --check $Model cpu
}
if ($LASTEXITCODE) {throw 'Model check failed. Try install.cmd -Device cpu'}
& $python -X utf8 src/desktop.py --check
if ($LASTEXITCODE) {throw 'Desktop check failed'}
Write-Host 'Ready! Open start.cmd'
