"""Reads the scene for the AI, and captures the viewport. Runs on the main thread only."""
import base64
import os
import tempfile
import time

import bpy

from . import selection as picking
from . import state

r3 = lambda v: [round(float(x), 4) for x in v]


def brief(o):
    d = dict(name=o.name, type=o.type, location=r3(o.matrix_world.translation), dimensions=r3(o.dimensions))
    if o.parent:
        d["parent"] = o.parent.name
    if o.hide_render or not o.visible_get():
        d["hidden"] = True
    if o.type == 'LIGHT':
        d.update(light=o.data.type, power=round(o.data.energy, 3), color=r3(o.data.color))
    elif o.type == 'CAMERA':
        d.update(lens_mm=round(o.data.lens, 2))
    return d


def scene_info(name_contains="", kind="", collection="", limit=80):
    sc = bpy.context.scene
    objs = list(sc.objects)
    if collection:
        c = bpy.data.collections.get(collection)
        if c is None:
            raise ValueError("No collection named %r" % collection)
        objs = list(c.all_objects)
    objs = [o for o in objs if name_contains.lower() in o.name.lower() and (not kind or o.type == kind.upper())]
    kinds = {}
    for o in sc.objects:
        kinds[o.type] = kinds.get(o.type, 0) + 1

    def tree(c, depth=0):
        d = dict(name=c.name, objects=len(c.objects))
        if c.children and depth < 3:
            d["children"] = [tree(x, depth + 1) for x in c.children]
        return d
    limit = max(1, min(int(limit), 400))
    unit = sc.unit_settings
    return dict(file=os.path.basename(bpy.data.filepath) or "Untitled", scene=sc.name, mode=bpy.context.mode, units=dict(system=unit.system, scale=round(unit.scale_length, 5)),
                frame=dict(current=sc.frame_current, start=sc.frame_start, end=sc.frame_end, fps=sc.render.fps),
                render=dict(engine=sc.render.engine, size=[sc.render.resolution_x, sc.render.resolution_y]),
                active_camera=sc.camera.name if sc.camera else None, world=sc.world.name if sc.world else None,
                object_counts=kinds, collections=tree(sc.collection), selection=selection(),
                objects=[brief(o) for o in objs[:limit]], matching=len(objs), listed=min(limit, len(objs)))


def selection():
    layer = bpy.context.view_layer
    sel = [o.name for o in layer.objects if o.select_get()]
    return dict(selected=sel[:60], count=len(sel), active=layer.objects.active.name if layer.objects.active else None)


def _values(node):
    out = {}
    for i in node.inputs:
        if hasattr(i, "default_value"):
            v = i.default_value
            out[i.name] = "linked" if i.is_linked else (r3(v) if hasattr(v, "__len__") and not isinstance(v, str) else round(v, 4) if isinstance(v, float) else v if isinstance(v, (int, str, bool)) else str(v))
    return out


def material(m):
    d = dict(name=m.name)
    if m.node_tree:
        d["nodes"] = [n.bl_idname for n in m.node_tree.nodes][:40]
        b = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if b:
            v = _values(b)
            d["principled"] = {k: v[k] for k in ("Base Color", "Metallic", "Roughness", "Alpha", "Emission Color", "Emission Strength", "Transmission Weight") if k in v}
        d["images"] = [n.image.name for n in m.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image]
    return d


def object_info(name):
    o = bpy.data.objects.get(name)
    if o is None:
        near = [x.name for x in bpy.data.objects if name.lower() in x.name.lower()][:10]
        raise ValueError("No object named %r.%s" % (name, " Similar: " + ", ".join(near) if near else ""))
    d = brief(o)
    d.update(rotation_degrees=[round(x * 57.29578, 3) for x in o.matrix_world.to_euler()], scale=r3(o.scale), collections=[c.name for c in o.users_collection],
             children=[c.name for c in o.children][:40], bounds=dict(min=r3([min((o.matrix_world @ __import__("mathutils").Vector(b))[i] for b in o.bound_box) for i in range(3)]),
                                                                    max=r3([max((o.matrix_world @ __import__("mathutils").Vector(b))[i] for b in o.bound_box) for i in range(3)])),
             modifiers=[dict(name=m.name, type=m.type, on=m.show_viewport) for m in o.modifiers], constraints=[dict(name=c.name, type=c.type) for c in o.constraints],
             materials=[material(s.material) for s in o.material_slots if s.material])
    if o.type == 'MESH':
        d["mesh"] = dict(name=o.data.name, vertices=len(o.data.vertices), faces=len(o.data.polygons), users=o.data.users, uv_maps=[u.name for u in o.data.uv_layers],
                         vertex_groups=len(o.vertex_groups), shape_keys=[k.name for k in o.data.shape_keys.key_blocks][:40] if o.data.shape_keys else [])
    elif o.type == 'ARMATURE':
        d["bones"] = [dict(name=b.name, parent=b.parent.name if b.parent else None) for b in o.data.bones][:200]
    elif o.type == 'CAMERA':
        d["camera"] = dict(lens_mm=round(o.data.lens, 2), type=o.data.type, depth_of_field=o.data.dof.use_dof, clip=[round(o.data.clip_start, 4), round(o.data.clip_end, 2)])
    a = o.animation_data.action if o.animation_data else None
    if a:
        d["animation"] = dict(action=a.name, frames=r3(a.frame_range))
    return d


