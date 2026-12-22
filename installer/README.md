# Building the Windows installer

Build the installer on 64-bit Windows with Python 3.11, the Python launcher
(`py`), and the .NET SDK available. Install the open-source WiX Toolset CLI
once:

```powershell
dotnet tool install --global wix
wix --acceptEula wix7 extension add --global WixToolset.UI.wixext
```

From the repository root, build the executable and MSI:

```powershell
powershell -ExecutionPolicy Bypass -File installer/build-all.ps1
```

The executable build creates an isolated environment under `installer/` and
uses PyInstaller in one-directory mode. The MSI build rebuilds the executable
before packaging it. Both outputs are placed under `installer/dist/`.

The MSI is a per-machine installer and requires an existing machine-wide Git
for Windows installation. It installs `git-smudge.exe` alongside `git.exe` in
Git's `cmd` directory and its private PyInstaller runtime files in a
`git-smudge-runtime` subdirectory. Git Bash can invoke the executable through
its PATH. After a successful installation, the installer displays a completion
message with the project homepage address. It does not require the user to
accept a license. Rebuilding an MSI without changing the product version
upgrades the previously installed build instead of creating another app entry.
