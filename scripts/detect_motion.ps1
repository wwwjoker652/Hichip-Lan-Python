[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$InputFile,
    [Parameter(Mandatory=$true)][string]$BackgroundFile,
    [string]$OutputDirectory,
    [double]$AnalysisFps = 2.0,
    [switch]$NoAnnotatedVideo,
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $projectRoot "motion_results"
}
$inputPath = (Resolve-Path -LiteralPath $InputFile).Path
$backgroundPath = (Resolve-Path -LiteralPath $BackgroundFile).Path
$baseName = [IO.Path]::GetFileNameWithoutExtension($inputPath)
$jsonPath = Join-Path $OutputDirectory ($baseName + ".motion.json")
$csvPath = Join-Path $OutputDirectory ($baseName + ".scores.csv")
$arguments = @(
    (Join-Path $projectRoot "detect_motion.py"),
    $inputPath,
    "--background", $backgroundPath,
    "--output", $jsonPath,
    "--scores-csv", $csvPath,
    "--analysis-fps", $AnalysisFps.ToString([Globalization.CultureInfo]::InvariantCulture),
    "--exclude-roi", "0.00,0.00,1.00,0.07",
    "--exclude-roi", "0.13,0.27,0.18,0.34"
)
if (-not $NoAnnotatedVideo) {
    $arguments += @("--annotated-video", (Join-Path $OutputDirectory ($baseName + ".annotated.mp4")))
}
Push-Location $projectRoot
try {
    & $Python @arguments
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