def selected_names():
    g = picking.groups(picking.selected())
    return ", ".join("%s (whole, %d objects under %s)" % (n, len(m), m[0].name) if whole else n for n, m, whole in g[:12]) + (" and %d more" % (len(g) - 12) if len(g) > 12 else "")


def hidden_collections():
    """Collections that hold something but do not show in the viewport."""
    out = []

    def walk(layer, above):
        off = above or layer.exclude or layer.hide_viewport or layer.collection.hide_viewport
        if off and layer.collection.objects:
            out.append(layer.name)
        for c in layer.children:
            walk(c, off)
    walk(bpy.context.view_layer.layer_collection, False)
    return out


def view_line():
    """What the person sees through: said with every message and every picture, or the AI blames the wrong thing."""
    v = state.view_context()
    scene = bpy.context.scene
    cam = scene.camera.name if scene.camera else "none"
    through = v and v["space_data"].region_3d.view_perspective == 'CAMERA'
    text = "View: looking through the scene camera, %s." % cam if through else "View: free, not through a camera (the scene camera is %s)." % cam
    if any(m.camera for m in scene.timeline_markers):
        text += " Timeline markers switch the scene camera."
    hidden = hidden_collections()
    if hidden:
        text += " Hidden in the viewport, so not in viewport pictures: collections " + ", ".join(hidden[:25]) + (" and %d more." % (len(hidden) - 25) if len(hidden) > 25 else ".")
        if not any(o.type in {'MESH', 'CURVE', 'CURVES', 'SURFACE', 'FONT', 'META', 'VOLUME', 'POINTCLOUD'} and o.visible_get() for o in bpy.context.view_layer.objects):
            text += " Nothing solid is visible at all: that is why the view looks empty. Cameras are not the cause."
    return text


def short_context():
    """A few lines sent with every message, so 'this' and 'the selected' mean something."""
    s = selection()
    names = selected_names()
    return "[Blender now: file %s, scene %s, mode %s, frame %d, %d objects. Selected: %s. Active: %s. %s]" % (
        os.path.basename(bpy.data.filepath) or "Untitled", bpy.context.scene.name, bpy.context.mode, bpy.context.scene.frame_current, len(bpy.context.scene.objects), names or "nothing", s["active"] or "none", view_line())


def capture(view="current", max_size=1280):
    """Generator: takes a picture of the main viewport without the toolbar. Returns PNG data as base64."""
    v = state.view_context()
    if v is None:
        raise ValueError("There is no 3D viewport on screen")
    space, area = v["space_data"], v["area"]
    r = space.region_3d
    old = r.view_perspective
    if view == "camera":
        if bpy.context.scene.camera is None:
            raise ValueError("The scene has no active camera")
        r.view_perspective = 'CAMERA'
    state.hide_toolbar = True
    extras, space.overlay.show_overlays = space.overlay.show_overlays, False
    path = os.path.join(tempfile.mkdtemp(prefix="ai_studio_"), "view.png")
    try:
        area.tag_redraw()
        end = time.time() + (1.6 if space.shading.type == 'RENDERED' else .5)     # let the picture settle
        while time.time() < end:
            yield
        with bpy.context.temp_override(**v):
            bpy.ops.screen.screenshot_area(filepath=path, check_existing=False)
        img = bpy.data.images.load(path)
        try:
            w, h = img.size
            k = min(1.0, max_size / max(w, h, 1))
            if k < 1:
                img.scale(max(1, int(w * k)), max(1, int(h * k)))
                img.filepath_raw, img.file_format = path, 'PNG'
                img.save()
            size = tuple(img.size)
        finally:
            bpy.data.images.remove(img)
        with open(path, "rb") as f:
            data = base64.b64encode(f.read()).decode()
    finally:
        state.hide_toolbar = False
        space.overlay.show_overlays = extras
        r.view_perspective = old
        area.tag_redraw()
        for p in (path, os.path.dirname(path)):
            try:
                os.remove(p) if os.path.isfile(p) else os.rmdir(p)
            except OSError:
                pass
    return dict(image=data, note="%s view, %s shading, %d x %d" % (view, space.shading.type.lower(), *size))
