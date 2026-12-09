# Engine export notes

`init` picks defaults from the engine it detects. Change them in `art-pipeline/pipeline.json` → `export` and `rig`.

| Engine | Format | `rig.spec` | Notes |
|---|---|---|---|
| three.js / React Three Fiber / Babylon | GLB (copy, free) | `tripo` | Load with `GLTFLoader` / drei `useGLTF`; clips via `useAnimations`. Put files in Vite's `publicDir` (check `root` in `vite.config`: with `root: 'dev'` it is `dev/public`), or import with `?url`. Clone rigged models with `SkeletonUtils.clone`, not `scene.clone()`. Tripo GLBs face +Z, feet at the origin after rigging, about 1 m tall: scale to the game's size, and add a half turn if the game's models face -Z. |
| Godot 4 | GLB (copy, free) | `tripo` | Drop into the project; Godot imports GLB natively with animations. |
| Unity | FBX (Tripo convert) | `unity` | Set the rig to Humanoid in the import settings so Unity animations retarget. |
| Unreal | FBX (Tripo convert) | `unreal` | Matches the UE Mannequin skeleton for retargeting. |
| Mixamo animations wanted | FBX, `export.convert.fbx_preset: "mixamo"` | `mixamo` | Lets the model use Mixamo's animation library. |

## Convert options (`export.convert`)

Keys map to `tripo model convert` flags: `texture_size`, `texture_format`, `face_limit`, `quad`, `fbx_preset`, `export_orientation`, `scale_factor`, `pivot_to_center_bottom`, `export_vertex_colors`. Any of them makes the export a paid "complex convert", so add them only to fix a measured problem.

- **Pivot**: `pivot_to_center_bottom: true` puts the origin at the feet, which most games want for placing characters on the ground. Check the pilot first; if it's already at the feet, leave it off.
- **Facing**: if models face the wrong way in the game, set `export_orientation` (`+x`, `-x`, `+y`, `-y`) here, never at generation. Or rotate once in code or Blender.
- **Scale**: Tripo normalizes size. Scale in the engine (one constant per kind) is cheaper than converting.

## Code-only engines (`export.code_model`)

Some hosts accept no model files at all, only source code (for example a game edited through a chat agent). If the project has a converter that turns a GLB into a source file, set `export.code_model` and `export` runs it instead of copying: free and local, one file per asset.

- `command`: argument list with placeholders `{src}` (model file), `{dest}`, `{NAME}` (id upper-cased, or the asset's `export_name`), `{Pascal}`, `{id}`, `{triangles}`.
- `dir` and `file` (for example `"model{Pascal}.ts"`) give where each file goes.
- `triangles`: per-kind budget with a `default`; an asset's `export_triangles` overrides it.
- `max_chars`: warns when a file is over the host's size limit. Find the highest triangle count that fits with a few free test conversions, and show the user screenshots before picking.

- `preview_url`: a page in the project that shows the exported files in the game's own shading, with `{files}` filled in by the comma-separated file names. `export` prints it.

### Checking a code-model export

"Decoded OK, checksums pass" only proves the data arrived. It says nothing about whether the model still looks right, and a too-low triangle count fails quietly: colour bands, trim and rims have no faces left to carry their colour, and the model turns into a smooth blob of one colour.

1. Open the printed `preview_url` (the project's dev server must be running) and screenshot it from the game camera. Compare each model with its approved model's `angle` sheet.
2. Every colour feature the user approved must still read: bands, hoops, trim, rims, lids, eyes. Scattered flecks where there were clear shapes count as lost.
3. If something is lost, raise the asset's `export_triangles` and run `export --only <id> --redo --confirm` (free) until it reads or the file reaches `max_chars`. Budgets in a design brief are a guide; looking right within `max_chars` wins. Say so in your report.
4. If it still doesn't read at `max_chars`, stop and tell the user. Don't change the converter or loader yourself (see SKILL.md, "When to stop and ask").
5. Show the user the screenshot, with file sizes, before they approve the export.

What doesn't survive: bones, animations (animate in code, so choose `rig: none` up front) and small texture details such as eyes, which blur into vertex colours. Rebuild those in code as children of the loaded model, placed at points measured on the full-detail GLB. The converter must keep local paths out of the file, since it ships with the game.

## Weapons and attachments

Weapons are separate assets. In the engine, attach them to the hand bone (three.js: `skeleton.getBoneByName(...)`, `bone.add(weapon)`; Godot: `BoneAttachment3D`; Unity/Unreal: sockets). Tripo's skeleton bone names depend on `rig.spec`; check them once in Blender or by logging the skeleton.

## Integration check

For the pilot, write or update a small viewer/test scene in the game that loads the exported file, plays each animation clip, and shows it next to an existing asset for scale. Have the user look at it before approving the export stage.
