$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

& "$PSScriptRoot/build-exe.ps1"
& "$PSScriptRoot/build-msi.ps1"
