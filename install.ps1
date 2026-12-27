param(
    [ValidateSet('auto','cpu','cuda')][string]$Device='auto',
    [ValidateSet('small','large-v3')][string]$Model,
    [switch]$TranslationOnly,
    [switch]$LiveOnly
)
$ErrorActionPreference='Stop'
$env:PSModulePath = "$PSHOME\Modules;$env:PSModulePath"
Set-Location -LiteralPath $PSScriptRoot
if (![Environment]::Is64BitOperatingSystem) {throw 'Windows x64 required'}
function Fetch-Verified($url,$path,$sha) {
    if ((Test-Path -LiteralPath $path) -and ((Get-FileHash -LiteralPath $path).Hash -eq $sha)) {return}
    Write-Host "Downloading $path"
    curl.exe --fail --location --retry 3 --connect-timeout 30 --output "$path.part" "$url"
    if ($LASTEXITCODE -or (Get-FileHash -LiteralPath "$path.part").Hash -ne $sha) {throw "Download or checksum failed: $path"}
    Move-Item -LiteralPath "$path.part" -Destination $path -Force
}
if ($TranslationOnly) {
    $python = '.venv\Scripts\python.exe'
    if (!(Test-Path $python)) {throw 'Run install.cmd first.'}
    Write-Host 'NLLB-200 INT8 (~643 MB). CC BY-NC 4.0, non-commercial use only.'
    $manifest = Get-Content -Raw translation-model.json | ConvertFrom-Json
    New-Item -ItemType Directory -Force models/nllb | Out-Null
    foreach ($file in $manifest.files.psobject.Properties) {
        Fetch-Verified "https://huggingface.co/$($manifest.repo)/resolve/$($manifest.revision)/$($file.Name)" "models/nllb/$($file.Name)" $file.Value
    }
    & $python -X utf8 -c "from translation import translate; translate([dict(text='Hello world!')], 'en', 'ru', 42)"
    if ($LASTEXITCODE) {throw 'Translation check failed'}
    Write-Host 'Ready! Open translate.cmd or settings.cmd.'
    exit 0
}
if (!$Model -and !$LiveOnly) {
    $Model = 'small'
    if ((Read-Host 'Whisper model: [1] small (~0.5 GB, default), [2] large-v3 (~3 GB)') -eq '2') {$Model='large-v3'}
}
$automatic = $Device -eq 'auto'
if ($automatic) {
    $Device = 'cpu'
    if (Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue) {
        $driver = nvidia-smi.exe --query-gpu=driver_version --format=csv,noheader | Select-Object -First 1
        if ($driver -and ([version]$driver -ge [version]'528.33')) {$Device='cuda'}
    }
}
if (!$LiveOnly) {Write-Host "Installing $Model for $Device"}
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
if ($LiveOnly) {
    & $uv pip install --python $python --only-binary :all: -r requirements-live.txt
    if ($LASTEXITCODE) {throw 'Failed to install Vosk'}
    New-Item -ItemType Directory -Force models/vosk | Out-Null
    $models = Get-Content -Raw live-models.json | ConvertFrom-Json
    foreach ($entry in $models.psobject.Properties) {
        $name = $entry.Value.name
        $archive = "models/vosk/$name.zip"
        Fetch-Verified "https://alphacephei.com/vosk/models/$name.zip" $archive $entry.Value.sha256
        Expand-Archive -LiteralPath $archive -DestinationPath models/vosk -Force
    }
    & $python -X utf8 live.py --check
    if ($LASTEXITCODE) {throw 'Model check failed'}
    Write-Host 'Ready! Open live.cmd'
    exit 0
}
$req = if ($Device -eq 'cuda') {'requirements.txt'} else {'requirements-cpu.txt'}
& $uv pip install --python $python --only-binary :all: -r $req
if ($LASTEXITCODE) {throw 'Package installation failed. For CPU try install.cmd -Device cpu'}
& $uv pip check --python $python
if ($LASTEXITCODE) {throw 'Package check failed'}
$manifest = (Get-Content -Raw models.json | ConvertFrom-Json).$Model
foreach ($file in $manifest.files.psobject.Properties) {
    Fetch-Verified "https://huggingface.co/Systran/faster-whisper-$Model/resolve/$($manifest.revision)/$($file.Name)" "models/$Model/$($file.Name)" $file.Value
}
& $python transcribe.py --check $Model $Device
if ($LASTEXITCODE -and $automatic -and $Device -eq 'cuda') {
    Write-Warning 'CUDA check failed. Switching to CPU.'
    & $python transcribe.py --check $Model cpu
}
if ($LASTEXITCODE) {throw 'Model check failed. Try install.cmd -Device cpu'}
Write-Host 'Ready! Open start.cmd or drop a video on it.'
