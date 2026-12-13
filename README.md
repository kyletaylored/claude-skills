# claude-skills

Agent skills I use across projects: ones I wrote or changed in `skills/`, and pinned
copies of third-party skills I want in every project in `vendor/`. Third-party skills
that already install for my whole user (Tripo Studio MCP, Cloudflare, ...) are not
kept here.

| Skill | Source | What it does |
|---|---|---|
| `game-asset-pipeline` | own | Concept sheets → Tripo 3D models → rigging → engine export, with an approval gate at every stage |
| `kicad-board-workflow` | own | House rules for KiCad boards: mechanical fit first, MCP-only edits checked by netlist, release gate before ordering |
| `drc-check`, `fabrication-output`, `kicad-design-review`, `pcb-design`, `schematic-review`, `visual-excellence`, `wired-subcircuit-design` | `vendor/kicad-mcp-pro` (v4.28.1, AGPL) | Workflows for the kicad-mcp-pro MCP server; see its `NOTICE.md` |

## Agents

Subagents for every project, in `agents/`. Each one runs on the cheapest model that does
the job well and returns a short report, so long output stays out of the main conversation.
A project's own `.claude/agents/` file with the same name wins over these.

| Agent | Model | Use it for |
|---|---|---|
| `Explore` | Haiku | Replaces the built-in search agent (which runs on the main model) |
| `reviewer` | Sonnet | Read-only review of a finished change against its task |
| `verifier` | Haiku | Runs type check, lint, tests or build and reports failures only |
| `visual-check` | Sonnet | Browser screenshots and console checks of a page or game, reported as text |

`user-claude.md` holds working rules for every project: when to hand work to these
agents, and keeping sessions short. `~/.claude/CLAUDE.md` is one line that imports it:
`@~/Documents/server/github/claude-skills/user-claude.md`.

## Usage report

`scripts/usage_report.py` reads Claude Code's session transcripts and shows where tokens
went (by project, model, subagent and tool output). The first baseline is in
`docs/usage-baseline-2026-12-10.md`.

```powershell
uv run --no-project python -I scripts/usage_report.py --since 2026-12-11
```

`scripts/benchmark.ps1` runs three fixed read-only tasks on Opus, with and without
subagents, and prints cost, time and turns for each. Its correct answers and the first
results are in the same baseline document. It needs `claude` on PATH with a current login
(`claude auth login`), and the `edgewrath` and `decoy-board` repos under `-Root`
(default `~/Documents/server/github`). Results go to `$env:TEMP\claude-bench\<date>`.

```powershell
pwsh scripts/benchmark.ps1
```

## Use on a machine

Each skill folder is linked into `~/.claude/skills/`, and `agents/` is linked as
`~/.claude/agents`, so Claude Code loads them and every edit shows up here. On Windows
(no admin rights needed), from this folder:

```powershell
Get-ChildItem skills, vendor -Directory -Recurse -Depth 1 | Where-Object { Test-Path "$($_.FullName)\SKILL.md" } | ForEach-Object { $l = "$HOME\.claude\skills\$($_.Name)"; if (-not (Test-Path $l)) { New-Item -ItemType Junction -Path $l -Target $_.FullName } }
```

```powershell
if (-not (Test-Path "$HOME\.claude\agents")) { New-Item -ItemType Junction -Path "$HOME\.claude\agents" -Target "$PWD\agents" }
```

The tools the skills drive are installed separately: the `tripo` CLI, Blender,
KiCad 10 and `uv tool install kicad-mcp-pro`.
