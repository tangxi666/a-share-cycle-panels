<#
  固定 github.com 的 hosts 解析（线路间歇抖动时的应急工具）

  背景：本机到 github.com 各边缘 IP 的可达性会分钟级抖动（同一 IP 时通时断），
  且 DNS 返回的 IP 在这些地址间轮换，轮到一个当前不可达的就会一直等超时。

  每次运行本脚本：
    1) 若 hosts 已固定某 IP 且该 IP 此刻仍通 -> 直接结束（不折腾）
    2) 否则逐个探测候选 IP（真实 TLS 证书校验 + HTTP 状态码，用系统自带 curl.exe）
    3) 选最快的可用 IP，改写 hosts（需管理员，会弹一次 UAC）并刷新 DNS 缓存

  候选 IP 取自 https://api.github.com/meta 的 web/git 段（官方公布）。
  GitHub 的 IP 会轮换；若某天所有候选都不通，可重新拉取 meta 更新本列表。

  用法：
    powershell -NoProfile -ExecutionPolicy Bypass -File tools\pin-github-hosts.ps1
  参数：
    -Quiet      静默（git hook 用）
    -Show       只探测不写入
    -NoElevate  不触发 UAC（测试用）
    -Apply IP   仅执行写 hosts（由提权后的子进程调用）

  git push 前会自动执行（见 .githooks/pre-push，已通过 core.hooksPath 启用）。
#>
param(
  [switch]$Quiet,
  [switch]$Show,
  [switch]$NoElevate,
  [string]$Apply = ''
)

$ErrorActionPreference = 'Stop'
$HostName   = 'github.com'
$Candidates = @(
  '20.200.245.247', '20.233.83.145', '20.27.177.113', '4.237.22.38',
  '140.82.112.3', '140.82.113.3', '140.82.114.3', '20.26.156.215',
  '20.29.134.23', '20.205.243.166'
)
$HostsPath  = Join-Path $env:SystemRoot 'System32\drivers\etc\hosts'
$BeginMark  = '# >>> cyb-monitor github pin >>>'
$EndMark    = '# <<< cyb-monitor github pin <<<'

function Say([string]$m) { if (-not $Quiet) { Write-Output $m } }

function Test-Candidate([string]$ip) {
  # HEAD 请求：只等响应头，不下载页面；局部把 stderr 当普通输出（PS5.1 下 -Stop 会把 curl 的 stderr 当致命错误）
  $prevEap = $ErrorActionPreference
  $ErrorActionPreference = 'Continue'
  try {
    $raw = & curl.exe -sS -I -m 5 -o NUL -w '%{http_code} %{time_total}' --resolve "${HostName}:443:${ip}" "https://${HostName}/" 2>$null
    $rc = $LASTEXITCODE
  } finally {
    $ErrorActionPreference = $prevEap
  }
  if ($rc -ne 0 -or -not $raw) { return $null }
  $parts = ($raw.Trim() -split '\s+')
  if ($parts.Count -lt 2) { return $null }
  # 2xx/3xx = 该 IP 确实在服务 github.com（400/403 之类是别的前端，拒绝）
  if ($parts[0] -match '^[23]\d\d$') { return [double]$parts[1] }
  return $null
}

function Get-PinIp {
  if (-not (Test-Path -LiteralPath $HostsPath)) { return $null }
  $lines = [IO.File]::ReadAllLines($HostsPath)
  $in = $false
  foreach ($l in $lines) {
    $t = $l.Trim()
    if ($t -eq $BeginMark) { $in = $true; continue }
    if ($t -eq $EndMark) { $in = $false; continue }
    if ($in -and $t -match '^(\d{1,3}(?:\.\d{1,3}){3})\s+github\.com$') { return $Matches[1] }
  }
  return $null
}

function Write-Pin([string]$ip) {
  $bytes = [IO.File]::ReadAllBytes($HostsPath)
  $useUtf8 = $true
  try {
    $text = (New-Object System.Text.UTF8Encoding($false, $true)).GetString($bytes)
  } catch {
    $useUtf8 = $false
    $text = [Text.Encoding]::Default.GetString($bytes)
  }
  $nl = "`r`n"
  if ($text -notmatch "`r`n") { $nl = "`n" }

  $kept = New-Object System.Collections.ArrayList
  $inBlock = $false
  foreach ($l in ($text -split "`r?`n")) {
    $t = $l.Trim()
    if ($t -eq $BeginMark) { $inBlock = $true; continue }
    if ($t -eq $EndMark) { $inBlock = $false; continue }
    if ($inBlock) { continue }
    [void]$kept.Add($l)
  }
  while ($kept.Count -gt 0 -and $kept[$kept.Count - 1].Trim() -eq '') { $kept.RemoveAt($kept.Count - 1) }
  [void]$kept.Add($BeginMark)
  [void]$kept.Add($ip + ' ' + $HostName)
  [void]$kept.Add($EndMark)

  $outText = ($kept -join $nl) + $nl
  if ($useUtf8) {
    [IO.File]::WriteAllText($HostsPath, $outText, (New-Object System.Text.UTF8Encoding($false)))
  } else {
    [IO.File]::WriteAllText($HostsPath, $outText, [Text.Encoding]::Default)
  }
  & ipconfig /flushdns | Out-Null
}

# ---- 提权后的写入分支 ----
if ($Apply) {
  Write-Pin $Apply
  Say ("已写入 hosts: {0} {1}" -f $Apply, $HostName)
  exit 0
}

# ---- 正常分支：探测 ----
$pin = Get-PinIp
if ($pin) {
  $t0 = Test-Candidate $pin
  if ($null -ne $t0) {
    Say ("hosts 已固定为可用 IP {0}（{1:N2}s），无需改动。" -f $pin, $t0)
    exit 0
  }
  Say ("当前固定 IP {0} 不通，重新探测…" -f $pin)
}

$list = @()
foreach ($c in $Candidates) { if ($c -ne $pin) { $list += $c } }

$best = $null
$bestT = [double]::MaxValue
foreach ($ip in $list) {
  $t = Test-Candidate $ip
  if ($null -ne $t) {
    Say ("  [{0}] 可用  {1:N2}s" -f $ip, $t)
    if ($t -lt $bestT) { $bestT = $t; $best = $ip }
  } else {
    Say ("  [{0}] 不通" -f $ip)
  }
}

if (-not $best) {
  Say "所有候选 IP 当前都不通（线路抖动中），hosts 保持不变，稍后重试即可。"
  exit 1
}
$curTxt = '未固定'
if ($pin) { $curTxt = $pin }
Say ("选中: {0}（{1:N2}s）  hosts 当前: {2}" -f $best, $bestT, $curTxt)
if ($Show) { exit 0 }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
  if ($NoElevate) { Say "（测试模式：写 hosts 需要管理员权限，此处跳过）"; exit 0 }
  $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'), '-Apply', $best)
  if ($Quiet) { $a += '-Quiet' }
  try {
    $p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList $a -PassThru -WindowStyle Hidden
    if (-not $p.WaitForExit(180000)) { Say "等待 UAC 提权超时"; exit 3 }
    exit $p.ExitCode
  } catch {
    Say "未获得管理员授权（UAC 被取消），hosts 未改。"
    exit 2
  }
}

Write-Pin $best
Say ("已写入 hosts: {0} {1}" -f $best, $HostName)
exit 0
