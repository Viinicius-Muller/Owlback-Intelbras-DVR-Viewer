# Builds the Owlback installer, dist\Owlback-Setup-<version>.exe, with ffmpeg inside.
#
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Version 1.0.0
#
# Needs Python 3.12 (PyInstaller is installed in build\venv, not in your Python) and Inno Setup 6:
#   winget install JRSoftware.InnoSetup
# ffmpeg is downloaded once, into build\ffmpeg. Delete that folder to get a newer one.
param(
    [string]$Version = '0.0.0',
    # LGPL build: everything Owlback needs (copying H.264, encoding AAC) and nothing under the GPL
    [string]$FfmpegUrl = 'https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/latest/ffmpeg-n9.1-latest-win64-lgpl-9.1.zip',
    [string]$PyInstaller = '6.22.3'
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'    # Invoke-WebRequest is many times slower with its progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$root = Split-Path $PSScriptRoot
$build = Join-Path $root 'build'
New-Item -ItemType Directory -Force $build | Out-Null

function Invoke-Checked {
    param([string]$Exe, [string[]]$Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed ($LASTEXITCODE)" }
}

# 1. Owlback.exe, in build\dist\Owlback
$venv = Join-Path $build 'venv'
$python = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $python)) {
    if ($env:pythonLocation) { Invoke-Checked (Join-Path $env:pythonLocation 'python.exe') @('-m', 'venv', $venv) }   # GitHub Actions
    elseif (Get-Command py -ErrorAction SilentlyContinue) { Invoke-Checked py @('-3.12', '-m', 'venv', $venv) }
    else { Invoke-Checked python @('-m', 'venv', $venv) }
}
Invoke-Checked $python @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', "pyinstaller==$PyInstaller")
Invoke-Checked $python @('-m', 'PyInstaller', '--noconfirm', '--clean', '--log-level', 'WARN',
    '--distpath', (Join-Path $build 'dist'), '--workpath', (Join-Path $build 'work'),
    (Join-Path $PSScriptRoot 'owlback.spec'))

# 2. ffmpeg.exe, its license, and where its source is, in build\ffmpeg
$ffmpeg = Join-Path $build 'ffmpeg'
if (-not (Test-Path (Join-Path $ffmpeg 'ffmpeg.exe'))) {
    $zip = Join-Path $build 'ffmpeg.zip'
    $unpacked = Join-Path $build 'ffmpeg-unpacked'
    Invoke-WebRequest $FfmpegUrl -OutFile $zip -UseBasicParsing
    if (Test-Path $unpacked) { Remove-Item -Recurse -Force $unpacked }
    Expand-Archive $zip $unpacked
    $top = Get-ChildItem $unpacked -Directory | Select-Object -First 1
    New-Item -ItemType Directory -Force $ffmpeg | Out-Null
    Copy-Item (Join-Path $top.FullName 'bin\ffmpeg.exe') $ffmpeg
    Copy-Item (Join-Path $top.FullName 'LICENSE.txt') $ffmpeg
    $about = (& (Join-Path $ffmpeg 'ffmpeg.exe') -hide_banner -version | Select-Object -First 1)
    @(
        'ffmpeg, used by Owlback to save MP4 files. It is a separate program, under the LGPL (LICENSE.txt).',
        '',
        $about,
        "Downloaded from $FfmpegUrl",
        'Source code: https://ffmpeg.org/download.html and https://github.com/FFmpeg-Builds/FFmpeg-Builds'
    ) | Set-Content -Encoding ASCII (Join-Path $ffmpeg 'README.txt')
    Remove-Item -Recurse -Force $unpacked, $zip
}

# 3. The installer, in dist
$iscc = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { $iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source }
if (-not $iscc) { throw 'Inno Setup 6 not found: winget install JRSoftware.InnoSetup' }
Invoke-Checked $iscc @('/Q', "/DAppVersion=$Version", (Join-Path $PSScriptRoot 'owlback.iss'))

$setup = Join-Path $root "dist\Owlback-Setup-$Version.exe"
Write-Output "$setup  $([math]::Round((Get-Item $setup).Length / 1MB, 1)) MB"
