# Runs the idle-connection diagnostic and writes a log next to it.
#
# Examples:
#   powershell -ExecutionPolicy Bypass -File .\scripts\diagnose-idle.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\diagnose-idle.ps1 -Mode h1
#   powershell -ExecutionPolicy Bypass -File .\scripts\diagnose-idle.ps1 -Mode all
#
# Mode:
#   h2          - one HTTP/2 connection, idle 330 s (default)
#   h1          - one HTTP/1.1 connection, idle 330 s
#   heartbeat   - HTTP/2 + a request every 60 s (checks NAT/firewall mapping)
#   tls-resume  - new TCP connection with the old TLS session ticket
#   proxy       - HTTP CONNECT through the system proxy (browser path)
#   all         - h2 + h1 + heartbeat sequentially (about 16.5 minutes)

param(
  [ValidateSet('h2', 'h1', 'heartbeat', 'tls-resume', 'proxy', 'all')]
  [string]$Mode = 'h2',

  [int]$Idle = 330,

  [string]$Url = 'https://platformtutor.ru/',

  [string]$Proxy = 'http://127.0.0.1:10809'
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

$nodeAvailable = $true
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
  $nodeAvailable = $false
}
if (-not (Test-Path $nodeScript)) {
  $nodeAvailable = $false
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
if ($nodeAvailable) {
  Write-Log "Node: $(node --version)"
} else {
  Write-Log 'Node: not found (environment data only, network tests skipped)'
}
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
  Write-Log '--- IP addresses / DNS servers ---'
  $ips = Get-NetIPAddress -AddressFamily IPv4,IPv6 -ErrorAction Stop |
    Where-Object { $_.IPAddress -notmatch '^(127\.|::1$|fe80:)' } |
    Select-Object InterfaceAlias, AddressFamily, IPAddress, PrefixLength
  Write-Log ($ips | Format-Table -AutoSize | Out-String).TrimEnd()
  $dns = Get-DnsClientServerAddress -AddressFamily IPv4,IPv6 -ErrorAction Stop |
    Select-Object InterfaceAlias, AddressFamily, ServerAddresses
  Write-Log ($dns | Format-Table -AutoSize | Out-String).TrimEnd()
  Write-Log ''
} catch {
  Write-Log "Could not read IP/DNS settings: $($_.Exception.Message)"
}

try {
  Write-Log '--- NIC power management ---'
  $nicPower = Get-NetAdapterPowerManagement -ErrorAction Stop |
    Select-Object Name, AllowComputerToTurnOffDevice, WakeOnMagicPacket, WakeOnPattern
  Write-Log ($nicPower | Format-Table -AutoSize | Out-String).TrimEnd()
  Write-Log ''
} catch {
  Write-Log "Could not read NIC power management: $($_.Exception.Message)"
}

try {
  Write-Log '--- NIC advanced power settings ---'
  $advanced = Get-NetAdapterAdvancedProperty -ErrorAction Stop |
    Where-Object { $_.DisplayName -match 'Energy|Green|Ultra|Power|Wake' } |
    Select-Object Name, DisplayName, DisplayValue
  Write-Log ($advanced | Format-Table -AutoSize | Out-String).TrimEnd()
  Write-Log ''
} catch {
  Write-Log "Could not read NIC advanced settings: $($_.Exception.Message)"
}

try {
  Write-Log '--- Browser policies (Chrome/Edge) ---'
  foreach ($policyPath in @(
    'HKLM:\SOFTWARE\Policies\Google\Chrome',
    'HKLM:\SOFTWARE\Policies\Microsoft\Edge'
  )) {
    if (Test-Path $policyPath) {
      Write-Log $policyPath
      $policy = Get-ItemProperty $policyPath |
        Select-Object DnsOverHttpsMode, ProxyMode, ProxyServer, ProxyPacUrl, QuicAllowed
      Write-Log ($policy | Format-List | Out-String).TrimEnd()
    }
  }
  Write-Log ''
} catch {
  Write-Log "Could not read browser policies: $($_.Exception.Message)"
}

try {
  Write-Log '--- Proxy/VPN processes ---'
  $vpn = Get-Process -ErrorAction SilentlyContinue |
    Where-Object { $_.ProcessName -match 'happ|xray|v2ray|sing-box|clash|wireguard|openvpn|warp|tun2' } |
    Select-Object ProcessName, Id, Path
  if ($vpn) {
    Write-Log ($vpn | Format-Table -AutoSize | Out-String).TrimEnd()
  } else {
    Write-Log '(none)'
  }
  Write-Log ''
} catch {
  Write-Log "Could not read proxy/VPN processes: $($_.Exception.Message)"
}

try {
  Write-Log '--- Power / sleep ---'
  Write-Log 'Last wake:'
  Write-Log ((powercfg /lastwake | Out-String).TrimEnd())
  Write-Log 'Standby timeout (AC):'
  Write-Log ((powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE | Out-String).TrimEnd())
  Write-Log ''
} catch {
  Write-Log "Could not read power settings: $($_.Exception.Message)"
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
  Write-Log '--- Security/filter processes ---'
  $sec = Get-Process -ErrorAction SilentlyContinue |
    Where-Object { $_.ProcessName -match 'kaspersky|avp|eset|drweb|sophos|forti|ideco|skydns|usergate|content|filter' } |
    Select-Object ProcessName, Id, Path
  if ($sec) {
    Write-Log ($sec | Format-Table -AutoSize | Out-String).TrimEnd()
  } else {
    Write-Log '(none)'
  }
  Write-Log ''
} catch {
  Write-Log "Could not read security/filter processes: $($_.Exception.Message)"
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
  $proxySettings = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings' |
    Select-Object ProxyEnable, ProxyServer, ProxyOverride, AutoConfigURL, AutoDetect
  Write-Log ($proxySettings | Format-List | Out-String).TrimEnd()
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

if (-not $nodeAvailable) {
  Write-Log 'Node.js or diagnose_idle_connection.mjs not found. Environment data collected, network tests skipped.'
  Write-Log "Log saved to: $logFile"
  exit 2
}

$tests = switch ($Mode) {
  'h2' { @(@{ Protocol = 'h2'; Heartbeat = 0; Label = 'HTTP/2, no heartbeat' }) }
  'h1' { @(@{ Protocol = 'h1'; Heartbeat = 0; Label = 'HTTP/1.1, no heartbeat' }) }
  'heartbeat' { @(@{ Protocol = 'h2'; Heartbeat = 60; Label = 'HTTP/2, heartbeat every 60 s' }) }
  'tls-resume' { @(@{ Protocol = 'tls-resume'; Heartbeat = 0; Label = 'TLS session resumption' }) }
  'proxy' { @(@{ Protocol = 'h1'; Heartbeat = 0; Label = "HTTP/1.1 through proxy $Proxy"; Proxy = $Proxy }) }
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
  $args = @(
    $nodeScript,
    '--url', $Url,
    '--idle', "$Idle",
    '--protocol', $test.Protocol
  )
  if ($test.Heartbeat -gt 0) {
    $args += @('--heartbeat', "$($test.Heartbeat)")
  }
  if ($test.Proxy) {
    $args += @('--proxy', $test.Proxy)
  }

  & node @args 2>&1 | ForEach-Object { Write-Log $_ }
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
