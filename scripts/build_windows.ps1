[CmdletBinding()]
param([switch]$Installer, [string]$Python)
$ErrorActionPreference = 'Stop'
Set-Location (Join-Path $PSScriptRoot '..')
if ($env:OS -ne 'Windows_NT') { throw 'Run this build on Windows x64.' }
function Checked([scriptblock]$Step) {
    & $Step
    if ($LASTEXITCODE -ne 0) { throw "Build step failed ($LASTEXITCODE): $Step" }
}
if (-not (Test-Path .venv-build\Scripts\python.exe)) {
    if ($Python) { Checked { & $Python -m venv .venv-build } }
    else { Checked { py -3.12 -m venv .venv-build } }
}
$exe = (Resolve-Path .venv-build\Scripts\python.exe).Path
Checked { & $exe -c 'import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32' }
Checked { & $exe -m pip install --disable-pip-version-check -r requirements-build.txt }
Checked { & $exe -m unittest discover -v }
Checked { & $exe -m gt7 --self-test }
Checked { & $exe -m PyInstaller --noconfirm --clean GT7RaceEngineer.spec }
Checked { & $exe scripts/release_files.py }
$program = (Resolve-Path dist\GT7RaceEngineer\GT7RaceEngineer.exe).Path
$p = Start-Process -PassThru -Wait -FilePath $program -ArgumentList '--self-test'
if ($p.ExitCode -ne 0) { throw "Packaged EXE failed its self-test ($($p.ExitCode))" }
$zip = 'dist\GT7RaceEngineer-Windows-x64.zip'
Checked { & $exe -m zipfile -c $zip dist\GT7RaceEngineer }
if ($Installer) {
    $nsis = Get-Command makensis -ErrorAction SilentlyContinue
    $compiler = if ($nsis) { $nsis.Source } else { Join-Path ${env:ProgramFiles(x86)} 'NSIS\makensis.exe' }
    if (-not (Test-Path $compiler)) { throw 'Install NSIS 3.x to build the optional installer.' }
    Checked { & $compiler /INPUTCHARSET UTF8 installer\windows.nsi }
}
Get-FileHash $zip -Algorithm SHA256
if ($Installer) { Get-FileHash dist\GT7RaceEngineer-Setup-x64.exe -Algorithm SHA256 }
