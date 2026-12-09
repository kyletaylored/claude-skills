"""Read-only model inspection, run inside Blender in background mode.

    blender --background --factory-startup --python blender_qa.py -- <model file> <report.json>

Imports the model into an empty scene and writes a JSON report: triangle counts, size, origin,
materials and textures, skeleton and animation clips, and mesh problems. It never saves or
modifies the model file. pipeline.py `qa` runs it and checks the numbers against the budgets.
"""

import json
import sys
import traceback
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector


def args() -> tuple[Path, Path]:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 2:
        raise SystemExit("usage: blender --background --python blender_qa.py -- <model> <report.json>")
    return Path(argv[0]), Path(argv[1])


def import_model(path: Path) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ext = path.suffix.lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(path))
    elif ext == ".stl":
        bpy.ops.wm.stl_import(filepath=str(path))
    else:
        raise SystemExit(f"unsupported format: {ext}")


def mesh_report(obj: bpy.types.Object) -> dict:
    me = obj.data
    me.calc_loop_triangles()
    bm = bmesh.new()
    bm.from_mesh(me)
    # glTF/FBX split vertices along UV and normal seams; weld them (in this temporary copy only)
    # so seams don't count as holes or loose pieces.
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    bm.verts.index_update()
    # Count disconnected pieces (islands).
    seen, islands = set(), 0
    for v in bm.verts:
        if v.index in seen:
            continue
        islands += 1
        stack = [v]
        while stack:
            cur = stack.pop()
            if cur.index in seen:
                continue
            seen.add(cur.index)
            stack.extend(e.other_vert(cur) for e in cur.link_edges if e.other_vert(cur).index not in seen)
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    bm.free()
    return {
        "name": obj.name,
        "triangles": len(me.loop_triangles),
        "vertices": len(me.vertices),
        "islands": islands,
        "non_manifold_edges": non_manifold,
        "materials": [m.name for m in me.materials if m],
        "has_uv": bool(me.uv_layers),
        "skinned": any(md.type == "ARMATURE" for md in obj.modifiers) or obj.parent_type == "ARMATURE"
                   or (obj.parent is not None and obj.parent.type == "ARMATURE"),
    }


def main() -> None:
    model, out = args()
    report: dict = {"file": str(model), "ok": True}
    try:
        import_model(model)
        scene = bpy.context.scene
        objs = list(scene.objects)
        arms = [o for o in objs if o.type == "ARMATURE"]
        # Importers add helper meshes (e.g. glTF bone display shapes); they are not part of the model.
        shapes = {pb.custom_shape.name for a in arms for pb in a.pose.bones if pb.custom_shape}
        meshes = [o for o in objs if o.type == "MESH" and o.name not in shapes and not o.hide_get() and not o.hide_viewport]

        lo, hi = Vector((1e9, 1e9, 1e9)), Vector((-1e9, -1e9, -1e9))
        for o in meshes:
            for c in o.bound_box:
                w = o.matrix_world @ Vector(c)
                lo = Vector(map(min, lo, w))
                hi = Vector(map(max, hi, w))
        size = hi - lo if meshes else Vector((0, 0, 0))
        roots = [o for o in objs if o.parent is None]

        images = []
        for img in bpy.data.images:
            if img.size[0]:
                images.append({"name": img.name, "width": img.size[0], "height": img.size[1]})

        actions = []
        fps = scene.render.fps / scene.render.fps_base
        for act in bpy.data.actions:
            start, end = act.frame_range
            actions.append({"name": act.name, "frames": [round(start), round(end)],
                            "seconds": round((end - start) / fps, 2)})

        bones = []
        for a in arms:
            bones.extend(b.name for b in a.data.bones)

        report.update({
            "blender": bpy.app.version_string,
            "units": "meters, Z up (Blender converts glTF Y-up on import)",
            "objects": len(objs),
            "meshes": [mesh_report(o) for o in meshes],
            "triangles": 0,
            "size_m": {"x": round(size.x, 4), "y": round(size.y, 4), "z": round(size.z, 4)},
            "bounds_min": [round(v, 4) for v in lo] if meshes else None,
            "bounds_max": [round(v, 4) for v in hi] if meshes else None,
            "root_origins": [{"name": o.name, "location": [round(v, 4) for v in o.location]} for o in roots],
            "images": images,
            "armatures": [{"name": a.name, "bones": len(a.data.bones)} for a in arms],
            "bone_names": bones[:80],
            "actions": actions,
        })
        report["triangles"] = sum(m["triangles"] for m in report["meshes"])
        report["materials"] = sorted({n for m in report["meshes"] for n in m["materials"]})
        report["islands"] = sum(m["islands"] for m in report["meshes"])
        report["non_manifold_edges"] = sum(m["non_manifold_edges"] for m in report["meshes"])
        if meshes:
            report["feet_offset_m"] = round(lo.z, 4) + 0.0  # lowest point relative to the origin plane (+0.0 drops -0.0)
            report["center_offset_m"] = [round((lo.x + hi.x) / 2, 4) + 0.0, round((lo.y + hi.y) / 2, 4) + 0.0]
    except BaseException as exc:  # noqa: BLE001 - always write a report
        report.update(ok=False, error=f"{type(exc).__name__}: {exc}", trace=traceback.format_exc())
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")


main()
