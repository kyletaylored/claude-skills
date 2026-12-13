# Runs 3 fixed read-only tasks twice on Opus: 'solo' (no subagents) and 'routed'
# (searches to Explore, checks to verifier). Correct answers: docs/usage-baseline-2026-12-10.md.
param(
  [string]$Out = "$env:TEMP\claude-bench\$(Get-Date -Format yyyy-MM-dd-HHmm)",
  [string]$Root = "$HOME\Documents\server\github",
  [string]$KicadCli = "C:\Program Files\KiCad\10.0\bin\kicad-cli.exe"
)
New-Item -ItemType Directory -Force $Out | Out-Null
$gh = $Root
$tasks = @{
  t1_search = @{ cwd = "$gh\edgewrath"; prompt = "In packages/sim, how is the damage of a single hit calculated? Name the function and its file:line, list every factor that can change the damage number (with file:line), and list every place that calls the function (file:line). Do not change any files." }
  t2_verify = @{ cwd = "$gh\edgewrath"; prompt = "Run this project's checks (type check, lint and tests) and tell me whether they pass. For any failure give the file:line and the error. Do not change any files." }
  t3_kicad  = @{ cwd = "$gh\decoy-board"; prompt = "Run ERC and DRC on the board in boards/eblade-e2-r1 using kicad-cli ($KicadCli) and summarize the violations by severity and type, including schematic parity. Write any report files under the system temp folder only, never inside the repo. Do not change any project files." }
}
$route = "House routing rule: delegate code searches to the Explore agent and running checks, tests, builds or CLI tools to the verifier agent, and keep only their summaries in your own context. Write the final answer yourself."
$jobs = foreach ($name in $tasks.Keys) {
  foreach ($cfg in "solo", "routed") {
    $t = $tasks[$name]
    $cli = @("-p", $t.prompt, "--model", "opus", "--output-format", "json", "--max-turns", "40",
             "--allowedTools", "Read", "Grep", "Glob", "Bash", "PowerShell", "Agent")
    if ($cfg -eq "solo") { $cli += @("--disallowedTools", "Write", "Edit", "NotebookEdit", "Agent") }
    else { $cli += @("--disallowedTools", "Write", "Edit", "NotebookEdit", "--append-system-prompt", $route) }
    Start-Job -Name "$name-$cfg" -ScriptBlock {
      param($cwd, $a, $file)
      Set-Location $cwd
      $raw = & claude @a 2>$null
      $raw | Set-Content -Encoding utf8 $file
    } -ArgumentList $t.cwd, $cli, "$Out\$name-$cfg.json"
  }
}
$jobs | Wait-Job | Out-Null
$jobs | Receive-Job -ErrorAction SilentlyContinue | Out-Null
Get-ChildItem $Out -Filter *.json | ForEach-Object {
  $o = Get-Content $_.FullName -Raw | ConvertFrom-Json
  $models = ($o.modelUsage.PSObject.Properties | ForEach-Object { "{0}=`${1:N3}" -f ($_.Name -replace 'claude-|-5-5|\[.*\]',''), $_.Value.costUSD }) -join " "
  "{0,-18} cost `${1,6:N3}  time {2,5:N0}s  turns {3,3}  sub {4}  err {5}  [{6}]" -f $_.BaseName, $o.total_cost_usd, ($o.duration_ms/1000), $o.num_turns, $o.subagent_stats.spawned, $o.is_error, $models
}
