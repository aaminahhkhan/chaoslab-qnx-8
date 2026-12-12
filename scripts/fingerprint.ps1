param(
    [Parameter(Mandatory)][string]$Out,
    [Parameter(Mandatory)][int]$QemuPid,
    [string]$Distro = 'Ubuntu-24.04',
    [string]$WslRepo = '/home/amina/chaoslab-qnx'
)
$ErrorActionPreference = 'Stop'
$target = New-Item -Path $Out -ItemType File -ErrorAction Stop
& {
    '[Windows]'
    [Environment]::OSVersion.VersionString
    get-ciminstance Win32_Processor | Select-Object -ExpandProperty Name
    powercfg.exe /getactivescheme
    '[WSL release]'
    wsl.exe --version | ForEach-Object { $_ -replace '\x00', '' } |
        Where-Object { $_.Trim() }
    '[Selected .wslconfig settings]'
    $config = Join-Path $env:USERPROFILE '.wslconfig'
    if (Test-Path -LiteralPath $config) {
        Get-Content -LiteralPath $config | Where-Object {
            $_ -match '^\s*\[|^\s*(processors|memory|swap|nestedVirtualization|vmIdleTimeout|kernel|networkingMode)\s*='
        }
    } else {
        '.wslconfig absent'
    }
    wsl.exe -d $Distro --cd $WslRepo -- bash scripts/fingerprint_wsl.sh $QemuPid
    if ($LASTEXITCODE -ne 0) { throw "WSL/QNX fingerprint failed with exit $LASTEXITCODE" }
} | Tee-Object -FilePath $target.FullName
