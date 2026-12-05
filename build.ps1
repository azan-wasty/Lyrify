param(
    [ValidateSet("All", "App", "Installer", "Checksums")]
    [string]$Stage = "All"
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$version = (python -c "from src.version import APP_VERSION; print(APP_VERSION)").Trim()
if ($LASTEXITCODE -ne 0) { throw "Could not read APP_VERSION" }

if ($Stage -in @("All", "App")) {
    python -m pip install --user -q -r requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed" }

    New-Item -ItemType Directory -Force assets | Out-Null
    python -c "from src.core.tray import create_tray_image as c; c(256, 256).save('assets/lyrify.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
    if ($LASTEXITCODE -ne 0) { throw "App icon generation failed" }

    python tools\generate_version_info.py assets\version_info.generated.txt
    if ($LASTEXITCODE -ne 0) { throw "Windows version resource generation failed" }

    python -m PyInstaller --noconfirm --clean lyrify.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

    Copy-Item dist\Lyrify.exe dist\Lyrify.scr -Force
    Write-Host "Built unsigned app binaries (version $version)" -ForegroundColor Green
}

if ($Stage -in @("All", "Installer")) {
    foreach ($binary in @("dist\Lyrify.exe", "dist\Lyrify.scr")) {
        if (-not (Test-Path $binary)) { throw "Required app binary not found: $binary" }
    }

    $iscc = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1

    if ($iscc) {
        & $iscc "/DAppVersion=$version" installer\lyrify.iss
        if ($LASTEXITCODE -ne 0) { throw "Installer build failed" }
        Write-Host "Built installer: dist\Lyrify-Setup-$version.exe" -ForegroundColor Green
    } elseif ($Stage -eq "Installer") {
        throw "Inno Setup 6 was not found; it is required for the installer stage"
    } else {
        Write-Host "Inno Setup not found - skipped the optional local installer build." -ForegroundColor Yellow
    }
}

if ($Stage -in @("All", "Checksums")) {
    $releaseFiles = Get-ChildItem dist -File | Where-Object {
        $_.Name -in @("Lyrify.exe", "Lyrify.scr", "Lyrify-Setup-$version.exe")
    } | Sort-Object Name
    if (-not $releaseFiles) { throw "No release binaries found for checksum generation" }

    $lines = @()
    foreach ($file in $releaseFiles) {
        $hash = (Get-FileHash $file.FullName -Algorithm SHA256).Hash.ToLower()
        $lines += "$hash  $($file.Name)"
    }
    $lines | Set-Content -Encoding ascii (Join-Path dist "SHA256SUMS.txt")
    Write-Host "Wrote dist\SHA256SUMS.txt" -ForegroundColor Green
}
