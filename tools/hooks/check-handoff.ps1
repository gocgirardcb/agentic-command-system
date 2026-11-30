# .agents/hooks/check-handoff.ps1 - usage: [-Profile core|build|tailscale|plan-design] [-Protocol antigravity|legacy]
param(
  [string]$Profile = 'core',
  [string]$Protocol = ''
)
$ErrorActionPreference = 'Stop'
try {
  [Console]::InputEncoding = [Text.Encoding]::UTF8
  $text = [Console]::In.ReadToEnd()
  if ([string]::IsNullOrWhiteSpace($text)) { throw 'empty stdin' }

  $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
  $pyScript = Join-Path $scriptDir 'check-handoff.py'
  $pyCmd = Get-Command python -ErrorAction SilentlyContinue
  if ($null -eq $pyCmd) { $pyCmd = Get-Command python3 -ErrorAction SilentlyContinue }
  if ($null -ne $pyCmd -and (Test-Path -LiteralPath $pyScript)) {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = $utf8NoBom
    [Console]::OutputEncoding = $utf8NoBom
    $pyArgs = @($pyScript, $Profile)
    if (-not [string]::IsNullOrWhiteSpace($Protocol)) { $pyArgs += @('--protocol', $Protocol) }
    $out = $text | & $pyCmd.Source @pyArgs
    $code = $LASTEXITCODE
    if ($null -ne $out -and "$out".Length -gt 0) {
      [Console]::Out.WriteLine(($out -join "`n"))
    }
    if ($code -eq 0) { exit 0 } else { exit 2 }
  }

  $profiles = @{
    'core'        = @('Done:', 'Artifacts:', 'Evidence:', 'Deviations:', 'Decisions needed:', 'Next:')
    'build'       = @('Done:', 'Worktree branch/SHA:', 'Lane files changed:', 'Artifacts:', 'Evidence:', 'Deviations:', 'Open issues:', 'Decisions needed:', 'Next:')
    'tailscale'   = @('Done:', 'Worktree branch/SHA:', 'Lane files changed:', 'Artifacts:', 'Evidence:', 'SEC-BASE:', 'Open issues:', 'Decisions needed:')
    'plan-design' = @('Done:', 'Worktree branch/SHA:', 'Lane files changed:', 'Artifacts:', 'Evidence:', 'Deviations:', 'SEC-BASE alignment:', 'Coverage gaps:', 'Open issues:', 'Decisions needed:', 'Next:')
  }
  if (-not $profiles.ContainsKey($Profile)) { throw "unknown handoff profile: $Profile" }
  $labels = $profiles[$Profile]

  $j = $text | ConvertFrom-Json
  $isAgy = ($Protocol -eq 'antigravity') -or ($Protocol -ne 'legacy' -and ($null -ne $j.continuationActive -or $null -ne $j.terminationReason -or $null -ne $j.executionNum))

  if (($j.stop_hook_active -is [bool] -and $j.stop_hook_active) -or ($j.continuationActive -is [bool] -and $j.continuationActive)) {
    if ($isAgy) { [Console]::Out.WriteLine('{"decision":"allow"}') }
    exit 0
  }
  if ($isAgy -and $null -ne $j.terminationReason -and [string]$j.terminationReason -ne 'NO_TOOL_CALL') {
    [Console]::Out.WriteLine('{"decision":"allow"}')
    exit 0
  }

  $msg = [string]$j.lastAssistantMessage
  if ([string]::IsNullOrWhiteSpace($msg)) { $msg = [string]$j.last_assistant_message }
  $headerMatch = [regex]::Match($msg, '(?m)HANDOFF\s+from:\s*(\S.*?)(?:\s+to:\s*(\S.*))?$')
  $missing = @($labels | Where-Object { -not $msg.Contains($_) })
  if (-not $headerMatch.Success -or $missing.Count -gt 0) {
    $what = if ($missing.Count -gt 0) { $missing -join ', ' } else { 'HANDOFF from: header' }
    $errMsg = "Incomplete HANDOFF packet for profile '$Profile'. Missing: $what"
    if ($isAgy) {
      [Console]::Out.WriteLine((@{ decision = 'continue'; reason = $errMsg } | ConvertTo-Json -Compress))
      exit 0
    }
    [Console]::Error.WriteLine($errMsg)
    exit 2
  }

  $fromVal = $headerMatch.Groups[1].Value.Trim()
  if ($fromVal.StartsWith('<') -and $fromVal.EndsWith('>')) {
    if ($isAgy) {
      [Console]::Out.WriteLine('{"decision":"continue","reason":"Unfilled <agent> placeholder in HANDOFF header"}')
      exit 0
    }
    [Console]::Error.WriteLine('Unfilled <agent> placeholder in HANDOFF header')
    exit 2
  }

  $tail = $msg.Substring($headerMatch.Index)
  $unfilled = @()
  foreach ($lbl in $labels) {
    $escaped = [regex]::Escape($lbl)
    $m = [regex]::Match($tail, "(?m)^[ \t]*$escaped[ \t]*(.*)$")
    if (-not $m.Success) { $unfilled += $lbl; continue }
    $val = $m.Groups[1].Value.Trim()
    if ([string]::IsNullOrWhiteSpace($val) -or ($val.StartsWith('<') -and $val.EndsWith('>'))) { $unfilled += $lbl }
  }
  if ($unfilled.Count -gt 0) {
    $errMsg = "Unfilled or empty HANDOFF fields for profile '$Profile': " + ($unfilled -join ', ')
    if ($isAgy) {
      [Console]::Out.WriteLine((@{ decision = 'continue'; reason = $errMsg } | ConvertTo-Json -Compress))
      exit 0
    }
    [Console]::Error.WriteLine($errMsg)
    exit 2
  }

  if ($isAgy) { [Console]::Out.WriteLine('{"decision":"allow"}') }
  exit 0
} catch {
  if ($Protocol -eq 'antigravity') {
    [Console]::Out.WriteLine((@{ decision = 'continue'; reason = "Stop hook fail-closed: $_" } | ConvertTo-Json -Compress))
    exit 0
  }
  [Console]::Error.WriteLine("SubagentStop hook fail-closed: $_")
  exit 2
}
