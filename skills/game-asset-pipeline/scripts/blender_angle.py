"""Renders a model the way a game camera sees it (free, background Blender, read-only).

Tripo's previews only show the front, but most games look down on their props and creatures,
so the tops (lids, bowls, open mouths, coals) only show up from above. This renders three views:
front from `elevation` degrees above, the same from the side, and straight down.

Usage: blender --background --factory-startup --python blender_angle.py -- in.glb out.png [elevation_deg] [vc]
  vc: colour the mesh from its vertex colours instead of its textures (for simplified exports).
"""
import math
import sys

import bpy
import mathutils

argv = sys.argv[sys.argv.index("--") + 1:]
src, out = argv[0], argv[1]
elevation = float(argv[2]) if len(argv) > 2 else 45.0
vertex_colours = len(argv) > 3 and argv[3] == "vc"

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if vertex_colours:
    for o in objs:
        if not o.data.color_attributes:
            continue
        mat = bpy.data.materials.new("vc")
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = nt.nodes["Principled BSDF"]
        node = nt.nodes.new("ShaderNodeVertexColor")
        node.layer_name = o.data.color_attributes[0].name
        nt.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
        o.data.materials.clear()
        o.data.materials.append(mat)
        for p in o.data.polygons:
            p.use_smooth = False

pts = [o.matrix_world @ mathutils.Vector(c) for o in objs for c in o.bound_box]
lo = mathutils.Vector([min(p[i] for p in pts) for i in range(3)])
hi = mathutils.Vector([max(p[i] for p in pts) for i in range(3)])
ctr = (lo + hi) / 2
size = max(hi - lo)

scene = bpy.context.scene
engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"
scene.render.resolution_x = scene.render.resolution_y = 512
world = bpy.data.worlds.new("w")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.75, 0.68, 0.55, 1)
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
scene.collection.objects.link(sun)
sun.data.energy = 3
sun.rotation_euler = (math.radians(40), 0, math.radians(30))
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
scene.collection.objects.link(cam)
cam.data.type = "ORTHO"
cam.data.ortho_scale = size * 1.6
scene.camera = cam

base = out[:-4] if out.lower().endswith(".png") else out
d = 5 * size
for name, yaw, elev in (("front", 0, elevation), ("side", 90, elevation), ("top", 0, 89.9)):
    e, y = math.radians(elev), math.radians(yaw)
    # Blender is Z-up; glTF's front (-Z) imports as +Y, so "front" looks from +Y toward the model.
    cam.location = ctr + mathutils.Vector((d * math.cos(e) * math.sin(y), d * math.cos(e) * math.cos(y), d * math.sin(e)))
    cam.rotation_euler = (ctr - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = f"{base}-{name}.png"
    bpy.ops.render.render(write_still=True)
