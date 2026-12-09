# Tripo reference for this pipeline

Checked against tripo-cli 0.11.5 on 2026-12-04. The CLI bundles current docs: `tripo docs --topic commands/make` (also `commands/generate`, `commands/process`, `commands/batch`, `common-errors`, `examples/animation`). Read those when something here looks out of date.

The CLI also ships Tripo's own agent skill inside its npm package (`node_modules/tripo-cli/skill/SKILL.md`, the same text `tripo docs` prints). This pipeline is the gated layer on top of it: don't run that skill's commands directly for pipeline assets, or the manifest loses track of them.

## Models (checked against tripo-cli 0.11.5 on 2026-12-09)

| Alias | Wire value | Notes |
|---|---|---|
| `tripo-v3.1` | `v3.1-20260211` | H3.1. The draft and standard tiers. The only model with `smart_low_poly`, `generate_parts`, `geometry_quality` |
| `tripo-p2` | `P2-20260801` | P2, the CLI default when `--model` is omitted (so always pass it). 100–130 credits for any input, no add-ons |
| `tripo-p1` | `P1-20260311` | Lower-cost low-poly, face_limit 50–20,000. No published price, so plans can't estimate it. Worth a pilot for draft props |
| `tripo-v3.0` | `v3.0-20250812` | Legacy. `v2.5` is retired and rejected |

## Seeds (reproducible runs)

The pipeline sends a fixed `model_seed` and `texture_seed` per asset and attempt (`fixed_seeds` in `pipeline.json`, on unless set to `false`) and records them under the model stage in the manifest. A redo is a new attempt, so it gets new seeds. To repeat a result exactly, copy the recorded seeds into the asset's `tripo_params`. Tripo doesn't record random seeds anywhere, so without this a good result can't be reproduced.

Colors wrong but shape right? Re-texture instead of regenerating: `tripo model texture <task> --texture-quality detailed` (10–30 credits) is cheaper than a new model (30–55) and keeps the approved geometry.

Other generation options:
- `texture=false`: bare geometry, saves the texture credits. For prints, or to re-texture later.
- `export_uv=false`: smaller and faster; UVs are made at the texture stage instead.
- `compress=geometry`: meshopt at generation. Leave it off: `optimize` does it after QA, and Blender may not read meshopt.
- `negative_prompt`: text-to-model only, so this pipeline doesn't use it.

## Tiers

Defined in `art-pipeline/pipeline.json` → `tiers`; edit per project.

| Tier | Generation | Input | Generation cost (list price) | Use for |
|---|---|---|---|---|
| `draft` | H3.1, standard texture | 1 prep image | ~30 credits | Horde enemies, background props, pilots |
| `standard` | H3.1, detailed texture, `smart_low_poly` | 1 prep image | ~50 credits | Most assets |
| `hero` | P2, detailed texture | 4 views (image-to-multiview) | ~120 credits + the 4-view image | Player characters, bosses |

The face limit comes from `face_limits[kind]` unless the asset sets `face_limit`. P2 accepts 48–50,000; `smart_low_poly` accepts 500–20,000.

## Costs

1 credit is about ¥0.07. Task creation freezes credits; failed and cancelled tasks are refunded.

| Step | Credits | Source |
|---|---|---|
| H3.1 image-to-model | 20–50 by texture tier (+20 `geometry_quality=detailed`, +10 `smart_low_poly`, +5 quad) | CLI model table |
| P2 any input | 100–130 by texture tier | CLI model table |
| Re-texture (`model texture`) | fast/standard 10, detailed 20, extreme 30 | CLI docs, list price 2026-11 |
| Decimate | v1.0 10, v2.0 30, v3.0 35–40 | CLI docs |
| UV unwrap | 20 | CLI docs |
| Rig | not estimated (API example shows 25) | measure on the pilot |
| Retarget | per animation, not estimated (API example shows 10 each) | measure on the pilot |
| Convert | small; "complex convert" (face limit, texture size, pivot, scale...) costs more | measure |
| Image-to-image, image-to-multiview | not estimated | measure on the pilot |

A rough budget for a rigged `draft` character with 2 animations: generation 30 + prep image + rig + 2 animations. Measure the pilot before quoting batch totals.

## Commands the script runs

```text
prep:   tripo generate image-to-image <concept.png> --prompt "..." [-p template=t_pose] -o ... --name <id>-prep
        tripo generate image-to-multiview <prep image> -o ... --name <id>-views          (hero only)
model:  tripo make <prep image> --model <tier model> -p texture_quality=... -p face_limit=N -o ... --name <id>-model
        tripo make front.png left.png back.png right.png ...                            (hero, 4 views)
rig:    tripo make <model task> --then "rig-check,rig:out_format=glb[,rig_type=X][,spec=Y]" --name <id>-rig
        tripo anim retarget <rig task> --animation preset:idle preset:walk --out-format glb --animate-in-place
export: tripo model convert <task> --format FBX [options]                                (only when needed)
```

Every paid command is first planned: `tripo make ... --dry-run --json` validates offline and gives `generation_credits_estimate` (generation only; chain steps are never estimated, `null` never means free).

## Rules that bite

- Default generation model is P2 (100–130 credits) even with `--for` presets. Always pass `--model` explicitly; the tiers do.
- PBR is off by default. Only add `-p pbr=true` if the user asks for it.
- Don't set `export_orientation` at generation: rig, texture and convert ignore it and produce a wrongly turned model while reporting success. Set it only on the final convert.
- `quad=true` forces FBX. Not for GLB engines.
- Retarget needs a rig task id, takes at most 5 animations, and the preset family must match the skeleton (biped presets need rig v3.0; quadrupeds use `preset:quadruped:walk`). Avian and `others` have no presets.
- Rig body type: let the rig check decide (`rig: auto`) unless you know it. Quadrupeds rig with v2.5, everything else v3.0, automatically.
- Outputs and task ids expire after 7 days.
- Exit codes: 3 auth, 4 credits (stop), 5 content policy, 6 task failed (refunded), 7 network (may be billed, check before re-running), 9 rate limit.

## Built-in presets (`--for`)

The pipeline doesn't use them directly because they all generate with P2, but they show sensible processing settings:

| Preset | Generation | Chain | Output |
|---|---|---|---|
| `game-mobile` | P2, standard texture, face_limit 15000 | convert FBX, 2K texture | FBX |
| `game-pc` | P2, detailed texture | convert FBX | FBX |
| `anim` | P2, texture | rig-check, rig, retarget idle + walk | GLB |
| `toy` | P2, face_limit 20000 | none | GLB |
| `film`, `print`, `ar-web` | not for games | | |

To try one on a single asset: `tripo make <prep image> --for anim --model tripo-v3.1 --dry-run --json` (keeps the preset's chain, overrides the expensive model).

## Other tools worth knowing

- `tripo view <task|@name|file.glb>`: local 3D viewer in the browser. The user's main review tool for stages 5 and 6.
- `tripo mesh decimate <task> --face-limit N`: lower-poly version with textures baked on, for LODs.
- `tripo model texture <task> --texture-quality detailed`: re-texture without regenerating geometry, if only the colors are off.
- `tripo generate edit-multiview <views task> -p 'prompts=[{"view":"back","prompt":"..."}]'`: fix one view of a hero's 4-view set before modeling.
- `tripo usage`, `tripo balance`, `tripo history`.
