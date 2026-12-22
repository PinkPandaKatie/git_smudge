$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

. $PSScriptRoot/funcs.ps1

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

$PayloadPath = Join-Path $PSScriptRoot 'dist\git-smudge'
$ExecutablePath = Join-Path $PayloadPath 'git-smudge.exe'
$RuntimePath = Join-Path $PayloadPath 'git-smudge-runtime'

Check-Path $ExecutablePath 'PyInstaller output executable'
Check-Path $RuntimePath 'PyInstaller runtime directory'

$Wix = Get-Command wix.exe -ErrorAction SilentlyContinue
if ($null -eq $Wix) {
    throw 'WiX Toolset CLI was not found. Install it with: dotnet tool install --global wix'
}

$Version = Get-ProductVersion

if (-not (Test-Path $ExecutablePath)) {
    throw "Expected PyInstaller output was not found: $ExecutablePath"
}

$OutputPath = Join-Path $PSScriptRoot "dist\git-smudge-$Version-x64.msi"
$WxsPath = Join-Path $PSScriptRoot 'Product.wxs'
$RuntimeWxsPath = Join-Path $PSScriptRoot 'dist\RuntimeFiles.wxs'

$RuntimeFiles = @(Get-ChildItem -LiteralPath $RuntimePath -File -Recurse | Sort-Object FullName)
if ($RuntimeFiles.Count -eq 0) {
    throw "No PyInstaller runtime files were found in: $RuntimePath"
}

$RuntimeWxsLines = [System.Collections.Generic.List[string]]::new()
$RuntimeComponentIds = [System.Collections.Generic.List[string]]::new()
$RuntimeWxsLines.Add('<?xml version="1.0" encoding="UTF-8"?>')
$RuntimeWxsLines.Add('<Wix xmlns="http://wixtoolset.org/schemas/v4/wxs">')
$RuntimeWxsLines.Add('  <Fragment>')
$RuntimeWxsLines.Add('    <DirectoryRef Id="GITSMUDGERUNTIMEDIR">')

function Add-RuntimeDirectoryContents {
    param(
        [System.IO.DirectoryInfo]$Directory,
        [int]$IndentLevel
    )

    $Indent = ' ' * $IndentLevel
    $Files = @(Get-ChildItem -LiteralPath $Directory.FullName -File | Sort-Object Name)
    foreach ($File in $Files) {
        $RelativePath = Get-RelativePath $RuntimePath $File.FullName
        $PathToken = Get-PathToken $RelativePath
        $ComponentId = "RuntimeFile_$($PathToken.Substring(0, 24))"
        $Guid = Get-ComponentGuid $RelativePath
        $Source = [System.Security.SecurityElement]::Escape($File.FullName)

        $RuntimeWxsLines.Add(("$Indent<Component Id=`"$ComponentId`" Guid=`"$Guid`">"))
        $RuntimeWxsLines.Add(("$Indent  <File Id=`"${ComponentId}_File`" Source=`"$Source`" KeyPath=`"yes`" />"))
        $RuntimeWxsLines.Add(("$Indent</Component>"))
        $RuntimeComponentIds.Add($ComponentId)
    }

    $Directories = @(Get-ChildItem -LiteralPath $Directory.FullName -Directory | Sort-Object Name)
    foreach ($ChildDirectory in $Directories) {
        $RelativePath = Get-RelativePath $RuntimePath $ChildDirectory.FullName
        $PathToken = Get-PathToken $RelativePath
        $DirectoryId = "RuntimeDir_$($PathToken.Substring(0, 24))"
        $Name = [System.Security.SecurityElement]::Escape($ChildDirectory.Name)
        $RuntimeWxsLines.Add(("$Indent<Directory Id=`"$DirectoryId`" Name=`"$Name`">"))
        Add-RuntimeDirectoryContents $ChildDirectory ($IndentLevel + 2)
        $RuntimeWxsLines.Add(("$Indent</Directory>"))
    }
}

Add-RuntimeDirectoryContents ([System.IO.DirectoryInfo]$RuntimePath) 6
$RuntimeWxsLines.Add('    </DirectoryRef>')
$RuntimeWxsLines.Add('  </Fragment>')
$RuntimeWxsLines.Add('  <Fragment>')
$RuntimeWxsLines.Add('    <ComponentGroup Id="RuntimeFiles">')
foreach ($ComponentId in $RuntimeComponentIds) {
    $RuntimeWxsLines.Add("      <ComponentRef Id=`"$ComponentId`" />")
}
$RuntimeWxsLines.Add('    </ComponentGroup>')
$RuntimeWxsLines.Add('  </Fragment>')
$RuntimeWxsLines.Add('</Wix>')
Set-Content -LiteralPath $RuntimeWxsPath -Value $RuntimeWxsLines -Encoding UTF8

$WixArguments = @(
    'build',
    $WxsPath,
    $RuntimeWxsPath,
    '--acceptEula', 'wix7',
    '-ext', 'WixToolset.UI.wixext',
    '-arch', 'x64',
    '-d', "Version=$Version",
    '-d', "PayloadDir=$PayloadPath",
    '-o', $OutputPath
)
Invoke-Checked $Wix.Source $WixArguments

Write-Host "Built installer: $OutputPath"
