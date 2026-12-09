---
name: game-asset-pipeline
description: End-to-end 3D game asset pipeline with a user approval gate at every step - art direction (art bible), asset manifest, Gemini concept sheets, Tripo model-ready images, Tripo image-to-3D, Tripo rigging and animation, engine export, automatic Blender QA. Use when the user wants to design, generate, rig or import characters, creatures, props or weapons for any game project, continue an asset batch, or asks about the art pipeline, model sheets or Tripo for a game.
---

# Game Asset Pipeline

Takes a game from "I have an idea" to rigged, animated models in the engine, for someone who is not an artist. You do the art direction legwork, the user makes every decision. Works in any game project: each project keeps its own files in `art-pipeline/`; this skill holds the process and the script.

```
0 setup → 1 art bible → 2 manifest → 3 concept → 4 prep → 5 model → 6 rig → 7 export
             gate          gate        gate       gate      gate      gate     gate
```

## Non-negotiable rules

1. **Gate every stage.** Nothing moves to the next stage until the user approves it, per asset. Record each decision with `approve` / `reject --note`. Never approve on the user's behalf.
2. **Plan, then spend.** Every paid command prints a plan when run without `--confirm`. Show the user the plan (assets, models, estimated credits, balance) and wait for a clear yes before re-running with `--confirm`. A yes covers that plan only.
3. **Pilot first.** Before any batch, take one or two assets through every stage. Batch only after the pilot shows the style survives each step and reveals real credit costs.
4. **Cheapest tier that passes.** Default tier `draft`; raise an asset's tier only when its review shows a real problem a higher tier fixes. See `references/tripo.md` for what each tier changes.
5. **Never re-roll silently.** No `tripo redo`, no automatic retries after a paid failure, no swapping models. Rejecting and regenerating is the user's call.
6. **Do your own QA first.** Look at every generated image (Read the PNG) and check it against the art bible's acceptance checklist before showing it. Tell the user what you think passes or fails and why, then let them decide.
7. **Look from the game's camera, not only Tripo's.** Tripo's previews show the front. Before every model and export gate, run the checks in `references/stages.md` (`angle` for models; for code-only engines, the preview check in `references/engines.md`) and Read what they produce. "Decoded OK" and "QA passed" are not the same as "looks right".
8. Set `TRIPO_CLIENT_APP` to your own host name (for example `claude`) in the environment of every command that runs Tripo, as Tripo's own skill asks.

## The script

All stage work goes through one script. Run it from the game project root:

```powershell
uv run ~/.claude/skills/game-asset-pipeline/scripts/pipeline.py <command>
```

| Command | Does |
|---|---|
| `init [--engine threejs\|godot\|unity\|unreal\|babylon\|other]` | Creates `art-pipeline/` (config, art bible, manifest). Detects the engine. |
| `doctor` | Checks the Gemini key, Tripo login and balance, art bible approval. |
| `status [--batch N]` | One row per asset, one column per stage. |
| `concept\|prep\|model\|rig\|export [--only ids] [--batch N] [--redo] [--confirm]` | Runs a stage for assets whose previous stage is approved. Plan only without `--confirm`. |
| `qa [--only ids] [--batch N] [--file path]` | Inspects models in background Blender (free, read-only): triangles vs budget, size, origin, bones, animation clips. |
| `angle [--only ids] [--batch N] [--stage model\|final]` | Blender (free): front and side from the game camera's height plus top-down, one sheet. Tripo's previews only show the front. |
| `studio-plan [--only ids] [--batch N]` / `studio-import model\|rig <id> --file x.glb` | Free: the Studio MCP route, which spends Studio plan credits instead of API credits. See `references/studio-mcp.md`. |
| `optimize [--only ids] [--batch N] [--file x.glb] [--confirm]` | Free, local: meshopt geometry + WebP/KTX2 textures + optional LODs on GLB exports, for web engines and kiosks. Keeps the original for `qa`. |
| `skip-prep <ids>` | Free: models straight from an approved concept that is already one clean view (unrigged assets only). |
| `fix-feet [--only ids] [--batch N] [--measure]` | Blender (free): levels planted feet that Tripo's animations tilt, in a new GLB that export and qa then use. |
| `review <stage> [--only ids]` | Contact sheet PNG of results waiting for review, plus `tripo view` commands for 3D. |
| `approve <stage> <ids...> [--note]` / `reject <stage> <id> --note "why"` | Records the gate decision. Rejecting resets later stages. |
| `adopt <old-manifest.json> [--base dir]` | Imports existing concept images (e.g. from an older batch script) as finished concept stages. |

