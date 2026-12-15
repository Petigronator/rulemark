# Builds the Windows desktop demo: tests, PyInstaller folder, licences, leak check, zip, checksum.
# Run from the project root:  powershell -File scripts\build_desktop.ps1
# Any failing step stops the build (and nothing is zipped).
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
$py = ".venv\Scripts\python.exe"

# PyInstaller searches PATH for libraries. Keep only Windows itself, so that nothing from
# another program on this PC (it once took 41 files from Java) ends up in the download.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"

function Step($name, [scriptblock]$cmd) {
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    & $cmd
    if ($LASTEXITCODE -ne 0) { throw "Step failed: $name (exit $LASTEXITCODE)" }
}

$version = & $py -c "import rulemark; print(rulemark.__version__)"
Write-Host "Rulemark $version"

Step "1/6 pytest"           { & $py -m pytest -q }
Step "2/6 ruff"             { & $py -m ruff check . }
Step "3/6 PyInstaller"      { & $py -m PyInstaller --clean --noconfirm --distpath dist --workpath build packaging\rulemark.spec }
Step "4/6 licences"         { & $py scripts\make_licenses.py dist\Rulemark build\rulemark\PYZ-00.toc }
# Leak check (lesson 8). With a local .env present it also searches the bundle for
# those real values; with none present it still runs every other rule.
Step "5/6 leak check"       { & $py scripts\check_bundle.py dist\Rulemark }

Step "6/6 zip + checksum" {
    New-Item -ItemType Directory -Force release | Out-Null
    $zip = "release\Rulemark-$version-win-x64.zip"
    if (Test-Path $zip) { Remove-Item $zip }
    Compress-Archive -Path dist\Rulemark -DestinationPath $zip -CompressionLevel Optimal
    $hash = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
    "$hash  $(Split-Path $zip -Leaf)" | Set-Content -Encoding ascii release\SHA256SUMS.txt
    $mb = [math]::Round((Get-Item $zip).Length / 1MB, 1)
    Write-Host "`nBuild OK"
    Write-Host "  folder: $(Resolve-Path dist\Rulemark)"
    Write-Host "  zip:    $(Resolve-Path $zip)  ($mb MB)"
    Write-Host "  sha256: $hash"
    $global:LASTEXITCODE = 0
}
