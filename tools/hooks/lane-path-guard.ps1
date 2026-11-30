# .agents/hooks/lane-path-guard.ps1 - usage: -Lane qa|release|plan-design [-Protocol antigravity|legacy]
param(
  [string]$Lane = '',
  [string]$Protocol = ''
)
$ErrorActionPreference = 'Stop'
try {
  [Console]::InputEncoding = [Text.Encoding]::UTF8
  $text = [Console]::In.ReadToEnd()
  if ([string]::IsNullOrWhiteSpace($text)) { throw 'empty stdin' }

  $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
  $pyScript = Join-Path $scriptDir 'lane-path-guard.py'
  $pyCmd = Get-Command python -ErrorAction SilentlyContinue
  if ($null -eq $pyCmd) { $pyCmd = Get-Command python3 -ErrorAction SilentlyContinue }
  if ($null -ne $pyCmd -and (Test-Path -LiteralPath $pyScript)) {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = $utf8NoBom
    [Console]::OutputEncoding = $utf8NoBom
    $pyArgs = @($pyScript)
    if (-not [string]::IsNullOrWhiteSpace($Protocol)) { $pyArgs += @('--protocol', $Protocol) }
    if (-not [string]::IsNullOrWhiteSpace($Lane)) { $pyArgs += $Lane }
    $out = $text | & $pyCmd.Source @pyArgs
    $code = $LASTEXITCODE
    if ($null -ne $out -and "$out".Length -gt 0) {
      [Console]::Out.WriteLine(($out -join "`n"))
    }
    if ($code -eq 0) { exit 0 } else { exit 2 }
  }

  $allow = @{
    'qa'          = '^(tests/.+|docs/TEST-[^/]+\.md)\z'
    'release'     = '^(\.github/.+|docs/RELEASE\.md)\z'
    'plan-design' = '^docs/(APP-BRIEF|UX-FLOWS|DESIGN-BLUEPRINT|BUILD-HANDOFF)\.md\z'
  }
  $deny = '((^|/)((GEMINI|CLAUDE)(\.local)?\.md|AGENTS\.md|\.(agents?|gemini|claude)|_agents?)(/|\z)|^docs/uccs(/|\z))'
  $absolute = '^([A-Za-z]:[\\/]|[\\/]{2}[^\\/])'

  if (-not $Lane) { $Lane = [string]$env:UCCS_LANE }
  if (-not $Lane -or -not $allow.ContainsKey($Lane)) { throw "unknown lane: $Lane" }
  $j = $text | ConvertFrom-Json
  $isAgy = ($Protocol -eq 'antigravity') -or ($Protocol -ne 'legacy' -and ($null -ne $j.toolCall -or $null -ne $j.workspacePaths))

  if ($null -ne $j.toolCall) {
    $tool = [string]$j.toolCall.name
    $raw = [string]$j.toolCall.args.Path
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$j.toolCall.args.TargetFile }
  } else {
    $tool = [string]$j.tool_name
    $raw = [string]$j.tool_input.file_path
  }
  if ($tool -notin @('write_file', 'edit_file', 'replace_file_content', 'multi_replace_file_content', 'Write', 'Edit')) {
    throw "tool $tool is not a write/edit tool"
  }
  if ([string]::IsNullOrWhiteSpace($raw) -or ($raw -notmatch $absolute)) { throw 'file_path is not an absolute path' }
  if (($raw -replace '\\', '/') -split '/' -contains '..') { throw 'path traversal .. is not allowed' }

  $projRaw = ''
  if ($null -ne $j.workspacePaths -and $j.workspacePaths.Count -gt 0) { $projRaw = [string]$j.workspacePaths[0] }
  if ([string]::IsNullOrWhiteSpace($projRaw)) { $projRaw = [string]$j.cwd }
  if ([string]::IsNullOrWhiteSpace($projRaw)) { $projRaw = [string]$env:UCCS_PROJECT_DIR }
  if ([string]::IsNullOrWhiteSpace($projRaw)) { $projRaw = [string]$env:CLAUDE_PROJECT_DIR }
  if ($projRaw.StartsWith('file:///')) { $projRaw = $projRaw.Substring(8) }
  if ([string]::IsNullOrWhiteSpace($projRaw) -or ($projRaw -notmatch $absolute)) { throw 'workspace root is not an absolute path' }

  $root = [IO.Path]::GetFullPath($projRaw).TrimEnd('\', '/')
  $full = [IO.Path]::GetFullPath($raw)
  $prefix = $root + [IO.Path]::DirectorySeparatorChar
  if (-not $full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { throw 'outside repo root' }
  $rel = $full.Substring($prefix.Length).Replace('\', '/')

  if ($rel -match '[:*?"<>|]' -or $rel -match '[. ](/|\z)' -or $rel -match '~\d' -or $rel -match $deny) {
    throw "invalid or protected path: $rel"
  }

  $p = $full
  while ($p.Length -gt $root.Length) {
    if (Test-Path -LiteralPath $p) {
      $item = Get-Item -LiteralPath $p -Force -ErrorAction Stop
      if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "reparse point in path: $p" }
    }
    $p = [IO.Path]::GetDirectoryName($p)
  }

  $packagingFiles = @()
  if ($Lane -eq 'release') {
    foreach ($sub in @('.agents\hooks\lane-paths.json', '.agents\plugins\uccs\hooks\lane-paths.json', '.claude\hooks\lane-paths.json')) {
      $cfgPath = Join-Path $root $sub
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
        break
      }
    }
  }

  if ($rel -cmatch $allow[$Lane] -or ($Lane -eq 'release' -and $packagingFiles -ccontains $rel)) {
    if ($isAgy) { [Console]::Out.WriteLine('{"decision":"allow"}') }
    exit 0
  }
  if ($isAgy) {
    [Console]::Out.WriteLine((@{ decision = 'deny'; reason = "$Lane path guard blocked: $rel" } | ConvertTo-Json -Compress))
    exit 0
  }
  [Console]::Error.WriteLine("$Lane path guard blocked: $rel")
  exit 2
} catch {
  if ($Protocol -eq 'antigravity') {
    [Console]::Out.WriteLine((@{ decision = 'deny'; reason = "path guard fail-closed: $_" } | ConvertTo-Json -Compress))
    exit 0
  }
  [Console]::Error.WriteLine("path guard fail-closed: $_")
  exit 2
}
