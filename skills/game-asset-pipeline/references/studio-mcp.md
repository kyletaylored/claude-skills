# Studio MCP route

An alternative for the model stage (and rigging) that spends the user's **Tripo Studio plan credits** through the `tripo` MCP server instead of API credits through the CLI. Concept, prep, QA, review gates and export are unchanged. Prep still uses the CLI (API credits); `skip-prep` is free.

Ask which route to use when the user hasn't said. The two balances are separate. Load the `tripo-studio-mcp` skill too: its tool schemas and recovery rules are the contract, and they win over this file.

## Model stage

1. `studio-plan [--only ids] [--batch N]` prints, per asset, the tool, input files, arguments, idempotency key and estimated Studio credits.
2. Show the user the plan and wait for a clear yes. The estimate is a reference figure, and the MCP does not report the balance, so ask the user to check Studio if it matters.
3. For each input file: `tripo_create_image_upload_grant` (real MIME type and byte size), PUT the bytes with the returned headers, and use the grant's `object_key` as `image_key` (or the view field for multiview).
4. Call the planned tool once with the planned arguments and idempotency key. On an uncertain result, recover that task; never resubmit under a new key.
5. Poll `tripo_get_model_task`, then `tripo_get_model_asset` for the preview image.
6. `tripo_export_model` as GLB, and again in the engine format if it is not GLB (FBX for Unity: `fbx_preset: blender`, `texture_packaging: embedded` when the schema offers them). Download each `download_url` with curl into a temporary folder. Keep signed URLs out of replies and files.
7. `studio-import model <id> --file model.glb [--engine-file model.fbx] [--preview preview.png] --task-id ... --model-id ... [--credits N]`. Pass `--credits` only with a figure you have evidence for.
8. `qa`, `angle`, then the usual model gate. The user can spin it in Studio or with `tripo view <file>`.

If the GLB is meshopt-compressed, `studio-import` refuses it and prints the decode command.

## Rig stage

The CLI cannot rig a Studio model, so `rig` skips it. After the model is approved: rig and retarget with the MCP on `studio_model_id` (in `manifest.json`), export GLB and engine format with the retarget task ids in `animations`, then `studio-import rig <id> --file ... --engine-file ... --animations idle walk ...`. Run `qa` and `fix-feet --measure` as usual. Tell the user the cost first (reference: rig 20, each retarget 10).

## Differences from the CLI route

- `smart_low_poly` (standard tier) has no equivalent at generation; only the face limit applies. `studio-plan` lists it under `dropped_params`.
- Export copies the `--engine-file` instead of running `tripo model convert`, so `export.convert` settings do not apply.
- A `fix-feet` result is a GLB; export it to FBX in Blender, as with CLI assets.
