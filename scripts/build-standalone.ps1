param([string]$PythonExecutable = 'python', [string]$ReleaseRoot = 'release')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$release = [IO.Path]::GetFullPath($ReleaseRoot)
$work = Join-Path $release 'standalone-build'
New-Item -ItemType Directory -Force -Path $work | Out-Null
& $PythonExecutable -m PyInstaller --onefile --console --name ARX-5.0.0-beta.1-CLI-Windows-x64 --noconfirm --clean `
    --icon (Join-Path $root 'src/arx/knowledge/arx.ico') --add-data "$(Join-Path $root 'src/arx/knowledge/*.json');arx/knowledge" `
    --paths (Join-Path $root 'src') --specpath $work --workpath $work --distpath $release (Join-Path $root 'packaging/arx_cli_entry.py')
if ($LASTEXITCODE) { throw 'Standalone application build failed' }

