# .agents/hooks/pc-guard.ps1 - usage: [-Strict] [-Protocol antigravity|legacy] (Windows PowerShell 5.1+)
param(
  [switch]$Strict,
  [string]$Protocol = ''
)
$ErrorActionPreference = 'Stop'
try {
  [Console]::InputEncoding = [Text.Encoding]::UTF8
  $stdinText = [Console]::In.ReadToEnd()
  if ([string]::IsNullOrWhiteSpace($stdinText)) { throw 'empty stdin' }

  $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
  $pyScript = Join-Path $scriptDir 'pc-guard.py'

  $pyCmd = Get-Command python -ErrorAction SilentlyContinue
  if ($null -eq $pyCmd) { $pyCmd = Get-Command python3 -ErrorAction SilentlyContinue }
  if ($null -ne $pyCmd -and (Test-Path -LiteralPath $pyScript)) {
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = $utf8NoBom
    [Console]::OutputEncoding = $utf8NoBom
    $pyArgs = @($pyScript)
    if ($Strict) { $pyArgs += '--strict' }
    if (-not [string]::IsNullOrWhiteSpace($Protocol)) { $pyArgs += @('--protocol', $Protocol) }
    $out = $stdinText | & $pyCmd.Source @pyArgs
    $code = $LASTEXITCODE
    if ($null -ne $out -and "$out".Length -gt 0) {
      [Console]::Out.WriteLine(($out -join "`n"))
    }
    if ($code -eq 0) { exit 0 } else { exit 2 }
  }

  # Native PowerShell 5.1+ fallback when Python is unavailable
  $j = $stdinText | ConvertFrom-Json
  $isAgy = ($Protocol -eq 'antigravity') -or ($Protocol -ne 'legacy' -and ($null -ne $j.toolCall -or $null -ne $j.workspacePaths -or $null -ne $j.hookEventName))

  function Emit-Decision([string]$Decision, [string]$Reason) {
    if ($Strict -and ($Decision -in @('ask', 'force_ask'))) { $Decision = 'deny' }
    if ($isAgy) {
      $obj = @{ decision = $Decision }
      if (-not [string]::IsNullOrWhiteSpace($Reason)) { $obj['reason'] = $Reason }
      [Console]::Out.WriteLine(($obj | ConvertTo-Json -Compress))
      exit 0
    }
    if ($Decision -eq 'allow') { exit 0 }
    if ($Decision -in @('ask', 'force_ask')) {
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
    [Console]::Error.WriteLine($Reason)
    exit 2
  }

  $projRaw = ''
  if ($null -ne $j.workspacePaths -and $j.workspacePaths.Count -gt 0) { $projRaw = [string]$j.workspacePaths[0] }
  if ([string]::IsNullOrWhiteSpace($projRaw) -and $null -ne $j.cwd) { $projRaw = [string]$j.cwd }
  if ([string]::IsNullOrWhiteSpace($projRaw)) { $projRaw = [string]$env:UCCS_PROJECT_DIR }
  if ([string]::IsNullOrWhiteSpace($projRaw)) { $projRaw = [string]$env:CLAUDE_PROJECT_DIR }
  if ($projRaw.StartsWith('file:///')) { $projRaw = $projRaw.Substring(8) }
  if ([string]::IsNullOrWhiteSpace($projRaw)) { Emit-Decision 'deny' 'UCCS pc-guard fail-closed: workspace path is not set' }

  $projRoot = [IO.Path]::GetFullPath($projRaw).TrimEnd('\', '/')
  $homeRoot = [Environment]::GetFolderPath('UserProfile').TrimEnd('\', '/')

  if ($null -ne $j.toolCall) {
    $tool = [string]$j.toolCall.name
    $tInput = $j.toolCall.args
  } else {
    $tool = [string]$j.tool_name
    $tInput = $j.tool_input
  }
  if ([string]::IsNullOrWhiteSpace($tool) -or $null -eq $tInput) { Emit-Decision 'deny' 'UCCS pc-guard fail-closed: missing tool or args' }

  $agentType = [string]$j.agentType
  if ([string]::IsNullOrWhiteSpace($agentType)) { $agentType = [string]$j.agent_type }
  if ([string]::IsNullOrWhiteSpace($agentType)) { $agentType = [string]$env:UCCS_AGENT_TYPE }

  $redVaultRe = '(^|[\s"' + "'" + '=/~\\;|&<>(){}\[\],:])(\.ssh|\.gnupg|\.aws|\.azure|\.config[\\/]gcloud|\.kube|\.docker[\\/]config\.json|\.npmrc|\.pypirc|\.netrc|\.git-credentials|\.cargo[\\/]credentials|\.config[\\/]gh|Microsoft[\\/](Credentials|Vault|Protect)|Google[-\\/]Chrome|Brave-Browser|Microsoft[- \\/]Edge|Mozilla[\\/]Firefox|Library[\\/](Safari|Keychains)|/etc/(shadow|gshadow|master\.passwd|sudoers)|System32[\\/]config[\\/](SAM|SYSTEM|SECURITY))([/\\\s"' + "'" + ';|&<>(){}\[\],:*?]|$)'
  $protectedControlRe = '(\.agents[\\/](hooks|hooks\.json|plugins\.json|skills\.json|rules\.json|plugins[\\/][^/\\\s]+[\\/](hooks|hooks\.json|plugin\.json))|\.gemini[\\/](config|settings|GEMINI\.md|antigravity-cli[\\/]settings)|\.claude[\\/](hooks|settings)|\.git[\\/](hooks|config)|(^|[\\/])(GEMINI|CLAUDE)\.local\.md([\\/]|$))'
  $dotenvTokRe = '(?:^|[\s"' + "'" + '=/\\;|&<>(){}\[\],:])(\.env(?:\*[a-zA-Z0-9_.*?-]*|\?[a-zA-Z0-9_.*?-]*|\.[a-zA-Z0-9_.*?-]+)?)(?=[\s"' + "'" + ';|&<>(){}\[\],:]|$)'
  $shortName83Re = '((?:^|[\s"' + "'" + '=/\\;|&<>(){}\[\],:])\.?(?:env|gemini|agents|claude|settin|pc-pol|pc-gua)[a-z0-9_-]*~\d|[\\/](?!HEAD~\d|main~\d|master~\d)[a-z0-9_.-]{1,6}~\d(?:\.[a-z0-9]{1,4})?(?=[\\/\s"' + "'" + ';|&<>)]|$))'
  $safeEnv = @('.env.example', '.env.sample', '.env.template', '.env.dist', '.env.schema')
  $readOnlyAgents = @('uccs-security', 'uccs-debugger', 'uccs-done-check', 'uccs-planner', 'uccs-mapper', 'uccs-reviewer', 'uccs-researcher', 'researcher', 'architect', 'threat-modeler', 'tailnet-architect', 'desktop-architect', 'ws-protocol-designer', 'security-auditor', 'uccs-review-analyst')
  $readOnlyBashMutationRe = '((?:^|[;&|\n(`{])\s*(?:rm|rmdir|rd|del|erase|mv|cp|chmod|chown|touch|truncate|dd|mkdir|md|tee|ln|patch|Remove-Item|ri|Move-Item|Copy-Item|Set-Content|Add-Content|Out-File|New-Item|Clear-Content|Rename-Item|rni|ren|Set-Item|Tee-Object)\b|\bsed\b[^\n;|&]*(?:\s-(?:[a-zA-Z]*i)\b|\s--in-place\b)|\bperl\b[^\n;|&]*\s-[a-zA-Z]*i\b|\bfind\b[^\n;|&]*\s-(?:delete|fprint|fprintf)\b|\|\s*tee\b|\bgit(?:\s+(?:-[Cc]\s+\S+|--git-dir(?:=\S+|\s+\S+)|--work-tree(?:=\S+|\s+\S+)|--no-pager|--bare))*\s+(?:add|commit|push|pull|merge|rebase|reset|checkout|restore|clean|stash|tag|cherry-pick)\b|\b(?:pip|pip3|npm|pnpm|yarn|bun|cargo|uv|poetry)\s+(?:install|add|remove|uninstall|update|publish)\b|\bcurl\b[^\n;|&]*(?:\s-(?:[a-zA-Z]*[oO])\b|\s--output\b)|\bwget\b[^\n;|&]*(?:\s-(?:[a-zA-Z]*[oO])\b|\s--output-document\b)|\b(?:iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n;|&]*\s-OutFile\b|(?<![0-9-=])(?:[012])?>>?(?![>&=])\s*(?!/dev/null\b|\$null\b|nul\b)\S)'
  $readOnlyMcpMutationRe = '(?:^|(?<=[^A-Za-z0-9])|(?<=[a-z0-9])(?=[A-Z]))(?i:write|edit|create|delete|move|patch|mkdir|remove|rename|copy|append|save|put|rm|replace|update|upsert|insert|unlink|rmdir|truncate|modify|drop|chmod|chown|symlink|push)(?:(?=$|[^A-Za-z0-9])|(?<=[a-z])(?=[A-Z])|(?=[A-Z][a-z]))'
  $safePassthrough = @('search_web', 'read_url_content', 'invoke_subagent', 'define_subagent', 'manage_subagents', 'send_message', 'run_workflow', 'manage_task', 'schedule', 'ask_question', 'update_focus', 'update_steps', 'search_marketplace', 'list_plugin_accounts', 'swarm', 'generate_image', 'WebSearch', 'WebFetch', 'Agent', 'Task', 'TaskOutput', 'TaskStop', 'TodoRead', 'TodoWrite', 'AskUserQuestion', 'Skill', 'SlashCommand', 'EnterPlanMode', 'ExitPlanMode', 'ToolSearch', 'ListMcpResourcesTool', 'ReadMcpResourceTool')

  function Get-JsonStrings($Node) {
    $acc = New-Object System.Collections.Generic.List[string]
    if ($null -eq $Node) { return $acc }
    if ($Node -is [string]) {
      $acc.Add($Node)
      return $acc
    }
    if ($Node -is [System.Collections.IEnumerable]) {
      foreach ($item in $Node) {
        foreach ($s in (Get-JsonStrings $item)) { $acc.Add($s) }
      }
      return $acc
    }
    if ($Node -is [psobject]) {
      foreach ($prop in $Node.PSObject.Properties) {
        foreach ($s in (Get-JsonStrings $prop.Value)) { $acc.Add($s) }
      }
    }
    return $acc
  }

  function Test-PathAccess([string]$RawPath, [bool]$IsWrite) {
    $raw = $RawPath.Trim()
    if ([string]::IsNullOrWhiteSpace($raw)) {
      return @('deny', 'UCCS pc-guard fail-closed: empty path')
    }
    if ($raw.ToLowerInvariant().StartsWith('file://')) {
      $u = [Uri]$raw
      $raw = [Uri]::UnescapeDataString($u.AbsolutePath)
      if ($raw -match '^/[A-Za-z]:/') { $raw = $raw.Substring(1) }
    }
    $origRaw = $raw
    if ($raw -eq '~') { $raw = $homeRoot }
    elseif ($raw.StartsWith('~/') -or $raw.StartsWith('~\')) { $raw = Join-Path $homeRoot $raw.Substring(2) }
    $raw = $raw -replace '%USERPROFILE%', $homeRoot
    if (-not [IO.Path]::IsPathRooted($raw)) { $raw = Join-Path $projRoot $raw }
    $tailCheck = if ($raw.Length -ge 2 -and $raw[1] -eq ':') { $raw.Substring(2) } else { $raw }
    if ($tailCheck -match ':' -or $raw -match '~\d') {
      return @('deny', "UCCS pc-guard BLOCKED: ADS or 8.3 alias in path ($origRaw)")
    }
    $full = [IO.Path]::GetFullPath($raw)
    $leaf = [IO.Path]::GetFileName($full.TrimEnd('\', '/')).ToLowerInvariant()
    if (($leaf -eq '.env' -or $leaf.StartsWith('.env.')) -and ($safeEnv -notcontains $leaf)) {
      return @('deny', "UCCS pc-guard BLOCKED (Red Zone): secret environment file ($leaf)")
    }
    if ($full -match $redVaultRe) {
      return @('deny', "UCCS pc-guard BLOCKED (Red Zone): credential/browser vault ($full)")
    }
    if ($IsWrite -and ($full -match $protectedControlRe)) {
      return @('deny', "UCCS pc-guard BLOCKED (Red Zone): protected UCCS/Git control path ($full)")
    }
    if ($IsWrite -and ($readOnlyAgents -contains $agentType)) {
      return @('deny', "UCCS pc-guard BLOCKED: read-only subagent '$agentType' cannot write ($full)")
    }
    if ($IsWrite -and $agentType -eq 'uccs-skill-builder') {
      if (-not ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase))) {
        return @('deny', 'UCCS pc-guard BLOCKED: uccs-skill-builder write outside .agents/skills/<slug>/')
      }
      $relSkill = $full.Substring($projRoot.Length).TrimStart('\', '/').Replace('\', '/')
      if (($relSkill -notmatch '^(\.agents|\.claude)/skills/[a-z0-9][a-z0-9-]*/.+') -or (($origRaw.Replace('\', '/') -split '/') -contains '..')) {
        return @('deny', 'UCCS pc-guard BLOCKED: uccs-skill-builder write outside .agents/skills/<slug>/')
      }
      $curSeg = $projRoot
      foreach ($seg in ($relSkill -split '/')) {
        $curSeg = Join-Path $curSeg $seg
        $it = Get-Item -LiteralPath $curSeg -Force -ErrorAction SilentlyContinue
        if ($null -ne $it -and (($it.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)) {
          return @('deny', "UCCS pc-guard BLOCKED: symlink or junction inside skills directory ($relSkill)")
        }
      }
    }
    if ($IsWrite -and $agentType -eq 'uccs-tester') {
      if (($origRaw.Replace('\', '/') -split '/') -contains '..') {
        return @('deny', "UCCS pc-guard BLOCKED: uccs-tester path traversal '..' is blocked")
      }
      if (-not ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase))) {
        return @('deny', 'UCCS pc-guard BLOCKED: uccs-tester write outside workspace')
      }
      $relTest = $full.Substring($projRoot.Length).TrimStart('\', '/').Replace('\', '/')
      $curSeg = $projRoot
      foreach ($seg in ($relTest -split '/')) {
        $curSeg = Join-Path $curSeg $seg
        $it = Get-Item -LiteralPath $curSeg -Force -ErrorAction SilentlyContinue
        if ($null -ne $it -and (($it.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)) {
          return @('deny', "UCCS pc-guard BLOCKED: symlink or junction inside test path ($relTest)")
        }
      }
      if (($relTest -match '((^|/)((GEMINI|CLAUDE)(\.local)?\.md|AGENTS\.md|\.(agents?|gemini|claude)|_agents?)(/|$)|^docs/uccs(/|$))') -or
          ($relTest -notmatch '^((.+/)?(tests?|__tests__)/.+|(.+/)?(conftest\.py|test_[^/]+\.py|[^/]+_test\.(py|go|rs|rb)|[^/]+\.(test|spec)\.[a-z0-9]+))$')) {
        return @('deny', "UCCS pc-guard BLOCKED: uccs-tester write outside test paths ($relTest)")
      }
    }
    if ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or $full.Equals($projRoot, [StringComparison]::OrdinalIgnoreCase)) {
      return @('allow', '')
    }
    if (-not $IsWrite) { return @('ask', "Amber Zone read outside workspace ($full)") }
    return @('deny', "UCCS pc-guard BLOCKED: write outside workspace ($full)")
  }

  if ($tool -in @('read_file', 'view_file', 'write_file', 'edit_file', 'replace_file_content', 'multi_replace_file_content', 'grep_search', 'find_by_name', 'list_dir', 'Read', 'NotebookRead', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit', 'Glob', 'Grep')) {
    $isWrite = $tool -in @('write_file', 'edit_file', 'replace_file_content', 'multi_replace_file_content', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit')
    if ($isWrite -and ($readOnlyAgents -contains $agentType)) {
      Emit-Decision 'deny' "UCCS pc-guard BLOCKED: read-only subagent '$agentType' cannot call $tool"
    }
    $raw = [string]$tInput.Path
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$tInput.TargetFile }
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$tInput.SearchPath }
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$tInput.file_path }
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$tInput.notebook_path }
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$tInput.path }
    if ([string]::IsNullOrWhiteSpace($raw)) {
      if ($tool -in @('grep_search', 'find_by_name', 'list_dir', 'Glob', 'Grep')) { $raw = $projRoot } else { Emit-Decision 'deny' "empty path in $tool" }
    }
    if ($raw -eq '~') { $raw = $homeRoot }
    elseif ($raw.StartsWith('~/') -or $raw.StartsWith('~\')) { $raw = Join-Path $homeRoot $raw.Substring(2) }
    $raw = $raw -replace '%USERPROFILE%', $homeRoot
    if (-not [IO.Path]::IsPathRooted($raw)) { $raw = Join-Path $projRoot $raw }
    if ($raw.Substring(2) -match ':' -or $raw -match '~\d') {
      Emit-Decision 'deny' "UCCS pc-guard BLOCKED: ADS or 8.3 alias in path ($raw)"
    }
    $full = [IO.Path]::GetFullPath($raw)
    $leaf = [IO.Path]::GetFileName($full.TrimEnd('\', '/')).ToLowerInvariant()
    if (($leaf -eq '.env' -or $leaf.StartsWith('.env.')) -and ($safeEnv -notcontains $leaf)) {
      Emit-Decision 'deny' "UCCS pc-guard BLOCKED (Red Zone): secret environment file ($leaf)"
    }
    if ($full -match $redVaultRe) {
      Emit-Decision 'deny' "UCCS pc-guard BLOCKED (Red Zone): credential/browser vault ($full)"
    }
    if ($isWrite -and ($full -match '(\.agents[\\/](hooks|hooks\.json|plugins\.json|skills\.json)|\.gemini[\\/](config|settings)|\.claude[\\/](hooks|settings)|\.git[\\/](hooks|config)|GEMINI\.local\.md|CLAUDE\.local\.md)')) {
      Emit-Decision 'deny' "UCCS pc-guard BLOCKED (Red Zone): protected UCCS/Git control path ($full)"
    }
    if ($isWrite -and $agentType -eq 'uccs-skill-builder') {
      $relSkill = $full.Substring($projRoot.Length).TrimStart('\', '/').Replace('\', '/')
      if (-not ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase)) -or ($relSkill -notmatch '^(\.agents|\.claude)/skills/[a-z0-9][a-z0-9-]*/.+')) {
        Emit-Decision 'deny' 'UCCS pc-guard BLOCKED: uccs-skill-builder write outside .agents/skills/<slug>/'
      }
    }
    if ($isWrite -and $agentType -eq 'uccs-tester') {
      if (($raw.Replace('\', '/') -split '/') -contains '..') {
        Emit-Decision 'deny' "UCCS pc-guard BLOCKED: uccs-tester path traversal '..' is blocked"
      }
      if (-not ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase))) {
        Emit-Decision 'deny' 'UCCS pc-guard BLOCKED: uccs-tester write outside workspace'
      }
      $relTest = $full.Substring($projRoot.Length).TrimStart('\', '/').Replace('\', '/')
      $curSeg = $projRoot
      foreach ($seg in ($relTest -split '/')) {
        $curSeg = Join-Path $curSeg $seg
        $it = Get-Item -LiteralPath $curSeg -Force -ErrorAction SilentlyContinue
        if ($null -ne $it -and (($it.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0)) {
          Emit-Decision 'deny' "UCCS pc-guard BLOCKED: symlink or junction inside test path ($relTest)"
        }
      }
      if (($relTest -match '((^|/)((GEMINI|CLAUDE)(\.local)?\.md|AGENTS\.md|\.(agents?|gemini|claude)|_agents?)(/|$)|^docs/uccs(/|$))') -or
          ($relTest -notmatch '^((.+/)?(tests?|__tests__)/.+|(.+/)?(conftest\.py|test_[^/]+\.py|[^/]+_test\.(py|go|rs|rb)|[^/]+\.(test|spec)\.[a-z0-9]+))$')) {
        Emit-Decision 'deny' "UCCS pc-guard BLOCKED: uccs-tester write outside test paths ($relTest)"
      }
    }
    if ($full.StartsWith($projRoot + '\', [StringComparison]::OrdinalIgnoreCase) -or $full.Equals($projRoot, [StringComparison]::OrdinalIgnoreCase)) {
      Emit-Decision 'allow' ''
    }
    if (-not $isWrite) { Emit-Decision 'ask' "Amber Zone read outside workspace ($full)" }
    Emit-Decision 'deny' "UCCS pc-guard BLOCKED: write outside workspace ($full)"
  }

  if ($tool -in @('run_command', 'Bash', 'PowerShell')) {
    if ($agentType -eq 'uccs-skill-builder') {
      Emit-Decision 'deny' 'UCCS pc-guard BLOCKED: uccs-skill-builder cannot run shell commands'
    }
    $cmd = [string]$tInput.CommandLine
    if ([string]::IsNullOrWhiteSpace($cmd)) { $cmd = [string]$tInput.command }
    if ([string]::IsNullOrWhiteSpace($cmd)) { $cmd = [string]$tInput.script }
    if ([string]::IsNullOrWhiteSpace($cmd)) { Emit-Decision 'deny' 'empty shell command' }

    if ($cmd -match $redVaultRe -or
        $cmd -match '\b(curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^|\n]*\|\s*(sudo\s+|gsudo\s+)?(sh|bash|pwsh|powershell|cmd|iex|Invoke-Expression|python3?|node)\b' -or
        $cmd -match '\b(iex|Invoke-Expression)\b\s*\([^)\n]*\b(iwr|irm|Invoke-WebRequest|Invoke-RestMethod|DownloadString|WebClient|curl|wget)\b' -or
        $cmd -match '\b(powershell|pwsh)(\.exe)?\b[^\n]*\s-(e|ec|enc|encodedcommand)\b' -or
        $cmd -match '(\.agents[\\/](hooks|hooks\.json)|\.gemini[\\/](config|settings)|\.claude[\\/](hooks|settings)|\.git[\\/](hooks|config)|\bpc-policy\s+(allow-read|allow-write|revoke|set|reset)\b)' -or
        $cmd -match '((^|[;&|]\s*)(env|printenv|set)(\s*([;&|)>]|$))|\b(Get-ChildItem|gci|dir|ls)\s+env:(?![/\\][a-zA-Z0-9_]+)|\[Environment\]::GetEnvironmentVariables|/proc/(self|\d+)/environ)' -or
        $cmd -match '\b(mkfs|fdisk|parted|wipefs|diskpart|Format-Volume|Clear-Disk|cipher\s+/w:)\b') {
      Emit-Decision 'deny' 'UCCS pc-guard BLOCKED (Red Zone): dangerous command, env dump, or credential vault reference'
    }
    $dotenvMatches = [regex]::Matches($cmd, '(?:^|[\s"' + "'" + '=/\\;|&<>(){}\[\],:])(\.env(?:\*[a-zA-Z0-9_.*?-]*|\?[a-zA-Z0-9_.*?-]*|\.[a-zA-Z0-9_.*?-]+)?)(?=[\s"' + "'" + ';|&<>(){}\[\],:]|$)', 'IgnoreCase')
    foreach ($dm in $dotenvMatches) {
      $tok = $dm.Groups[1].Value.ToLowerInvariant()
      if ($safeEnv -notcontains $tok) { Emit-Decision 'deny' "UCCS pc-guard BLOCKED (Red Zone): shell accesses secret $tok" }
    }
    if (($readOnlyAgents -contains $agentType) -and ($cmd -match $readOnlyBashMutationRe)) {
      Emit-Decision 'deny' "UCCS pc-guard BLOCKED: read-only subagent '$agentType' cannot run mutating shell commands"
    }
    if ($agentType -eq 'uccs-tester' -and (
        $cmd -match '((^|[;&|]\s*)(mv|cp|chmod|chown|truncate|dd|Move-Item|Copy-Item|Set-Content|Add-Content|Out-File|New-Item|Clear-Content)\b|\b(sed|perl)\b[^\n;|&]*\s-i\b|\|\s*tee\b|\bgit\s+(add|commit|push|pull|merge|rebase|reset|checkout|restore|clean|stash|tag|cherry-pick)\b|\b(pip|pip3|npm|pnpm|yarn|bun|cargo|uv|poetry)\s+(install|add|remove|uninstall|update|publish)\b|(?<![0-9&])>>?(?![>&])\s*(?!/dev/null\b|\$null\b|nul\b)\S)')) {
      Emit-Decision 'deny' 'UCCS pc-guard BLOCKED: uccs-tester cannot run mutating git, package, or source-edit shell commands'
    }
    if ($cmd -match '((^|[;&|]\s*)(sudo|gsudo|runas)\b|Start-Process\b[^\n]*-Verb\s+RunAs|\b(systemctl|launchctl|sc\.exe|crontab|schtasks|bcdedit|New-Service|Set-Service|Stop-Service|Register-ScheduledTask|New-NetFirewallRule)\b|\breg(\.exe)?\s+(add|delete|import|restore|save)\b|CurrentVersion[\\/]Run|\b(Remove-Item|ri|del|erase|rd|rmdir)\b[^\n;|&]*\s-Recurse\b|\b(rd|rmdir)\b[^\n;|&]*\s/s\b|\bgit\s+push\b|\b(npm|pnpm|yarn|cargo|uv|poetry)\s+publish\b|\btwine\s+upload\b|\bdocker\s+push\b|\bgit\s+reset\s+--hard\b|\bgit\s+clean\b[^\n;|&]*\s-[a-zA-Z]*f)') {
      Emit-Decision 'force_ask' 'UCCS Hard Brake: command requires confirmation'
    }
    Emit-Decision 'allow' ''
  }

  if ($tool.StartsWith('mcp__') -or $tool.StartsWith('mcp_') -or $tool.StartsWith('browser_') -or $tool -eq 'browser') {
    $isMcpTool = $tool.StartsWith('mcp__') -or $tool.StartsWith('mcp_')
    $isMcpMutation = $tool -cmatch $readOnlyMcpMutationRe
    $allStrings = Get-JsonStrings $tInput
    foreach ($val in $allStrings) {
      if ([string]::IsNullOrEmpty($val)) { continue }
      if ($val -match $redVaultRe) {
        Emit-Decision 'deny' "UCCS pc-guard BLOCKED (Red Zone): $tool references credential vault"
      }
      $dmList = [regex]::Matches($val, $dotenvTokRe, 'IgnoreCase')
      foreach ($dm in $dmList) {
        $tok = $dm.Groups[1].Value.ToLowerInvariant()
        if ($safeEnv -notcontains $tok) {
          Emit-Decision 'deny' "UCCS pc-guard BLOCKED (Red Zone): $tool accesses secret $tok"
        }
      }
      $singleLine = -not ($val.Contains("`n") -or $val.Contains("`r"))
      $isPathLike = $singleLine -and (
        $val.StartsWith('file://', [StringComparison]::OrdinalIgnoreCase) -or
        $val.StartsWith('/') -or $val.StartsWith('~/') -or $val.StartsWith('~\') -or
        $val.StartsWith('.') -or $val.StartsWith('%USERPROFILE%', [StringComparison]::OrdinalIgnoreCase) -or
        ($val -match '^[A-Za-z]:[\\/]') -or
        (($val.Contains('/') -or $val.Contains('\')) -and ($val -notmatch '^https?://') -and ($val -notmatch '\s:\s'))
      )
      if ($isPathLike -and ($val -match $shortName83Re)) {
        Emit-Decision 'deny' "UCCS pc-guard BLOCKED (Red Zone): Windows 8.3 short-name alias in $tool"
      }
      if ($isMcpMutation -and ($val -match $protectedControlRe)) {
        Emit-Decision 'deny' "UCCS pc-guard BLOCKED (Red Zone): $tool targets protected UCCS/Git control path"
      }
      if ($isPathLike) {
        $rzCheck = Test-PathAccess $val $isMcpMutation
        if ($rzCheck[0] -eq 'deny' -and ($rzCheck[1] -like '*(Red Zone)*' -or $rzCheck[1] -like '*ADS or 8.3*')) {
          Emit-Decision 'deny' $rzCheck[1]
        }
      }
    }
    if ($isMcpTool -and $isMcpMutation -and ($readOnlyAgents -contains $agentType)) {
      Emit-Decision 'deny' "UCCS pc-guard BLOCKED: read-only subagent '$agentType' cannot mutate via $tool"
    }
    if ($tool.ToLowerInvariant().Contains('filesystem')) {
      $extractedPaths = New-Object System.Collections.Generic.List[string]
      foreach ($sKey in @('path', 'file_path', 'filePath', 'source', 'destination', 'target', 'uri', 'Path')) {
        $prop = $tInput.PSObject.Properties[$sKey]
        if ($null -ne $prop) {
          if (($prop.Value -isnot [string]) -or [string]::IsNullOrWhiteSpace($prop.Value)) {
            Emit-Decision 'deny' "UCCS pc-guard fail-closed: invalid path value in $tool.$sKey"
          }
          $extractedPaths.Add([string]$prop.Value)
        }
      }
      foreach ($lKey in @('paths', 'files', 'sources', 'targets')) {
        $prop = $tInput.PSObject.Properties[$lKey]
        if ($null -ne $prop) {
          if ($null -eq $prop.Value -or ($prop.Value -is [string]) -or -not ($prop.Value -is [System.Collections.IEnumerable])) {
            Emit-Decision 'deny' "UCCS pc-guard fail-closed: invalid path list in $tool.$lKey"
          }
          $listCount = 0
          foreach ($item in $prop.Value) {
            if (($item -isnot [string]) -or [string]::IsNullOrWhiteSpace($item)) {
              Emit-Decision 'deny' "UCCS pc-guard fail-closed: non-string path item in $tool.$lKey"
            }
            $extractedPaths.Add([string]$item)
            $listCount++
          }
          if ($listCount -eq 0) {
            Emit-Decision 'deny' "UCCS pc-guard fail-closed: empty path list in $tool.$lKey"
          }
        }
      }
      if ($extractedPaths.Count -eq 0) {
        Emit-Decision 'deny' "UCCS pc-guard fail-closed: no path arguments found in $tool"
      }
      $pendingAsk = ''
      foreach ($ep in $extractedPaths) {
        $res = Test-PathAccess $ep $isMcpMutation
        if ($res[0] -eq 'deny') {
          Emit-Decision 'deny' $res[1]
        }
        if ($res[0] -eq 'ask' -and [string]::IsNullOrEmpty($pendingAsk)) {
          $pendingAsk = $res[1]
        }
      }
      if (-not [string]::IsNullOrEmpty($pendingAsk)) {
        Emit-Decision 'ask' $pendingAsk
      }
      Emit-Decision 'allow' ''
    }
    Emit-Decision 'ask' "Amber Zone GUI/MCP tool $tool"
  }

  if ($safePassthrough -contains $tool) { Emit-Decision 'allow' '' }

  Emit-Decision 'ask' "Unrecognized tool $tool requires confirmation"
} catch {
  if ($Protocol -eq 'antigravity') {
    [Console]::Out.WriteLine((@{ decision = 'deny'; reason = "UCCS pc-guard fail-closed: $_" } | ConvertTo-Json -Compress))
    exit 0
  }
  [Console]::Error.WriteLine("UCCS pc-guard fail-closed: $_")
  exit 2
}
