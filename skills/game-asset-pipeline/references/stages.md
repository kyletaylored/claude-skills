# Stage procedures

Commands below are `pipeline.py <cmd>` run with `uv run ~/.claude/skills/game-asset-pipeline/scripts/pipeline.py`.

## 0. Setup

1. From the game project root: `init`. Check the detected engine is right (`--engine` to override, `--force` to rewrite the config).
2. `doctor`. Fix in order:
   - Tripo not logged in: ask the user which site their account is on (international developers.tripo3d.ai = `ov`, China mainland developers.tripo3d.com = `cn`; never guess), run `tripo login --region <ov|cn>` in the background, relay the URL and code, wait for them to authorize. Never ask for an API key in chat.
   - No Blender: `qa` is skipped until it's installed (or `BLENDER_PATH` is set). Everything else works.
   - No `GEMINI_API_KEY`: the user adds it to the project's `.env` themselves (get one at aistudio.google.com). Check `.env` is in `.gitignore`.
3. Existing concept art from an earlier tool: `adopt <manifest.json> --base <folder its paths are relative to>`, then fix `kind`, `tier`, `rig` per asset in `manifest.json`.

## 1. Art bible

Goal: a short, specific document every later prompt and review is checked against.

1. Read what exists: design docs, README, existing art, the game's code (camera distance, scale, lighting).
2. Interview the user with `art-direction.md`. Ask a few questions at a time, offer concrete choices rather than open questions.
3. Write 2 or 3 named style directions in words (for example "Painted vinyl toys", "Low-poly papercraft"), each with references, shape language, palette and what it costs to produce. Recommend one.
4. Optional, cheap: one or two style probe sheets. Add a temporary asset (`batch: 0`, tier `draft`, rig `none`), run `concept --only <id>`, compare. Delete the probe after.
5. Fill `art-bible.md` for the chosen direction, including the technical budget table, then copy the prompt fields into `pipeline.json`: `concept.style` (positive style words), `concept.style_lock` (avoid list), `face_limits`, and per-kind `concept.templates` if the defaults don't suit.

**Gate:** user approves; set `Status: approved` at the top of `art-bible.md`.

## 2. Manifest

1. Collect every asset the game needs. Fields per asset:
   - `id` (snake_case, used for file names), `name`, `kind` (`character`, `creature`, `boss`, `prop`, `weapon`, `environment`).
   - `batch`: 1 is the pilot (one or two representative assets), then group by dependency: base bodies before variants that use them as `concept.ref_images`.
   - `tier`: `draft`, `standard` or `hero` (see `tripo.md`). Default `draft`; `hero` only for the few assets the player stares at.
   - `rig`: `none` for static things; `biped`, `quadruped` etc. when known; `auto` to let Tripo's rig check decide.
   - `animations`: up to 5 Tripo presets the game will actually play. Leave out to use the config defaults; `[]` for rig only.
   - `description` and `palette` (with hex codes) feed the prompt template. For full control write `concept.prompt` instead.
   - Optional: `face_limit`, `tripo_params`, `prep_prompt`, `animate_in_place`, `export_subdir`.
2. Weapons and other held items are separate `weapon`/`prop` assets attached to the hand bone in the engine. A sword fused into a hand breaks rigging and can't be swapped.
3. Show the user the manifest as a table with an estimated credit range per batch (`tripo.md` § Costs).

**Gate:** user approves the asset list, tiers and rig choices.

## 3. Concept sheets (Gemini)

1. `concept --batch 1` prints the plan; on the user's yes, add `--confirm`.
2. Read each `art-pipeline/assets/<id>/concept.png` yourself. Check against the art bible checklist, plus:
   - Views agree with each other (same colors, same parts, left/right consistent).
   - Nothing that 3D generation struggles with: thin dangling parts, long cloth or hair, transparent or glowing volumes, text.
3. `review concept` builds a contact sheet. Show it, give your verdict per asset.
4. User decides: `approve concept <ids>` or `reject concept <id> --note "..."`. For a rejection, edit the asset's `description`/`palette` or `concept.prompt` with the user's feedback, then `concept --only <id> --redo --confirm`.

## 4. Prep: model-ready images (Tripo)

Why: concept sheets are for people. Image-to-3D wants one view of one subject on a plain background, and rigging wants a T-pose with empty hands.

**Skip it when the concept already is that.** Props and other unrigged assets whose concept is a single object, whole, on a plain background, with no text, swatches or extra views, can go straight to the model stage. Offer the user the choice (it saves about 5 credits per asset, and avoids Tripo changing an approved design), and on their yes run `skip-prep <ids>`. Never for an asset that will be rigged unless the concept is already a clean T-pose.

