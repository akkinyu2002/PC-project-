param(
    [string]$Version = "1.0.0",
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

Write-Host "Installing build dependencies..."
py -3 -m pip install -r requirements.txt
py -3 -m pip install pyinstaller --default-timeout 300 --retries 10

Write-Host "Cleaning old build outputs..."
Remove-Item -LiteralPath "$ProjectRoot\build" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath "$ProjectRoot\dist" -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path "$ProjectRoot\release" -Force | Out-Null

Write-Host "Building SystemOptimizer.exe..."
py -3 -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --name SystemOptimizer `
    --collect-all yaml `
    optimizer.py

$ExePath = Join-Path $ProjectRoot "dist\SystemOptimizer.exe"
if (-not (Test-Path $ExePath)) {
    throw "Build failed: executable not found at $ExePath"
}

Write-Host "Executable ready: $ExePath"

if ($SkipInstaller) {
    Write-Host "Skipping installer build because -SkipInstaller was provided."
    exit 0
}

$Iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $Iscc) {
    $DefaultIsccPath = @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1

    if ($DefaultIsccPath) {
        $Iscc = @{ Source = $DefaultIsccPath }
    }
}

if (-not $Iscc) {
    Write-Warning "Inno Setup compiler (iscc) is not installed."
    Write-Warning "Install Inno Setup, then run: .\build_windows.ps1 -Version $Version"
    exit 0
}

Write-Host "Building setup installer..."
& $Iscc.Source "/DMyAppVersion=$Version" "$ProjectRoot\installer\SystemOptimizer.iss"

$Installer = Get-ChildItem "$ProjectRoot\release\SystemOptimizerSetup_*.exe" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1

if ($Installer) {
    Write-Host "Installer ready: $($Installer.FullName)"
} else {
    Write-Warning "Installer build ran, but output was not found in release\."
}
