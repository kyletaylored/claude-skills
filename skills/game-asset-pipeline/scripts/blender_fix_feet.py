"""Correct the foot angle of retargeted animations, run inside Blender in background mode.

    blender --background --factory-startup --python blender_fix_feet.py -- <in.glb> <out.glb> <report.json> [--measure-only]

Tripo's preset animations come from a skeleton with realistic feet. On characters with big or
chunky feet the planted foot ends up tilted (usually toes up). For each foot and each clip this
measures the foot's pitch while it is planted (lowest in the clip) and compares it with the rest
pose, where the generated model stands flat. It then rotates the foot bone by the difference on
every frame, so the planted foot matches the rest pose, and exports a new GLB. The input file is
never modified.
"""

import json
import math
import statistics
import sys
import traceback
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

UP = Vector((0, 0, 1))
MIN_FIX_DEG = 3.0       # smaller offsets are left alone
PLANTED_BAND = 0.01     # a foot counts as planted within 1% of the model height of its lowest point


def args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    measure = "--measure-only" in argv
    argv = [a for a in argv if a != "--measure-only"]
    if len(argv) != 3:
        raise SystemExit("usage: blender --background --python blender_fix_feet.py -- <in.glb> <out.glb> <report.json> [--measure-only]")
    return Path(argv[0]), Path(argv[1]), Path(argv[2]), measure


def feet_of(arm):
    """Pairs of (foot bone, tip point getter) for each foot. Tip is the toe bone's tail if there is one."""
    pairs = []
    for b in arm.data.bones:
        n = b.name.lower()
        if "foot" not in n or "ik" in n or "pole" in n:
            continue
        toe = next((c.name for c in b.children if "toe" in c.name.lower()), None)
        pairs.append((b.name, toe))
    return pairs


def tip(arm, foot, toe):
    return (arm.pose.bones[toe].tail if toe else arm.pose.bones[foot].tail).copy()


def pitch(head, end):
    d = end - head
    return math.degrees(math.atan2(d.z, math.hypot(d.x, d.y)))


def rest_pose(arm):
    if arm.animation_data:
        arm.animation_data.action = None
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def main():
    src, out, report_path, measure_only = args()
    report = {"file": str(src), "ok": True, "fixed": False, "clips": {}}
    try:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=str(src))
        arm = next((o for o in bpy.context.scene.objects if o.type == "ARMATURE"), None)
        if not arm:
            raise RuntimeError("no skeleton in file")
        feet = feet_of(arm)
        if not feet:
            raise RuntimeError("no bones named like 'foot'")
        report["feet"] = [f for f, _ in feet]
        arm.animation_data_create()
        actions = list(bpy.data.actions)

        rest_pose(arm)
        height = max((arm.matrix_world @ arm.pose.bones[b.name].head).z for b in arm.data.bones) or 1.0
        rest = {f: pitch(arm.pose.bones[f].head, tip(arm, f, t)) for f, t in feet}
        report["rest_pitch_deg"] = {f: round(v, 1) for f, v in rest.items()}

        plans = {}
        for act in actions:
            arm.animation_data.action = act
            s, e = (int(round(x)) for x in act.frame_range)
            samples = {f: [] for f, _ in feet}
            for fr in range(s, e + 1):
                bpy.context.scene.frame_set(fr)
                for f, t in feet:
                    h = arm.pose.bones[f].head
                    samples[f].append((h.z, pitch(h, tip(arm, f, t))))
            clip = {}
            for f, rows in samples.items():
                low = min(z for z, _ in rows)
                planted = [p for z, p in rows if z <= low + PLANTED_BAND * height]
                med = statistics.median(planted)
                delta = rest[f] - med
                clip[f] = {"planted_pitch_deg": round(med, 1), "offset_deg": round(delta, 1),
                           "fix": abs(delta) >= MIN_FIX_DEG}
            report["clips"][act.name] = clip
            plans[act.name] = (act, s, e, {f: c["offset_deg"] for f, c in clip.items() if c["fix"]})

        if measure_only or not any(p[3] for p in plans.values()):
            return

        tips = dict(feet)
        for name, (act, s, e, offsets) in plans.items():
            if not offsets:
                continue
            arm.animation_data.action = act
            # Pass 1: work out the corrected rotation on every frame from the untouched clip.
            new_rot = {f: [] for f in offsets}
            for fr in range(s, e + 1):
                bpy.context.scene.frame_set(fr)
                for f, delta in offsets.items():
                    pb = arm.pose.bones[f]
                    head = pb.head.copy()
                    d = tip(arm, f, tips[f]) - head
                    flat = Vector((d.x, d.y, 0))
                    if flat.length < 1e-6:
                        new_rot[f].append(pb.rotation_quaternion.copy())
                        continue
                    target = math.radians(pitch(head, head + d) + delta)
                    want = flat.normalized() * math.cos(target) + UP * math.sin(target)
                    q = d.normalized().rotation_difference(want)
                    pb.matrix = Matrix.Translation(head) @ q.to_matrix().to_4x4() @ Matrix.Translation(-head) @ pb.matrix
                    rot = pb.rotation_quaternion.copy()
                    if new_rot[f]:
                        rot.make_compatible(new_rot[f][-1])
                    new_rot[f].append(rot)
            # Pass 2: key every frame, so the original keys in between can't pull the foot back.
            for f, rots in new_rot.items():
                pb = arm.pose.bones[f]
                pb.rotation_mode = "QUATERNION"
                for i, rot in enumerate(rots):
                    pb.rotation_quaternion = rot
                    pb.keyframe_insert("rotation_quaternion", frame=s + i)

        # Verify on the edited clips before export.
        for name, (act, s, e, offsets) in plans.items():
            if not offsets:
                continue
            arm.animation_data.action = act
            for f in offsets:
                rows = []
                for fr in range(s, e + 1):
                    bpy.context.scene.frame_set(fr)
                    h = arm.pose.bones[f].head
                    rows.append((h.z, pitch(h, tip(arm, f, tips[f]))))
                low = min(z for z, _ in rows)
                after = statistics.median(p for z, p in rows if z <= low + PLANTED_BAND * height)
                report["clips"][name][f]["after_deg"] = round(after, 1)

        arm.animation_data.action = actions[0] if actions else None
        out.parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.export_scene.gltf(filepath=str(out), export_format="GLB", export_animations=True,
                                  export_animation_mode="ACTIONS", export_apply=False)
        report["fixed"] = True
        report["output"] = str(out)
    except BaseException as exc:  # noqa: BLE001 - always write a report
        report.update(ok=False, error=f"{type(exc).__name__}: {exc}", trace=traceback.format_exc())
    finally:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")


main()
