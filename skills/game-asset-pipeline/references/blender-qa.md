# Blender QA

Two levels. The first needs only Blender installed; the second needs a live Blender connection.

## 1. Automatic check: `pipeline.py qa` (free, read-only)

Runs Blender in the background (`--background --factory-startup`, so add-ons and any open Blender window are untouched), imports each model into an empty scene and reports:

- triangles, meshes, size in meters (Z up), textures and their sizes;
- bones and animation clip names;
- warnings: over the kind's triangle budget (`face_limits`, 15% slack), origin not at the feet/base, model off-center from its origin, rigged asset with no skeleton, fewer animation clips than were retargeted, no textures, many loose pieces or holes.

```powershell
uv run ~/.claude/skills/game-asset-pipeline/scripts/pipeline.py qa --batch 1
uv run ~/.claude/skills/game-asset-pipeline/scripts/pipeline.py qa --only hero_barbarian
uv run ~/.claude/skills/game-asset-pipeline/scripts/pipeline.py qa --file path/to/any_model.glb
```

It inspects the newest file each asset has: the export, else the approved rig, else the model. Results go to `art-pipeline/assets/<id>/qa.json` and the asset's `qa` entry in the manifest. Blender is found via `BLENDER_PATH`, `blender.path` in `pipeline.json`, `PATH`, or the standard install folders.

When to run: after stage 5 (budget check before paying for rigging), after stage 6 (skeleton and clips), and after stage 7 (origin and scale in the final file). Run it on the pilot always. Explain any WARN to the user in plain words with the suggested fix; INFO lines are usually harmless.

Fixes the warnings point to, cheapest first:

| Warning | Fix |
|---|---|
| Over budget | `tripo mesh decimate <task> --face-limit N` (bakes textures), or lower `face_limits` / raise the tier's `smart_low_poly` and regenerate |
| Origin not at feet / off-center | `export.convert.pivot_to_center_bottom: true` (paid convert), or one offset in engine code |
| Fewer clips than expected | Check the rig stage's retarget result; re-run retarget for the missing presets |
| No skeleton | Rig stage output wasn't used; check the export source |
| Feet tilted when planted (seen in the engine, or `fix-feet --measure` says "tilted") | `fix-feet`: rotates each foot bone on every frame so the planted foot matches the rest pose, then re-exports. Needs a GLB engine, or a Blender export to FBX, since Tripo's convert starts from its own unfixed task |

## 2. Live Blender (optional): for fixes you want to watch

The Blender Lab "MCP" add-on (Blender 5.1+) runs a local bridge inside Blender on `localhost:9876`. The add-on alone gives Claude no tools: a Blender MCP server must also be connected to the AI client (Claude's Blender connector, set up in the Claude app). Check what this session has before planning: if no Blender tools are listed, use level 1 and tell the user.

Prerequisites if it doesn't respond: Blender is open; Preferences → System → Allow Online Access is on (the add-on refuses to start otherwise); Preferences → Add-ons → MCP shows "Server is running" (Start it there if not). Don't install a second, community Blender MCP add-on alongside it: they use the same port.

With live tools, for each fix (only with the user's OK, one at a time):

1. Import the model, report the same numbers as level 1, and show a viewport screenshot.
2. Origin to the feet, apply transforms, rotate to the engine's forward axis.
3. Delete loose floating pieces, recalculate normals.
4. Export back to the same path in the engine's format, with animations included.

Record what was changed in the asset's `notes` in `manifest.json`, so the next asset can get the same fix up front (for example via `export.convert` settings).
