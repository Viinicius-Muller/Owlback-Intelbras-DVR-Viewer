# Downloads the ffmpeg that goes in the installer: ffmpeg.exe, its license, and where its source is.
#
#   packaging\get-ffmpeg.ps1 -Destination build\ffmpeg [-Probe]
#
# -Probe adds ffprobe.exe, which the tests use to check MP4 files; the installer does not need it.
# The tests on GitHub use this too, with the project's ffmpeg folder as destination, so they check what is shipped.
param(
    [Parameter(Mandatory = $true)][string]$Destination,
    [switch]$Probe,
    # LGPL build: everything Owlback needs (copying H.264, encoding AAC) and nothing under the GPL
    [string]$Url = 'https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/latest/ffmpeg-n9.1-latest-win64-lgpl-9.1.zip'
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'    # Invoke-WebRequest is many times slower with its progress bar
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$work = Join-Path ([IO.Path]::GetTempPath()) "owlback-ffmpeg-$PID"
New-Item -ItemType Directory -Force $work, $Destination | Out-Null
try {
    $zip = Join-Path $work 'ffmpeg.zip'
    Invoke-WebRequest $Url -OutFile $zip -UseBasicParsing
    Expand-Archive $zip (Join-Path $work 'unpacked')
    $top = (Get-ChildItem (Join-Path $work 'unpacked') -Directory | Select-Object -First 1).FullName
    $programs = if ($Probe) { 'ffmpeg.exe', 'ffprobe.exe' } else { 'ffmpeg.exe' }
    foreach ($name in $programs) { Copy-Item (Join-Path $top "bin\$name") $Destination }
    Copy-Item (Join-Path $top 'LICENSE.txt') $Destination
    $about = (& (Join-Path $Destination 'ffmpeg.exe') -hide_banner -version | Select-Object -First 1)
    @(
        'ffmpeg, used by Owlback to save MP4 files. It is a separate program, under the LGPL (LICENSE.txt).',
        '',
        $about,
        "Downloaded from $Url",
        'Source code: https://ffmpeg.org/download.html and https://github.com/FFmpeg-Builds/FFmpeg-Builds'
    ) | Set-Content -Encoding ASCII (Join-Path $Destination 'README.txt')
    Write-Output $about
}
finally {
    Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
}