Project files: `art-pipeline/pipeline.json` (style, tiers, budgets, engine export), `art-pipeline/art-bible.md`, `art-pipeline/manifest.json` (assets and every stage's result, task ids and credits), `art-pipeline/assets/<id>/` (all outputs), `art-pipeline/review/` (contact sheets).

## Stages

Read `references/stages.md` for the full procedure, review checklist and failure fixes of each stage. In short:

**0. Setup.** `init`, then `doctor`. Fix what fails: Tripo login (`tripo login --region <ask the user>`), `GEMINI_API_KEY` in the project's `.env`, `uv`. If the project already has concept art, use `adopt`.

**1. Art bible (ideation).** Interview the user with `references/art-direction.md`, propose 2 or 3 named style directions in words, and fill `art-bible.md`. Copy its prompt fields into `pipeline.json` (`concept.style`, `concept.style_lock`). Gate: user approves, set `Status: approved`.

**2. Manifest.** Draft the asset list from the game's design docs and code: id, name, kind, batch, tier, rig, animations, description, palette. Show it as a table with a rough credit range (`references/tripo.md` § Costs). Gate: user approves the list.

**3. Concept sheets (Gemini).** Multi-view model sheets for design approval. Gate per asset, against the acceptance checklist.

**4. Prep (Tripo images).** Turns an approved sheet into clean model input: one view, one subject, no text or swatches, held items removed, T-pose for anything that will be rigged. Hero tier also gets a 4-view set. Gate per asset. If the concept already is a clean single view of an unrigged asset, offer `skip-prep` instead.

**5. Model (Tripo 3D).** Image to textured 3D at the asset's tier and face limit. The plan shows Tripo's estimate per asset and the balance. Run `qa` and `angle` before the gate, and show the `angle` sheet. Gate: user spins it in `tripo view <task_id>`.

Stages 5 and 6 can run through the Tripo Studio MCP instead of the CLI, to spend Studio plan credits: follow `references/studio-mcp.md`. The same gates and the plan-then-spend rule apply.

**6. Rig and animate (Tripo).** Only for `rig` other than `none`: rig check, rig, up to 5 preset animations. Run `qa` and `fix-feet --measure` before the gate. Gate: user watches the animations in `tripo view`.

**7. Export.** Copies (or converts, for FBX engines) into the engine's asset folder, then `qa` on the final file. Web engines then run `optimize` (free) before the gate. Live Blender fixes are optional (`references/blender-qa.md`). Integration notes per engine in `references/engines.md`; for code-only engines, its preview check is required. Gate: user has seen it working in the game.

## When to stop and ask

Running the stages, reviewing images and exporting are routine. Stop and tell the user what you found, with your evidence (sheets, screenshots, numbers), instead of working around it, when:

- A check fails and the documented fix (more triangles, redo with a sharper prompt, a higher tier) doesn't solve it, or the same step fails twice.
- The fix would mean changing the project's converter, loader or game code, or this skill's scripts.
- An asset needs parts rebuilt in code (eyes, glows, flames), or game code to wire it in.
- The result contradicts the brief or art bible and the brief's own rule doesn't settle it (overriding a guide budget to stay readable is settled; changing a design is not).
- Anything would spend credits beyond the plan the user said yes to.

Say what you would try next and what it would cost, so the user can decide, or move the work to a more capable model.

## Talking to the user

They are not an artist. Explain each gate in plain words: what they are looking at, what "good" means here, what the options cost. Offer a concrete recommendation with each decision. Show images (contact sheets) rather than describing them. Keep a running total of credits spent per batch (`status` shows it).
