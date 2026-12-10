# kicad-mcp-pro skills (vendored)

Unmodified copies of the workflow skills bundled with
[kicad-mcp-pro](https://github.com/oaslananka/kicad-mcp-pro) **v4.28.1**,
licensed AGPL-3.0 by their author. Kept here so they load in every project, not
only where the installer ran. Used internally; not redistributed.

They drive the kicad-mcp-pro MCP server. Install that once per machine:

```powershell
uv tool install kicad-mcp-pro
```

## Updating

Don't edit these files: changes belong in our own `skills/kicad-board-workflow`.
After upgrading kicad-mcp-pro, refresh the copies through the junctions:

```powershell
kicad-mcp-pro skills install --agent claude-code --scope user
git diff vendor/kicad-mcp-pro
```

Each `.kicad-mcp-pro.json` is the installer's ownership marker; keep it so the
refresh can replace the file.