1. `prep --batch N` prints the Tripo commands (image-to-image with `template=t_pose` for rigged assets; plus image-to-multiview for `hero` tier).
2. After the user's yes, `--confirm`. The first run shows the real image credit cost; the script records it and uses the average in later plans.
3. Read each `prep` image. It must show: the same design as the approved sheet, a single subject, whole body or object, plain background, no text or swatches, hands empty, T-pose if rigged, limbs separated from the body.
4. `review prep`, then approve or reject. If the image drifts from the design, write a sharper `prep_prompt` on the asset and redo.

## 5. Model (Tripo 3D)

1. `model --batch N` runs a dry run per asset and prints Tripo's estimate, the total and the balance. It stops if the balance is short.
2. After the user's yes, `--confirm`. `tripo make` blocks until files are downloaded; let it run (several minutes per asset is normal).
3. Look at each `preview.png`, then run `angle --batch N` and Read the sheet it prints. Tripo's previews only show the front; `angle` renders front and side from the game camera's height (`review.camera_elevation_deg`) and straight down, which is how most games see props and creatures. Show the user both sheets. Then the user can spin it: `tripo view <task_id>` (from `review model`). Check:
   - From above: lids, bowls, openings, tops of heads; nothing filled in, missing or merged.
   - Silhouette and proportions match the concept; nothing missing or merged (fingers, ears, horns).
   - Texture colors match the palette; no baked-in shadows or text.
   - The back is sensible (single-image input guesses it).
   - Polycount fits the budget: run `qa --batch N` and explain any WARN before the user decides.
4. Fixes, cheapest first: better prep image (back to stage 4) → `tier: standard` (detailed textures, smart low-poly) → `tier: hero` (4-view input, P2). Reject with a note, change the field, `model --only <id> --redo`.

## 6. Rig and animate (Tripo)

Only assets with `rig` other than `none`.

1. `rig --batch N` prints: rig check + rig in one chain, then retarget of the animations. Tripo does not estimate these; quote the observed average once one has run.
2. After yes, `--confirm`. If the rig check says "not riggable", the asset is marked failed: usually the prep image wasn't a clean T-pose. Go back to stage 4, or set `rig: none`.
3. Run `qa --batch N`: it confirms a skeleton is present and every retargeted clip made it into the file. Then `fix-feet --batch N --measure`: Tripo's preset animations are made for realistic feet, so big or chunky feet often plant tilted toes-up (the pilot skeleton was off by about 15°). If any foot shows "tilted", tell the user, and on their OK run `fix-feet` without `--measure`. It's free, keeps Tripo's file, and writes `assets/<id>/fixed/model.glb`, which export and qa use from then on.
4. User watches each animation in `tripo view <task_id>`. Check: no stretching or tearing at joints, feet on the ground, weapon hand and head follow correctly.
5. Approve or reject. Animations play in place by default (`animate_in_place`), which is what game code that moves characters wants.

Skeleton choice: `rig.spec` in `pipeline.json` (`tripo`, `mixamo`, `unity`, `unreal`, `actorcore`, `vrm`; biped only). See `engines.md`.

## 7. Export

1. `export --batch N`. A GLB engine copies the file for free; an FBX engine or any `export.convert` option runs Tripo's convert (paid, plan first). For a code-only engine, follow "Checking a code-model export" in `engines.md` before going further: that check is not optional.
2. `qa --batch N` on the exported files (origin at the feet, size, clips). Live Blender fixes are optional, see `blender-qa.md`.
3. Load it in the game (`engines.md` has per-engine notes). The user checks scale against the other assets, facing direction, and that animations play.
4. Web engines (three.js, Babylon, Godot web, arcade kiosks): `optimize --batch N` prints the plan, `--confirm` rewrites each exported GLB with meshopt geometry and WebP textures capped at `export.optimize.texture_size` (KTX2 if KTX-Software is installed and `textures: "ktx2"`), plus LODs for each ratio in `lods`. It's free and keeps the original as `assets/<id>/export/<id>.unoptimized.glb`, which `qa` keeps reading. The game's GLTFLoader needs `setMeshoptDecoder(MeshoptDecoder)` (and a KTX2Loader for KTX2). Check the optimized model in the game looks the same, and report sizes against `max_kb`.
5. `approve export <ids>`. The asset is done.

## Recovering from failures

- Each failure is in `manifest.json` under the stage, with `error`, `exit_code` and Tripo's `suggestion`.
- Exit 4 (credits): stop everything, tell the user, `tripo topup`.
- Exit 6 (task failed): credits are refunded. Re-running the stage for that asset is a new paid task, so ask first.
- Exit 7 (network) or an interrupted run: the task may exist and be billed. Every pipeline task is named `<id>-<stage>`, so `tripo history` finds it; download with `tripo task get @<id>-<stage> --download` (or the task id) rather than re-running, and tell the user before anything else is paid for.
- Tripo outputs expire after 7 days. Downstream stages use task ids, so finish an asset's stages within a week, or the model must be re-imported (`tripo model import <file>`).
