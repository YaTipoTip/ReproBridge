$ErrorActionPreference = 'Stop'
Set-Location "$PSScriptRoot/.."
py -3 -m venv .venv
if ($LASTEXITCODE) { throw 'venv failed' }
$wheel = (Get-ChildItem dist/*.whl).FullName
& .\.venv\Scripts\python.exe -m pip install --no-index --no-deps $wheel
if ($LASTEXITCODE) { throw 'pip failed' }
Write-Output 'Activate with .\.venv\Scripts\Activate.ps1'
