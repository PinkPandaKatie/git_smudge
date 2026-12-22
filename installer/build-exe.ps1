$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

. $PSScriptRoot/funcs.ps1

$PythonVersion = '3.14';
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$EnvironmentPath = Join-Path $PSScriptRoot '.venv'
$PythonPath = Join-Path $EnvironmentPath 'Scripts\python.exe'
$BuildPath = Join-Path $PSScriptRoot 'build'
$DistPath = Join-Path $PSScriptRoot 'dist'
$ExecutableDistPath = Join-Path $DistPath 'git-smudge'

$PythonLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
if ($null -eq $PythonLauncher) {
    throw "Python $PythonVersion and the Windows Python launcher (py.exe) are required."
}

if (-not (Test-Path $PythonPath)) {
    Invoke-Checked $PythonLauncher.Source @("-$PythonVersion", '-m', 'venv', $EnvironmentPath)
}

Invoke-Checked $PythonPath @('-m', 'pip', 'install', '--upgrade', 'pip')
Invoke-Checked $PythonPath @('-m', 'pip', 'install', '--upgrade', 'PyInstaller>=6,<7', $RepoRoot)

if (Test-Path $ExecutableDistPath) {
    Remove-Item -Path $ExecutableDistPath -Recurse -Force
}

$EntryPoint = Join-Path $PSScriptRoot 'entry_point.py'
$PyInstallerArguments = @(
    '-m', 'PyInstaller',
    '--noconfirm',
    '--clean',
    '--onedir',
    '--console',
    '--collect-data', 'argcomplete',
    '--name', 'git-smudge',
    '--contents-directory', 'git-smudge-runtime',
    '--distpath', $DistPath,
    '--workpath', $BuildPath,
    '--specpath', $BuildPath,
    '--paths', $RepoRoot,
    $EntryPoint
)
Invoke-Checked $PythonPath $PyInstallerArguments

$CompletionHelperPath = Join-Path $ExecutableDistPath 'git-smudge-runtime\argcomplete\bash_completion.d\_python-argcomplete'
Check-Path $CompletionHelperPath 'argcomplete Bash completion helper'

Write-Host "Built executable: $(Join-Path $ExecutableDistPath 'git-smudge.exe')"
