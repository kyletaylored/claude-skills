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

## Use on a machine

Each skill folder is linked into `~/.claude/skills/` so Claude Code loads it and every
edit shows up here. On Windows (no admin rights needed), from this folder:

```powershell
Get-ChildItem skills, vendor -Directory -Recurse -Depth 1 | Where-Object { Test-Path "$($_.FullName)\SKILL.md" } | ForEach-Object { $l = "$HOME\.claude\skills\$($_.Name)"; if (-not (Test-Path $l)) { New-Item -ItemType Junction -Path $l -Target $_.FullName } }
```

The tools the skills drive are installed separately: the `tripo` CLI, Blender,
KiCad 10 and `uv tool install kicad-mcp-pro`.
