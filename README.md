# claude-skills

Agent skills I wrote or changed. Third-party skills I only install (Tripo Studio MCP, Cloudflare, ...) are not kept here.

| Skill | What it does |
|---|---|
| `game-asset-pipeline` | Concept sheets → Tripo 3D models → rigging → engine export, with an approval gate at every stage |

## Use on a machine

Each skill folder is linked into `~/.claude/skills/` so Claude Code loads it and every edit shows up here. On Windows (no admin rights needed):

```powershell
New-Item -ItemType Junction -Path "$HOME\.claude\skills\game-asset-pipeline" -Target "$PWD\skills\game-asset-pipeline"
```
