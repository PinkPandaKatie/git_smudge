
function Check-Path([string]$Path, [string]$Description) {
    if (-not (Test-Path $Path)) {
        throw "Expected $Description was not found: $Path"
    }
}

function Get-ProductVersion {
    $RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

    $VersionMatch = Select-String `
        -Path (Join-Path $RepoRoot 'git_smudge\__init__.py') `
        -Pattern '^VERSION\s*=\s*"(?<version>\d+\.\d+\.\d+)"\s*$'
    if ($null -eq $VersionMatch) {
        throw 'Could not read a three-part numeric version from git_smudge\__init__.py.'
    }
    return $VersionMatch.Matches[0].Groups['version'].Value

}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )

    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command '$Command $($Arguments -join ' ')' failed with exit code $LASTEXITCODE."
    }
}

function Get-PathToken([string]$RelativePath) {

    $Identity = "git-smudge-runtime/$($RelativePath.Replace('\', '/').ToUpperInvariant())"
    $Hasher = [System.Security.Cryptography.SHA256]::Create()
    try {
        $Bytes = $Hasher.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($Identity))
    }
    finally {
        $Hasher.Dispose()
    }
    [BitConverter]::ToString($Bytes).Replace('-', '').ToLowerInvariant()
}

function Get-ComponentGuid([string]$RelativePath) {

    $Token = Get-PathToken $RelativePath
    $GuidText = '{0}-{1}-{2}-{3}-{4}' -f `
        $Token.Substring(0, 8), `
        $Token.Substring(8, 4), `
        $Token.Substring(12, 4), `
        $Token.Substring(16, 4), `
        $Token.Substring(20, 12)
    "{$GuidText}"
}

function Get-RelativePath([string]$RuntimePath, [string]$FullPath) {

    $RelativePath = $FullPath.Substring($RuntimePath.Length).TrimStart('\')
    return $RelativePath
}
