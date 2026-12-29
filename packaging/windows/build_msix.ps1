<#
.SYNOPSIS
  Build Grooveborn for the Microsoft Store: tests -> PyInstaller -> MSIX.

.DESCRIPTION
  Requirements on the build PC:
    * uv (https://docs.astral.sh/uv/) — Python 3.15.3 is installed by uv automatically
    * Windows 10/11 SDK (for MakeAppx.exe): https://developer.microsoft.com/windows/downloads/windows-sdk/

  Values for the package identity come from Partner Center
  (Grooveborn -> Product management -> Product identity). Put them in
  packaging\windows\store.env (see store.env.example) or pass them as parameters.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File packaging\windows\build_msix.ps1
  powershell -ExecutionPolicy Bypass -File packaging\windows\build_msix.ps1 -Register   # install locally for testing
#>
param(
    [string]$IdentityName = "",
    [string]$Publisher = "",
    [string]$PublisherDisplayName = "",
    [string]$Version = "",
    [switch]$SkipTests,
    [switch]$Register
)
$ErrorActionPreference = "Stop"
$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root

# ---- identity --------------------------------------------------------------------------
$envFile = Join-Path $PSScriptRoot "store.env"
if (Test-Path $envFile) {
    Get-Content $envFile | Where-Object { $_ -match '^\s*[^#].*=' } | ForEach-Object {
        $k, $v = $_ -split '=', 2
        Set-Item -Path "Env:$($k.Trim())" -Value $v.Trim()
    }
}
if (-not $IdentityName) { $IdentityName = $env:GROOVEBORN_IDENTITY_NAME }
if (-not $Publisher) { $Publisher = $env:GROOVEBORN_PUBLISHER }
if (-not $PublisherDisplayName) { $PublisherDisplayName = $env:GROOVEBORN_PUBLISHER_DISPLAY_NAME }
if (-not $IdentityName -or -not $Publisher -or -not $PublisherDisplayName) {
    throw "Package identity is missing. Copy packaging\windows\store.env.example to store.env and fill it from Partner Center."
}

# ---- version (Store needs 4 parts, last = 0) -------------------------------------------------
if (-not $Version) {
    $py = (uv run python -c "import grooveborn; print(grooveborn.__version__)").Trim()
    $Version = "$py.0"
}
Write-Host "Building Grooveborn $Version for $IdentityName" -ForegroundColor Cyan

# ---- build ---------------------------------------------------------------------------------------
uv sync
if ($LASTEXITCODE) { throw "uv sync failed" }
if (-not $SkipTests) { uv run pytest; if ($LASTEXITCODE) { throw "Tests failed" } }
uv run python packaging\make_assets.py
if ($LASTEXITCODE) { throw "The icons couldn't be made" }
uv run python packaging\stem_model.py  # the network of "Separate into Tracks"; downloaded and made only once
if ($LASTEXITCODE) { throw "The separation model couldn't be made" }
uv run pyinstaller packaging\grooveborn.spec --noconfirm --clean --distpath dist --workpath build\pyinstaller
if ($LASTEXITCODE) { throw "PyInstaller failed" }

if (Get-ChildItem "dist\Grooveborn" -Recurse -Filter "*-asio.dll") {
    throw "The build contains an ASIO library: it needs Steinberg's signed licence (THIRD_PARTY_NOTICES.md)"
}

if (-not (Get-ChildItem "dist\Grooveborn" -Recurse -Filter "stem-fission-*.safetensors")) {
    throw "The build has no separation model (packaging\stem_model.py)"
}

# ---- stage MSIX layout ----------------------------------------------------------------------------
$Stage = Join-Path $Root "build\msix"
if (Test-Path $Stage) { Remove-Item -Recurse -Force $Stage }
New-Item -ItemType Directory -Force $Stage | Out-Null
Copy-Item -Recurse "dist\Grooveborn" (Join-Path $Stage "Grooveborn")
Copy-Item -Recurse "packaging\windows\Assets" (Join-Path $Stage "Assets")
Copy-Item "LICENSE", "THIRD_PARTY_NOTICES.md" $Stage
$manifest = Get-Content "packaging\windows\AppxManifest.xml" -Raw
$manifest = $manifest.Replace("{{IDENTITY_NAME}}", $IdentityName).Replace("{{PUBLISHER}}", $Publisher)
$manifest = $manifest.Replace("{{PUBLISHER_DISPLAY_NAME}}", $PublisherDisplayName).Replace("{{VERSION}}", $Version)
[IO.File]::WriteAllText((Join-Path $Stage "AppxManifest.xml"), $manifest, [Text.UTF8Encoding]::new($false))

if ($Register) {
    # Developer Mode must be on (Settings -> System -> For developers). No signing needed.
    Add-AppxPackage -Register (Join-Path $Stage "AppxManifest.xml")
    Write-Host "Registered. Start Grooveborn from the Start menu." -ForegroundColor Green
    exit 0
}

# ---- pack -------------------------------------------------------------------------------------------
$makeappx = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\makeappx.exe" -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending | Select-Object -First 1
if (-not $makeappx) { throw "MakeAppx.exe not found. Install the Windows SDK." }
$Out = Join-Path $Root "dist\Grooveborn-$Version-x64.msix"
& $makeappx.FullName pack /d $Stage /p $Out /o
if ($LASTEXITCODE) { throw "MakeAppx failed" }
Write-Host "`nDone: $Out" -ForegroundColor Green
Write-Host "Upload this .msix in Partner Center -> Submissions -> Packages (the Store signs it)."
