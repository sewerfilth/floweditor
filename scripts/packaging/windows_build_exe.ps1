# Builds a Windows .exe via PyInstaller.
#
# Prereqs:
#   py -m pip install -e '.[build]'
#   py -m pip install -r requirements.txt
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts\packaging\windows_build_exe.ps1

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root

py -3 scripts\packaging\build_runtime.py --clean --onefile
Write-Host "Built artifacts in dist\\"