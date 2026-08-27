[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Uid,
    [Parameter(Mandatory=$true)][string]$CameraIp,
    [string]$Username = "admin",
    [string]$Python = "python",
    [double]$ConnectTimeout = 8.0,
    [double]$ResponseTimeout = 8.0
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$previousPassword = [Environment]::GetEnvironmentVariable(
    "HICHIP_CAMERA_PASSWORD",
    "Process"
)
$passwordWasChanged = $false
$bstr = [IntPtr]::Zero

try {
    $pythonCommand = Get-Command $Python -ErrorAction Stop
    Write-Host "HiChip pure Python login probe"
    Write-Host "  UID:       $Uid"
    Write-Host "  Camera IP: $CameraIp"

    Write-Host "  Mode:      Fully independent Python login"
    if ([string]::IsNullOrEmpty($previousPassword)) {
        $securePassword = Read-Host "Camera password" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR(
            $securePassword
        )
        $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
            $bstr
        )
        [Environment]::SetEnvironmentVariable(
            "HICHIP_CAMERA_PASSWORD",
            $plainPassword,
            "Process"
        )
        $plainPassword = $null
        $passwordWasChanged = $true
    }

    $arguments = @(
        (Join-Path $projectRoot "probe_login.py"),
        "--uid", $Uid,
        "--camera-ip", $CameraIp,
        "--username", $Username,
        "--connect-timeout", $ConnectTimeout.ToString(
            [Globalization.CultureInfo]::InvariantCulture
        ),
        "--response-timeout", $ResponseTimeout.ToString(
            [Globalization.CultureInfo]::InvariantCulture
        )
    )

    Push-Location $projectRoot
    try {
        & $pythonCommand.Source @arguments
        $probeExitCode = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }

    switch ($probeExitCode) {
        0 { Write-Host "Login accepted by camera." -ForegroundColor Green }
        1 { Write-Host "Login probe failed; see LOGIN_ERROR above." -ForegroundColor Red }
        2 { Write-Host "Camera password was not supplied." -ForegroundColor Red }
        3 { Write-Host "Camera responded but rejected the login." -ForegroundColor Yellow }
        default { Write-Host "Probe exited with code $probeExitCode." -ForegroundColor Red }
    }
    exit $probeExitCode
}
catch {
    Write-Error $_
    exit 1
}
finally {
    if ($passwordWasChanged) {
        [Environment]::SetEnvironmentVariable(
            "HICHIP_CAMERA_PASSWORD",
            $previousPassword,
            "Process"
        )
    }
    if ($bstr -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}
