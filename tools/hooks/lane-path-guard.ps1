# .claude/hooks/lane-path-guard.ps1 - usage: -Lane qa|release|plan-design (Windows PowerShell 5.1+; fail-closed exit 2)
param([string]$Lane)
$ErrorActionPreference = 'Stop'
try {
  $allow = @{
    'qa'          = '^(tests/.+|docs/TEST-[^/]+\.md)\z'
    'release'     = '^(\.github/.+|docs/RELEASE\.md)\z'
    'plan-design' = '^docs/(APP-BRIEF|UX-FLOWS|DESIGN-BLUEPRINT|BUILD-HANDOFF)\.md\z'
  }
  $deny = '((^|/)(CLAUDE(\.local)?\.md|\.claude)(/|\z)|^docs/uccs(/|\z))'
  $absolute = '^([A-Za-z]:[\\/]|[\\/]{2}[^\\/])'

  if (-not $Lane -or -not $allow.ContainsKey($Lane)) { throw "unknown lane: $Lane" }
  [Console]::InputEncoding = [Text.Encoding]::UTF8
  $text = [Console]::In.ReadToEnd()
  if ([string]::IsNullOrWhiteSpace($text)) { throw 'empty stdin' }
  $j = $text | ConvertFrom-Json
  $tool = [string]$j.tool_name
  if ($tool -cne 'Write' -and $tool -cne 'Edit') { throw 'tool_name is not Write or Edit' }
  $raw = [string]$j.tool_input.file_path
  if ([string]::IsNullOrWhiteSpace($raw)) { throw 'empty file_path' }
  if ($raw -notmatch $absolute) { throw 'file_path is not an absolute path' }
  if (($raw -replace '\\', '/') -split '/' -contains '..') { throw 'path traversal .. is not allowed' }
  if ([string]::IsNullOrWhiteSpace($env:CLAUDE_PROJECT_DIR)) { throw 'CLAUDE_PROJECT_DIR is not set' }
  if ($env:CLAUDE_PROJECT_DIR -notmatch $absolute) { throw 'CLAUDE_PROJECT_DIR is not an absolute path' }

  $root = [IO.Path]::GetFullPath($env:CLAUDE_PROJECT_DIR).TrimEnd('\', '/')
  $full = [IO.Path]::GetFullPath($raw)
  $prefix = $root + [IO.Path]::DirectorySeparatorChar
  if (-not $full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { throw 'outside repo root' }
  $rel = $full.Substring($prefix.Length).Replace('\', '/')

  if ($rel -match '[:*?"<>|]') { throw 'invalid path characters' }
  if ($rel -match '[. ](/|\z)') { throw 'path segment ends with a dot or space' }
  if ($rel -match '~\d') { throw 'path segment looks like an 8.3 short name' }
  if ($rel -match $deny) { throw 'protected path (CLAUDE.md, CLAUDE.local.md, .claude/, docs/uccs/) is never writable by a lane' }

  $p = $full
  while ($p.Length -gt $root.Length) {
    if (Test-Path -LiteralPath $p) {
      $item = Get-Item -LiteralPath $p -Force -ErrorAction Stop
      if ($null -eq $item) { throw "cannot inspect path component: $p" }
      if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "reparse point in path: $p" }
    }
    $p = [IO.Path]::GetDirectoryName($p)
  }

  $packagingFiles = @()
  if ($Lane -eq 'release') {
    $cfgPath = Join-Path $root '.claude\hooks\lane-paths.json'
    if (Test-Path -LiteralPath $cfgPath) {
      $cfgItem = Get-Item -LiteralPath $cfgPath -Force -ErrorAction Stop
      if ($cfgItem.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'lane-paths.json cannot be a reparse point' }
      $cfg = (Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8) | ConvertFrom-Json
      if ($null -ne $cfg.release_packaging_files) {
        foreach ($entry in $cfg.release_packaging_files) {
          $s = [string]$entry
          if ($s.Contains('\') -or $s.StartsWith('/') -or ($s -split '/' -contains '..') -or ($s -match $deny)) {
            throw "invalid packaging file entry: $s"
          }
          $packagingFiles += $s
        }
      }
    }
  }

  if ($rel -cmatch $allow[$Lane] -or ($Lane -eq 'release' -and $packagingFiles -ccontains $rel)) { exit 0 }
  [Console]::Error.WriteLine("$Lane path guard blocked: $rel")
  exit 2
} catch {
  [Console]::Error.WriteLine("path guard fail-closed: $_")
  exit 2
}
