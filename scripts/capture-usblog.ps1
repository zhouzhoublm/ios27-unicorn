param(
  [int]$Seconds = 600,
  [int]$WaitPortSeconds = 240,
  [int]$IdleStopSeconds = 0,
  [string]$OutDir = "C:\12s-ios\logs"
)
# Capture the kernel CDC-ACM log (k60_usblog=2). Port = usbser entry in SERIALCOMM.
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
$bytes = [long]0; $start = Get-Date; $lastData = $null; $portName = $null
Write-Host "usblog capture -> $log (waiting up to $WaitPortSeconds s for a USB serial port)"
while ($true) {
  $now = Get-Date
  if (-not $sp) {
    if ((($now - $start).TotalSeconds) -gt $WaitPortSeconds -and $bytes -eq 0) { Write-Host 'no USB serial port appeared'; break }
    $portName = Resolve-UsbPort
    if ($portName) {
      try {
        $p = [System.IO.Ports.SerialPort]::new($portName, 115200, 'None', 8, 'One')
        $p.Handshake = 'None'; $p.DtrEnable = $true; $p.RtsEnable = $false; $p.ReadTimeout = 200
        $p.Open(); $sp = $p; Write-Host "opened $portName (DTR on) at $($now.ToString('HH:mm:ss'))"
      } catch { Write-Host "open $portName failed: $($_.Exception.Message)"; Start-Sleep -Milliseconds 500; continue }
    } else { Start-Sleep -Milliseconds 250; continue }
  }
  try {
    $chunk = $sp.ReadExisting()
    if ($chunk.Length -gt 0) { $bytes += $utf8.GetByteCount($chunk); $sw.Write($chunk); $sw.Flush(); $lastData = Get-Date; Write-Host -NoNewline $chunk }
  } catch { Write-Host "`nread error: $($_.Exception.Message)"; try { $sp.Close() } catch {}; $sp = $null; Start-Sleep -Milliseconds 500 }
  if ($lastData) {
    $idle = (($now - $lastData).TotalSeconds)
    if ($IdleStopSeconds -gt 0 -and $idle -ge $IdleStopSeconds) { Write-Host "`nidle stop"; break }
  }
  if ($bytes -gt 0 -and (($now - $start).TotalSeconds) -ge $Seconds) { Write-Host "`nbudget stop"; break }
  Start-Sleep -Milliseconds 40
}
if ($sp) { try { $sp.Close() } catch {} }
$sw.Close()
Write-Host ("capture done: {0} bytes -> {1}" -f $bytes, $log)
