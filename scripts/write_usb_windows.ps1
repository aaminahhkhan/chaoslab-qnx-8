# Writes the ChaosLab HP image to ONE USB stick from Windows. Run as administrator (the Windows prompt appears when started from WSL).
# Safety: it refuses unless EXACTLY ONE disk is a USB disk that is not the system/boot disk, is not Disk 0, and is 1 GB to 256 GB.
# -DryRun does every check and prints the disk it WOULD write, and writes nothing.
param([Parameter(Mandatory = $true)][string]$Image, [Parameter(Mandatory = $true)][string]$Log, [switch]$DryRun, [int]$CountdownSeconds = 20)
$ErrorActionPreference = 'Stop'
Start-Transcript -Path $Log -Force | Out-Null
try {
    if (-not (Test-Path $Image)) { throw "image not found: $Image" }
    $imageSize = (Get-Item $Image).Length
    $candidates = @(Get-Disk | Where-Object { $_.BusType -eq 'USB' -and -not $_.IsSystem -and -not $_.IsBoot -and $_.Number -ne 0 -and $_.Size -ge 1GB -and $_.Size -le 256GB })
    Get-Disk | Select-Object Number, FriendlyName, BusType, @{n = 'SizeGB'; e = { [math]::Round($_.Size / 1GB, 1) } }, PartitionStyle, IsSystem, IsBoot | Format-Table -AutoSize | Out-String -Width 200 | Write-Host
    if ($candidates.Count -ne 1) { throw "REFUSED: expected exactly one eligible USB disk, found $($candidates.Count). Nothing was written." }
    $disk = $candidates[0]
    if ($imageSize -gt $disk.Size) { throw "REFUSED: the image ($imageSize bytes) is larger than the disk ($($disk.Size) bytes)." }
    Write-Host ("TARGET: Disk {0} '{1}' {2} GB, partition style {3}" -f $disk.Number, $disk.FriendlyName, [math]::Round($disk.Size / 1GB, 1), $disk.PartitionStyle)
    if ($DryRun) { Write-Host "DRYRUN: all checks passed, nothing written."; return }
    Write-Host "ALL DATA ON THIS USB WILL BE ERASED in $CountdownSeconds seconds. Close this window now to cancel."
    Start-Sleep -Seconds $CountdownSeconds
    $n = $disk.Number
    Clear-Disk -Number $n -RemoveData -RemoveOEM -Confirm:$false
    Add-Type -TypeDefinition @"
using System; using System.Runtime.InteropServices; using Microsoft.Win32.SafeHandles;
public static class RawDisk {
  [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
  public static extern SafeFileHandle CreateFile(string name, uint access, uint share, IntPtr sec, uint disp, uint flags, IntPtr tmpl);
}
"@
    $path = "\\.\PhysicalDrive$n"
    $h = [RawDisk]::CreateFile($path, [uint32]1073741824, [uint32]3, [IntPtr]::Zero, [uint32]3, [uint32]2147483648, [IntPtr]::Zero)   # GENERIC_WRITE 0x40000000, share r/w, OPEN_EXISTING, WRITE_THROUGH 0x80000000 (written as unsigned numbers: PowerShell reads hex 0x80000000 as negative)
    if ($h.IsInvalid) { throw "cannot open $path for writing (error $([Runtime.InteropServices.Marshal]::GetLastWin32Error()))" }
    mountvol /N | Out-Null   # no automatic drive mounting while we write; switched back on in the finally block
    $out = New-Object IO.FileStream($h, [IO.FileAccess]::Write, 1048576, $false)
    $in = [IO.File]::OpenRead($Image)
    # Sector 0 (the partition table) is written LAST, so Windows sees no new partitions while the data is still arriving.
    $first = New-Object byte[] 512; [void]$in.Read($first, 0, 512)
    $out.Position = 512
    $buffer = New-Object byte[] 1048576
    $written = 512
    while (($read = $in.Read($buffer, 0, $buffer.Length)) -gt 0) {
        $count = [int]([math]::Ceiling($read / 512.0) * 512)
        if ($count -gt $read) { [Array]::Clear($buffer, $read, $count - $read) }
        $position = $out.Position
        for ($try = 1; $true; $try++) {
            try { $out.Write($buffer, 0, $count); break }
            catch { if ($try -ge 5) { throw }; Write-Host "write retry $try at $position : $($_.Exception.Message)"; Start-Sleep -Seconds 2; $out.Position = $position }
        }
        $written += $read
        if ((($written / 1048576) % 50) -lt 1) { Write-Host ("written {0} MB" -f [int]($written / 1048576)) }
    }
    $out.Position = 0; $out.Write($first, 0, 512)
    $out.Flush(); $out.Close(); $in.Close()
    Write-Host "written $written bytes; verifying by reading the disk back"
    $hr = [RawDisk]::CreateFile($path, [uint32]2147483648, [uint32]3, [IntPtr]::Zero, [uint32]3, [uint32]0, [IntPtr]::Zero)
    $rs = New-Object IO.FileStream($hr, [IO.FileAccess]::Read, 1048576, $false)
    $sha = [Security.Cryptography.SHA256]::Create(); $left = $imageSize; $rb = New-Object byte[] 1048576
    while ($left -gt 0) { $want = [int][math]::Min($left, 1048576); $got = $rs.Read($rb, 0, [int]([math]::Ceiling($want / 512.0) * 512)); if ($got -le 0) { throw "read-back ended early" }; $sha.TransformBlock($rb, 0, $want, $null, 0) | Out-Null; $left -= $want }
    $sha.TransformFinalBlock($rb, 0, 0) | Out-Null; $rs.Close()
    $back = ([BitConverter]::ToString($sha.Hash) -replace '-', '').ToLower()
    $orig = (Get-FileHash -Algorithm SHA256 $Image).Hash.ToLower()
    Write-Host "image sha256    $orig"; Write-Host "read-back sha256 $back"
    if ($back -ne $orig) { throw "VERIFY FAILED: the USB does not match the image" }
    Write-Host "WRITE_OK_VERIFIED"
}
catch { Write-Host "ERROR: $($_.Exception.Message)"; exit 1 }
finally { mountvol /E | Out-Null; Stop-Transcript | Out-Null }
