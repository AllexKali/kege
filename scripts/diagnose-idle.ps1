# Runs the idle-connection diagnostic and writes a log next to it.
#
# Examples:
#   powershell -ExecutionPolicy Bypass -File .\scripts\diagnose-idle.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\diagnose-idle.ps1 -Mode h1
#   powershell -ExecutionPolicy Bypass -File .\scripts\diagnose-idle.ps1 -Mode tls-resume
#   powershell -ExecutionPolicy Bypass -File .\scripts\diagnose-idle.ps1 -Mode all
#
# Mode:
#   h2         - one HTTP/2 connection, idle 330 s (default)
#   h1         - one HTTP/1.1 connection, idle 330 s
#   heartbeat  - HTTP/2 + a request every 60 s (checks NAT/firewall mapping)
#   tls-resume - TLS session resumption after idle (the path browsers use)
#   all        - h2 + h1 + heartbeat sequentially (about 16.5 minutes)

param(
  [ValidateSet('h2', 'h1', 'heartbeat', 'tls-resume', 'all')]
  [string]$Mode = 'h2',

  [int]$Idle = 330,

  [string]$Url = 'https://platformtutor.ru/'
)

$ErrorActionPreference = 'Stop'

if (-not $Url.Contains('://')) {
  $Url = "https://$Url/"
}

