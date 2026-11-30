# .claude/hooks/pc-guard.ps1 - usage: [-Strict] (Windows PowerShell 5.1+; fail-closed exit 2)
param([switch]$Strict)
$ErrorActionPreference = 'Stop'
try {
  [Console]::InputEncoding = [Text.Encoding]::UTF8
  $stdinText = [Console]::In.ReadToEnd()
  if ([string]::IsNullOrWhiteSpace($stdinText)) { throw 'empty stdin' }

  $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
  $pyScript = Join-Path $scriptDir 'pc-guard.py'

  # Prefer delegating to pc-guard.py when Python 3 is available on Windows for 100% parity
  $pyCmd = Get-Command python -ErrorAction SilentlyContinue
  if ($null -eq $pyCmd) { $pyCmd = Get-Command python3 -ErrorAction SilentlyContinue }
  if ($null -ne $pyCmd -and (Test-Path -LiteralPath $pyScript)) {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = $utf8NoBom
    [Console]::OutputEncoding = $utf8NoBom
    $pyArgs = @($pyScript)
    if ($Strict) { $pyArgs += '--strict' }
    $out = $stdinText | & $pyCmd.Source @pyArgs
    $code = $LASTEXITCODE
    if ($null -ne $out -and "$out".Length -gt 0) {
      [Console]::Out.WriteLine(($out -join "`n"))
    }
    if ($code -eq 0) { exit 0 } else { exit 2 }
  }

  # Hardened native PowerShell 5.1+ fallback when Python is not installed
  if ([string]::IsNullOrWhiteSpace($env:CLAUDE_PROJECT_DIR)) { throw 'CLAUDE_PROJECT_DIR is not set' }
  $projRoot = [IO.Path]::GetFullPath($env:CLAUDE_PROJECT_DIR).TrimEnd('\', '/')
  $homeRoot = [Environment]::GetFolderPath('UserProfile').TrimEnd('\', '/')

  function Emit-Ask([string]$Reason) {
    if ($Strict) {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED ($Reason)")
      exit 2
    }
    $resp = @{
      hookSpecificOutput = @{
        hookEventName = 'PreToolUse'
        permissionDecision = 'ask'
        permissionDecisionReason = "UCCS PC Guard: $Reason"
      }
    } | ConvertTo-Json -Compress -Depth 5
    [Console]::Out.WriteLine($resp)
    exit 0
  }

  $j = $stdinText | ConvertFrom-Json
  $tool = [string]$j.tool_name
  if ([string]::IsNullOrWhiteSpace($tool) -or $null -eq $j.tool_input) { throw 'missing tool_name or tool_input' }
  $agentType = [string]$j.agent_type
  if ([string]::IsNullOrWhiteSpace($agentType)) { $agentType = [string]$env:UCCS_AGENT_TYPE }

  $redVaultRe = '(^|[\s"' + "'" + '=/~\\;|&<>(){}\[\],:])(\.ssh|\.gnupg|\.aws|\.azure|\.config[\\/]gcloud|\.kube|\.docker[\\/]config\.json|\.npmrc|\.pypirc|\.netrc|\.git-credentials|\.cargo[\\/]credentials|\.config[\\/]gh|Microsoft[\\/](Credentials|Vault|Protect)|Google[-\\/]Chrome|Brave-Browser|Microsoft[- \\/]Edge|Mozilla[\\/]Firefox|Library[\\/](Safari|Keychains)|/etc/(shadow|gshadow|master\.passwd|sudoers)|System32[\\/]config[\\/](SAM|SYSTEM|SECURITY))([/\\\s"' + "'" + ';|&<>(){}\[\],:*?]|$)'
  $safeEnv = @('.env.example', '.env.sample', '.env.template', '.env.dist', '.env.schema')
  $readOnlyAgents = @('uccs-researcher', 'uccs-security', 'uccs-debugger', 'uccs-done-check', 'uccs-planner', 'uccs-mapper', 'uccs-reviewer', 'researcher', 'architect', 'threat-modeler', 'tailnet-architect', 'desktop-architect', 'ws-protocol-designer', 'security-auditor', 'uccs-review-analyst')
  $safePassthrough = @('WebSearch', 'WebFetch', 'Agent', 'Task', 'TaskOutput', 'TaskStop', 'TodoRead', 'TodoWrite', 'AskUserQuestion', 'Skill', 'SlashCommand', 'EnterPlanMode', 'ExitPlanMode', 'ToolSearch', 'ListMcpResourcesTool', 'ReadMcpResourceTool')

  if ($tool -in @('Read', 'NotebookRead', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Glob', 'Grep')) {
    $isWrite = $tool -in @('Write', 'Edit', 'MultiEdit', 'NotebookEdit')
    if ($isWrite -and ($readOnlyAgents -contains $agentType)) {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: read-only subagent '$agentType' cannot call $tool")
      exit 2
    }

    if ($tool -in @('Glob', 'Grep')) {
      foreach ($expr in @([string]$j.tool_input.pattern, [string]$j.tool_input.glob)) {
        if (-not [string]::IsNullOrWhiteSpace($expr)) {
          $normExpr = $expr.Replace('\', '/')
          if (($normExpr -split '/') -contains '..' -or $expr -match $redVaultRe -or $normExpr -match '~\d') {
            [Console]::Error.WriteLine("UCCS pc-guard BLOCKED (Red Zone): unsafe search pattern/glob ($expr)")
            exit 2
          }
          $baseExpr = [IO.Path]::GetFileName($normExpr.TrimEnd('/')).ToLowerInvariant()
          if (($baseExpr -eq '.env' -or $baseExpr.StartsWith('.env')) -and ($safeEnv -notcontains $baseExpr)) {
            [Console]::Error.WriteLine("UCCS pc-guard BLOCKED (Red Zone): search targets secret $baseExpr")
            exit 2
          }
        }
      }
    }

    $raw = [string]$j.tool_input.file_path
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$j.tool_input.notebook_path }
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$j.tool_input.path }
    if ([string]::IsNullOrWhiteSpace($raw)) {
      if ($tool -in @('Glob', 'Grep')) { $raw = $projRoot } else { throw "empty path in $tool" }
    }
    if ($raw -eq '~') { $raw = $homeRoot }
    elseif ($raw.StartsWith('~/') -or $raw.StartsWith('~\')) { $raw = Join-Path $homeRoot $raw.Substring(2) }
    $raw = $raw -replace '%USERPROFILE%', $homeRoot
    if (-not [IO.Path]::IsPathRooted($raw)) { $raw = Join-Path $projRoot $raw }
    if ($raw.Substring(2) -match ':' -or $raw -match '~\d') {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: ADS or 8.3 alias in path ($raw)")
      exit 2
    }

    $full = [IO.Path]::GetFullPath($raw)
    $leaf = [IO.Path]::GetFileName($full.TrimEnd('\', '/')).ToLowerInvariant()
    if (($leaf -eq '.env' -or $leaf.StartsWith('.env.')) -and ($safeEnv -notcontains $leaf)) {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED (Red Zone): secret environment file ($leaf)")
      exit 2
    }
    if ($full -match $redVaultRe) {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED (Red Zone): credential/browser vault ($full)")
      exit 2
    }
    if ($isWrite -and ($full -match '(\.claude[\\/](hooks|settings)|\.git[\\/](hooks|config)|CLAUDE\.local\.md)')) {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED (Red Zone): protected UCCS/Git control path ($full)")
      exit 2
    }
    if ($isWrite -and $agentType -eq 'uccs-skill-builder') {
      $relSkill = $full.Substring($projRoot.Length).TrimStart('\', '/').Replace('\', '/')
      if (-not ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase)) -or ($relSkill -notmatch '^\.claude/skills/[a-z0-9][a-z0-9-]*/.+')) {
        [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: uccs-skill-builder write outside .claude/skills/<slug>/")
        exit 2
      }
    }
    if ($isWrite -and $agentType -eq 'uccs-tester') {
      if (($raw.Replace('\', '/') -split '/') -contains '..') {
        [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: uccs-tester path traversal '..' is blocked")
        exit 2
      }
      if (-not ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase))) {
        [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: uccs-tester write outside workspace")
        exit 2
      }
      $relTest = $full.Substring($projRoot.Length).TrimStart('\', '/').Replace('\', '/')
      $curSeg = $projRoot
      foreach ($seg in ($relTest -split '/')) {
        $curSeg = Join-Path $curSeg $seg
        $it = Get-Item -LiteralPath $curSeg -Force -ErrorAction SilentlyContinue
        if ($null -ne $it -and (($it.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)) {
          [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: symlink or junction inside test path ($relTest)")
          exit 2
        }
      }
      if (($relTest -match '((^|/)(CLAUDE(\.local)?\.md|\.claude|\.git)(/|$)|^docs/uccs(/|$))') -or
          ($relTest -notmatch '^((.+/)?(tests?|__tests__)/.+|(.+/)?(conftest\.py|test_[^/]+\.py|[^/]+_test\.(py|go|rs|rb)|[^/]+\.(test|spec)\.[a-z0-9]+))$')) {
        [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: uccs-tester write outside test paths ($relTest)")
        exit 2
      }
    }
    if ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or $full.Equals($projRoot, [StringComparison]::OrdinalIgnoreCase)) {
      exit 0
    }
    if (-not $isWrite) {
      Emit-Ask "Amber Zone read outside workspace ($full)"
    }
    [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: write outside workspace ($full)")
    exit 2
  }

  if ($tool -in @('Bash', 'PowerShell')) {
    if ($agentType -eq 'uccs-skill-builder') {
      [Console]::Error.WriteLine('UCCS pc-guard BLOCKED: uccs-skill-builder cannot run shell commands')
      exit 2
    }
    $cmd = [string]$j.tool_input.command
    if ([string]::IsNullOrWhiteSpace($cmd)) { $cmd = [string]$j.tool_input.script }
    if ([string]::IsNullOrWhiteSpace($cmd)) { throw 'empty shell command' }

    if ($cmd -match $redVaultRe -or
        $cmd -match '\b(curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^|\n]*\|\s*(sudo\s+|gsudo\s+)?(sh|bash|pwsh|powershell|cmd|iex|Invoke-Expression|python3?|node)\b' -or
        $cmd -match '\b(iex|Invoke-Expression)\b\s*\([^)\n]*\b(iwr|irm|Invoke-WebRequest|Invoke-RestMethod|DownloadString|WebClient|curl|wget)\b' -or
        $cmd -match '\b(powershell|pwsh)(\.exe)?\b[^\n]*\s-(e|ec|enc|encodedcommand)\b' -or
        $cmd -match '(\.claude[\\/](hooks|settings)|\.git[\\/](hooks|config)|\bpc-policy\s+(allow-read|allow-write|revoke|set|reset)\b)' -or
        $cmd -match '((^|[;&|]\s*)(env|printenv|set)(\s*([;&|)>]|$))|\b(Get-ChildItem|gci|dir|ls)\s+env:(?![/\\][a-zA-Z0-9_]+)|\[Environment\]::GetEnvironmentVariables|/proc/(self|\d+)/environ)' -or
        $cmd -match '\b(mkfs|fdisk|parted|wipefs|diskpart|Format-Volume|Clear-Disk|cipher\s+/w:)\b') {
      [Console]::Error.WriteLine('UCCS pc-guard BLOCKED (Red Zone): dangerous command, env dump, or credential vault reference')
      exit 2
    }

    $dotenvMatches = [regex]::Matches($cmd, '(?:^|[\s"' + "'" + '=/\\;|&<>(){}\[\],:])(\.env(?:\*[a-zA-Z0-9_.*?-]*|\?[a-zA-Z0-9_.*?-]*|\.[a-zA-Z0-9_.*?-]+)?)(?=[\s"' + "'" + ';|&<>(){}\[\],:]|$)', 'IgnoreCase')
    foreach ($dm in $dotenvMatches) {
      $tok = $dm.Groups[1].Value.ToLowerInvariant()
      if ($safeEnv -notcontains $tok) {
        [Console]::Error.WriteLine("UCCS pc-guard BLOCKED (Red Zone): shell accesses secret $tok")
        exit 2
      }
    }

    if (($readOnlyAgents -contains $agentType) -and (
        $cmd -match '((?:^|[;&|\n(`{])\s*(?:rm|del|erase|Remove-Item|ri|rd|rmdir|mkdir|md|New-Item|touch|mv|cp|chmod|chown|truncate|dd|Move-Item|Copy-Item|Rename-Item|rni|ren|Set-Item|Set-Content|Add-Content|Out-File|Clear-Content|Tee-Object)\b|\bsed\b[^\n;|&]*(?:\s-[a-zA-Z]*i\b|\s--in-place\b)|\bperl\b[^\n;|&]*\s-[a-zA-Z]*i\b|\|\s*tee\b|\bcurl\b[^\n;|&]*\s(?:-o\b|-O\b|--output(?:=|\b))|\bwget\b[^\n;|&]*\s(?:-O\b|--output-document(?:=|\b))|\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n;|&]*\s-OutFile\b|\bgit\s+(?:add|commit|push|pull|merge|rebase|reset|checkout|restore|clean|stash|tag|cherry-pick)\b|\b(?:pip|pip3|npm|pnpm|yarn|bun|cargo|uv|poetry)\s+(?:install|add|remove|uninstall|update|publish)\b|(?<![0-9A-Za-z_.-])(?:[012])?>>?(?![>&=])\s*(?!/dev/null\b|\$null\b|nul\b)\S)')) {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: read-only subagent '$agentType' cannot run mutating shell commands")
      exit 2
    }

    if ($agentType -eq 'uccs-tester' -and (
        $cmd -match '((^|[;&|]\s*)(mv|cp|chmod|chown|truncate|dd|Move-Item|Copy-Item|Set-Content|Add-Content|Out-File|New-Item|Clear-Content)\b|\b(sed|perl)\b[^\n;|&]*\s-i\b|\|\s*tee\b|\bgit\s+(add|commit|push|pull|merge|rebase|reset|checkout|restore|clean|stash|tag|cherry-pick)\b|\b(pip|pip3|npm|pnpm|yarn|bun|cargo|uv|poetry)\s+(install|add|remove|uninstall|update|publish)\b|(?<![0-9&])>>?(?![>&])\s*(?!/dev/null\b|\$null\b|nul\b)\S)')) {
      [Console]::Error.WriteLine('UCCS pc-guard BLOCKED: uccs-tester cannot run mutating git, package, or source-edit shell commands')
      exit 2
    }

    if ($cmd -match '((^|[;&|]\s*)(sudo|gsudo|runas)\b|Start-Process\b[^\n]*-Verb\s+RunAs|\b(systemctl|launchctl|sc\.exe|crontab|schtasks|bcdedit|New-Service|Set-Service|Stop-Service|Register-ScheduledTask|New-NetFirewallRule)\b|\breg(\.exe)?\s+(add|delete|import|restore|save)\b|CurrentVersion[\\/]Run|\b(Remove-Item|ri|del|erase|rd|rmdir)\b[^\n;|&]*\s-Recurse\b|\b(rd|rmdir)\b[^\n;|&]*\s/s\b|\bgit\s+push\b|\b(npm|pnpm|yarn|cargo|uv|poetry)\s+publish\b|\btwine\s+upload\b|\bdocker\s+push\b|\bgit\s+reset\s+--hard\b|\bgit\s+clean\b[^\n;|&]*\s-[a-zA-Z]*f)') {
      Emit-Ask "Hard Brake command requires confirmation"
    }
    exit 0
  }

  if ($tool.StartsWith('mcp__')) {
    if ($stdinText -match $redVaultRe) {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED (Red Zone): $tool references credential vault")
      exit 2
    }
    if (($readOnlyAgents -contains $agentType) -and ($tool -cmatch '^(?i:mcp__)(?:.*(?:[_\-.]|(?<=[a-z0-9])(?=[A-Z])))?(?i:write|edit|create|delete|move|patch|mkdir|remove|rename|copy|append|save|put|rm)(?:$|[_\-.]|(?=[A-Z]))')) {
      [Console]::Error.WriteLine("UCCS pc-guard BLOCKED: read-only subagent '$agentType' cannot mutate via $tool")
      exit 2
    }
    Emit-Ask "Amber Zone MCP/desktop tool $tool"
  }

  if ($safePassthrough -contains $tool) { exit 0 }

  Emit-Ask "Unrecognized tool $tool requires confirmation"
} catch {
  [Console]::Error.WriteLine("UCCS pc-guard fail-closed: $_")
  exit 2
}
