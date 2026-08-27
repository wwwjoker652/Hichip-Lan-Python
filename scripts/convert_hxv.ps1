[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$InputFile,
    [string]$OutputFile,
    [double]$Fps,
    [string]$AudioBitrate = "32k",
    [string]$KeepAlaw,
    [switch]$VideoOnly,
    [switch]$Overwrite,
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$inputPath = (Resolve-Path -LiteralPath $InputFile).Path
if ([string]::IsNullOrWhiteSpace($OutputFile)) {
    $OutputFile = [IO.Path]::ChangeExtension($inputPath, ".mp4")
}
$arguments = @(
    (Join-Path $projectRoot "convert_hxv.py"),
    $inputPath,
    $OutputFile
)
if ($PSBoundParameters.ContainsKey("Fps")) {
    $arguments += @("--fps", $Fps.ToString([Globalization.CultureInfo]::InvariantCulture))
}
$arguments += @("--audio-bitrate", $AudioBitrate)
if ($KeepAlaw) { $arguments += @("--keep-alaw", $KeepAlaw) }
if ($VideoOnly) { $arguments += "--video-only" }
if ($Overwrite) { $arguments += "--overwrite" }
& $Python @arguments
exit $LASTEXITCODE