try {
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {
  # Older consoles may not allow changing the encoding; the test still works.
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$nodeScript = Join-Path $PSScriptRoot 'diagnose_idle_connection.mjs'
$logDir = Join-Path $repoRoot 'diagnostics'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$logFile = Join-Path $logDir "idle-$Mode-$stamp.log"

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
  Write-Host 'Node.js not found. Install Node.js LTS and run this script again.' -ForegroundColor Red
  exit 1
}

if (-not (Test-Path $nodeScript)) {
  Write-Host "File not found: $nodeScript" -ForegroundColor Red
  exit 1
}

New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Write-Log {
  param([string]$Text)
  Write-Host $Text
  Add-Content -Path $logFile -Value $Text -Encoding utf8
}

Write-Log "=== KEGE idle connection diagnostic ==="
Write-Log "Time: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')"
Write-Log "Computer: $env:COMPUTERNAME"
Write-Log "User: $env:USERNAME"
Write-Log "Node: $(node --version)"
Write-Log "URL: $Url"
Write-Log "Mode: $Mode, idle: $Idle s"
Write-Log ""

try {
  $adapters = Get-NetAdapter | Select-Object Name, InterfaceDescription, Status, LinkSpeed, MediaType
  Write-Log '--- Network adapters ---'
  Write-Log ($adapters | Format-Table -AutoSize | Out-String).TrimEnd()
  Write-Log ''
} catch {
  Write-Log "Could not read network adapters: $($_.Exception.Message)"
}

try {
  $uri = [Uri]$Url
  $dnsHost = $uri.Host
  $dns = Resolve-DnsName $dnsHost -ErrorAction Stop |
    Where-Object { $_.Type -in @('A', 'AAAA', 'CNAME') } |
    Select-Object Name, Type, IPAddress, NameHost, TTL
  Write-Log "--- DNS: $dnsHost ---"
  Write-Log ($dns | Format-Table -AutoSize | Out-String).TrimEnd()
  Write-Log ''
} catch {
  Write-Log "Could not resolve $Url : $($_.Exception.Message)"
}

try {
  Write-Log '--- Security products ---'
  $av = Get-CimInstance -Namespace 'root/SecurityCenter2' -ClassName AntiVirusProduct -ErrorAction Stop |
    Select-Object displayName, productState
  if ($av) {
    Write-Log ($av | Format-Table -AutoSize | Out-String).TrimEnd()
  } else {
    Write-Log '(none reported)'
  }
  Write-Log ''
} catch {
  Write-Log "Could not read security products: $($_.Exception.Message)"
}

try {
  $hosts = Get-Content "$env:SystemRoot\System32\drivers\etc\hosts" -ErrorAction Stop |
    Where-Object { $_ -match '\S' -and $_ -notmatch '^\s*#' }
  Write-Log '--- Hosts file (non-comment lines) ---'
  if ($hosts) {
    Write-Log ($hosts -join [Environment]::NewLine)
  } else {
    Write-Log '(empty)'
  }
  Write-Log ''
} catch {
  Write-Log "Could not read hosts file: $($_.Exception.Message)"
}

try {
  Write-Log '--- WinHTTP proxy ---'
  Write-Log ((netsh winhttp show proxy | Out-String).TrimEnd())
  Write-Log ''
} catch {
  Write-Log "Could not read WinHTTP proxy: $($_.Exception.Message)"
}

try {
  Write-Log '--- WinINET proxy (browsers) ---'
  $proxy = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' |
    Select-Object ProxyEnable, ProxyServer, ProxyOverride, AutoConfigURL
  Write-Log ($proxy | Format-List | Out-String).TrimEnd()
  Write-Log ''
} catch {
  Write-Log "Could not read WinINET proxy: $($_.Exception.Message)"
}

try {
  Write-Log '--- Network profiles ---'
  $profiles = Get-NetConnectionProfile |
    Select-Object Name, InterfaceAlias, NetworkCategory, IPv4Connectivity, IPv6Connectivity
  Write-Log ($profiles | Format-Table -AutoSize | Out-String).TrimEnd()
  Write-Log ''
} catch {
  Write-Log "Could not read network profiles: $($_.Exception.Message)"
}

try {
  Write-Log '--- Default routes ---'
  $routes = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction Stop |
    Select-Object InterfaceAlias, NextHop, RouteMetric, ifMetric
  Write-Log ($routes | Format-Table -AutoSize | Out-String).TrimEnd()
  Write-Log ''
} catch {
  Write-Log "Could not read default routes: $($_.Exception.Message)"
}

$tests = switch ($Mode) {
  'h2' { @(@{ Protocol = 'h2'; Heartbeat = 0; Label = 'HTTP/2, no heartbeat' }) }
  'h1' { @(@{ Protocol = 'h1'; Heartbeat = 0; Label = 'HTTP/1.1, no heartbeat' }) }
  'heartbeat' { @(@{ Protocol = 'h2'; Heartbeat = 60; Label = 'HTTP/2, heartbeat every 60 s' }) }
  'tls-resume' { @(@{ Protocol = 'tls-resume'; Heartbeat = 0; Label = 'TLS session resumption' }) }
  'all' {
    @(
      @{ Protocol = 'h2'; Heartbeat = 0; Label = 'HTTP/2, no heartbeat' },
      @{ Protocol = 'h1'; Heartbeat = 0; Label = 'HTTP/1.1, no heartbeat' },
      @{ Protocol = 'h2'; Heartbeat = 60; Label = 'HTTP/2, heartbeat every 60 s' }
    )
  }
}

$failed = $false
foreach ($test in $tests) {
  Write-Log "--- $($test.Label) ---"
  $nodeArgs = @(
    $nodeScript,
    '--url', $Url,
    '--idle', "$Idle",
    '--protocol', $test.Protocol
  )
  if ($test.Heartbeat -gt 0) {
    $nodeArgs += @('--heartbeat', "$($test.Heartbeat)")
  }

  # Native stderr must not abort the script: the failing case is exactly the
  # one we need in the log. Temporarily relax ErrorActionPreference, capture
  # both streams as text, then restore it.
  $previousErrorActionPreference = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    $nodeOutput = & node @nodeArgs 2>&1 | Out-String
  } finally {
    $ErrorActionPreference = $previousErrorActionPreference
  }
  if ($nodeOutput.Trim()) {
    Write-Log $nodeOutput.TrimEnd()
  }
  if ($LASTEXITCODE -ne 0) {
    $failed = $true
    Write-Log "RESULT: FAILED (exit code $LASTEXITCODE)"
  } else {
    Write-Log 'RESULT: OK'
  }
  Write-Log ''
}

Write-Log "Log saved to: $logFile"
if ($failed) {
  Write-Log 'At least one test failed. Copy this log and send it back.'
  exit 1
}

Write-Log 'All tests passed. Run the same script on the affected wired PC and compare.'
exit 0
