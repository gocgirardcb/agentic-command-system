# .claude/hooks/check-handoff.ps1 - usage: [-Profile core|build|tailscale|plan-design] (Windows PowerShell 5.1+; fail-closed exit 2)
param([string]$Profile = 'core')
$ErrorActionPreference = 'Stop'
try {
  $profiles = @{
    'core'        = @('Done:', 'Artifacts:', 'Evidence:', 'Deviations:', 'Decisions needed:', 'Next:')
    'build'       = @('Done:', 'Worktree branch/SHA:', 'Lane files changed:', 'Artifacts:', 'Evidence:', 'Deviations:', 'Open issues:', 'Decisions needed:', 'Next:')
    'tailscale'   = @('Done:', 'Worktree branch/SHA:', 'Lane files changed:', 'Artifacts:', 'Evidence:', 'SEC-BASE:', 'Open issues:', 'Decisions needed:')
    'plan-design' = @('Done:', 'Worktree branch/SHA:', 'Lane files changed:', 'Artifacts:', 'Evidence:', 'Deviations:', 'SEC-BASE alignment:', 'Coverage gaps:', 'Open issues:', 'Decisions needed:', 'Next:')
  }
  if (-not $profiles.ContainsKey($Profile)) { throw "unknown handoff profile: $Profile" }
  $labels = $profiles[$Profile]

  [Console]::InputEncoding = [Text.Encoding]::UTF8
  $text = [Console]::In.ReadToEnd()
  if ([string]::IsNullOrWhiteSpace($text)) { throw 'empty stdin' }
  $j = $text | ConvertFrom-Json
  if ($j.stop_hook_active -is [bool] -and $j.stop_hook_active) { exit 0 }

  $msg = [string]$j.last_assistant_message
  $headerMatch = [regex]::Match($msg, '(?m)HANDOFF\s+from:\s*(\S.*?)(?:\s+to:\s*(\S.*))?$')
  $missing = @($labels | Where-Object { -not $msg.Contains($_) })
  if (-not $headerMatch.Success -or $missing.Count -gt 0) {
    $what = if ($missing.Count -gt 0) { $missing -join ', ' } else { 'HANDOFF from: header' }
    [Console]::Error.WriteLine("Incomplete HANDOFF packet for profile '$Profile'. Missing: $what")
    exit 2
  }

  $fromVal = $headerMatch.Groups[1].Value.Trim()
  if ($fromVal.StartsWith('<') -and $fromVal.EndsWith('>')) {
    [Console]::Error.WriteLine('Unfilled <agent> placeholder in HANDOFF header')
    exit 2
  }

  $tail = $msg.Substring($headerMatch.Index)
  $unfilled = @()
  foreach ($lbl in $labels) {
    $escaped = [regex]::Escape($lbl)
    $m = [regex]::Match($tail, "(?m)^[ \t]*$escaped[ \t]*(.*)$")
    if (-not $m.Success) {
      $unfilled += $lbl
      continue
    }
    $val = $m.Groups[1].Value.Trim()
    if ([string]::IsNullOrWhiteSpace($val) -or ($val.StartsWith('<') -and $val.EndsWith('>'))) {
      $unfilled += $lbl
    }
  }
  if ($unfilled.Count -gt 0) {
    [Console]::Error.WriteLine("Unfilled or empty HANDOFF fields for profile '$Profile': " + ($unfilled -join ', '))
    exit 2
  }

  exit 0
} catch {
  [Console]::Error.WriteLine("SubagentStop hook fail-closed: $_")
  exit 2
}
