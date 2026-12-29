param(
  [int]$Seconds = 3600,
  [int]$WaitPortSeconds = 300,
  [string]$OutDir = "C:\12s-ios\logs",
  [string]$CmdFile = "C:\12s-ios\logs\usblog-cmd.txt"
)
# Long-lived CDC-ACM session: streams the kernel log to a file and, when $CmdFile appears,
# writes its contents to the phone (e.g. "reboot fastboot") and deletes the file.
# Keep one open session per boot: the device-side ep0 state machine does not survive host close/reopen.
$ErrorActionPreference = 'Continue'
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$log = Join-Path $OutDir "usblog-$stamp.log"
$utf8 = [System.Text.UTF8Encoding]::new($false)
function Resolve-UsbPort {
  $map = Get-ItemProperty 'HKLM:\HARDWARE\DEVICEMAP\SERIALCOMM' -ErrorAction SilentlyContinue
  if ($map) { foreach ($n in $map.PSObject.Properties.Name) { if ($n -like '*USBSER*') { return $map.$n } } }
  return $null
}
$sp = $null; $sw = [System.IO.StreamWriter]::new($log, $false, $utf8)
$bytes = [long]0; $start = Get-Date; $lastData = $null; $captureStart = $null; $portName = $null; $rebootSent = $null
Write-Host "usblog session -> $log"
while ($true) {
  $now = Get-Date
  if (-not $sp) {
    if ($bytes -eq 0 -and (($now - $start).TotalSeconds) -gt $WaitPortSeconds) { Write-Host 'no USB serial port appeared'; break }
    $portName = Resolve-UsbPort
    if ($portName) {
      try {
        $p = [System.IO.Ports.SerialPort]::new($portName, 115200, 'None', 8, 'One')
        $p.Handshake = 'None'; $p.DtrEnable = $true; $p.RtsEnable = $false; $p.ReadTimeout = 200
        $p.Open(); $sp = $p; $captureStart = Get-Date
        Write-Host "opened $portName at $($now.ToString('HH:mm:ss'))"
      } catch { Write-Host "open $portName failed: $($_.Exception.Message)"; Start-Sleep -Seconds 2; continue }
    } else {
      if ($rebootSent -and (($now - $rebootSent).TotalSeconds) -gt 5) { Write-Host 'port gone after reboot command'; break }
      Start-Sleep -Milliseconds 250; continue
    }
  }
  try {
    $chunk = $sp.ReadExisting()
    if ($chunk.Length -gt 0) { $bytes += $utf8.GetByteCount($chunk); $sw.Write($chunk); $sw.Flush(); $lastData = Get-Date }
  } catch { Write-Host "`nread error: $($_.Exception.Message)"; try { $sp.Close() } catch {}; $sp = $null; Start-Sleep -Seconds 1 }
  if (Test-Path -LiteralPath $CmdFile) {
    $cmd = (Get-Content -LiteralPath $CmdFile -Raw).Trim("`r","`n")
    Remove-Item -LiteralPath $CmdFile -Force -ErrorAction SilentlyContinue
    if ($sp -and $cmd) { try { $sp.Write("$cmd`n"); $rebootSent = Get-Date; Write-Host "`n>> sent '$cmd' to phone at $($rebootSent.ToString('HH:mm:ss'))" } catch { Write-Host "write failed: $($_.Exception.Message)" } }
  }
  if ($captureStart -and $bytes -gt 0 -and (($now - $captureStart).TotalSeconds) -ge $Seconds) { Write-Host "`nbudget stop"; break }
  Start-Sleep -Milliseconds 40
}
if ($sp) { try { $sp.Close() } catch {} }
$sw.Close()
Write-Host ("capture done: {0} bytes -> {1}" -f $bytes, $log)
