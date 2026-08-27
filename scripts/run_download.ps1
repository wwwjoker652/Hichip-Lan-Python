[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Uid,
    [Parameter(Mandatory=$true)][string]$CameraIp,
    [string]$Username = "admin",
    [Parameter(Mandatory=$true)][string]$Date,
    [string]$Start,
    [string]$End,
    [int[]]$Index,
    [string]$OutputDirectory,
    [switch]$ListOnly,
    [switch]$Overwrite,
    [string]$Python = "python",
    [double]$ConnectTimeout = 8.0,
    [double]$CommandTimeout = 15.0
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $projectRoot "downloads"
}
$oldPassword = [Environment]::GetEnvironmentVariable("HICHIP_CAMERA_PASSWORD", "Process")
$changedPassword = $false
$bstr = [IntPtr]::Zero
try {
    $pythonCommand = Get-Command $Python -ErrorAction Stop
    if ([string]::IsNullOrEmpty($oldPassword)) {
        $secure = Read-Host "Camera password" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
        [Environment]::SetEnvironmentVariable("HICHIP_CAMERA_PASSWORD", $plain, "Process")
        $plain = $null
        $changedPassword = $true
    }
    $arguments = @(
        (Join-Path $projectRoot "download_records.py"),
        "--uid", $Uid, "--camera-ip", $CameraIp, "--username", $Username,
        "--date", $Date, "--output-directory", $OutputDirectory,
        "--connect-timeout", $ConnectTimeout.ToString([Globalization.CultureInfo]::InvariantCulture),
        "--command-timeout", $CommandTimeout.ToString([Globalization.CultureInfo]::InvariantCulture)
    )
    if ($Start) { $arguments += @("--start", $Start) }
    if ($End) { $arguments += @("--end", $End) }
    foreach ($item in $Index) { $arguments += @("--index", $item) }
    if ($ListOnly) { $arguments += "--list-only" }
    if ($Overwrite) { $arguments += "--overwrite" }
    Push-Location $projectRoot
    try { & $pythonCommand.Source @arguments; $exitCode = $LASTEXITCODE }
    finally { Pop-Location }
    exit $exitCode
}
catch { Write-Error $_; exit 1 }
finally {
    if ($changedPassword) {
        [Environment]::SetEnvironmentVariable("HICHIP_CAMERA_PASSWORD", $oldPassword, "Process")
    }
    if ($bstr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}
