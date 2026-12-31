"""What can travel with a message: reference pictures, and things pointed at in the viewport."""
import json
import os
import struct
import time
import uuid

import bpy
import bpy.utils.previews
import gpu
import numpy as np
from bpy_extras import view3d_utils
from bpy_extras.io_utils import ImportHelper
from gpu_extras.presets import draw_texture_2d

from . import draw, playbar, selection, session, state, toolbar

MOST, SIDE = 8, 1280                    # things per message; longest side of the copy the AI looks at
TYPES = "*.png;*.jpg;*.jpeg;*.webp;*.tif;*.tiff;*.bmp;*.tga;*.exr;*.hdr"
TWICE = .35                             # seconds in which a second click still means "only this part"
draft = []                              # attached to the message being written
_previews, _textures = [None], {}
_point = dict(on=False, mouse=(0, 0), found=None, handle=None)


# --- pictures
def _turned(path):
    """Phones store photos sideways with a note on how to turn them (EXIF orientation); Blender ignores that note."""
    with open(path, "rb") as f:
        d = f.read(131072)
    i = d.find(b"Exif\0\0")
    if d[:2] != b"\xff\xd8" or i < 0:
        return 1
    t = d[i + 6:]
    e = "<" if t[:2] == b"II" else ">"
    try:
        at = struct.unpack(e + "I", t[4:8])[0]
        for n in range(struct.unpack(e + "H", t[at:at + 2])[0]):
            row = t[at + 2 + n * 12:at + 14 + n * 12]
            if struct.unpack(e + "H", row[:2])[0] == 0x0112:
                return struct.unpack(e + "H", row[8:10])[0]
    except struct.error:
        pass
    return 1


def add_image(path):
    """Keeps a smaller copy, so the conversation still works when the original is moved. Raises RuntimeError if it cannot be read."""
    out = os.path.join(session.Session.folder("references"), uuid.uuid4().hex + ".png")
    images = [bpy.data.images.load(path)]
    try:
        img = images[0]
        w, h = img.size
        if not w or not h:
            raise RuntimeError("Blender cannot read it")
        k = min(1.0, SIDE / max(w, h))
        if k < 1:
            img.scale(max(1, int(w * k)), max(1, int(h * k)))
        turns = {3: 2, 6: 1, 8: 3}.get(_turned(path), 0)
        if turns:
            w, h = img.size
            px = np.empty(w * h * 4, np.float32)
            img.pixels.foreach_get(px)
            px = np.rot90(px.reshape(h, w, 4), turns)
            img = bpy.data.images.new("reference", px.shape[1], px.shape[0], alpha=True)
            images.append(img)
            img.pixels.foreach_set(np.ascontiguousarray(px).ravel())
        img.filepath_raw, img.file_format = out, 'PNG'
        img.save()
        size = tuple(img.size)
    finally:
        for i in images:
            bpy.data.images.remove(i)
    draft.append(dict(kind="image", name=os.path.basename(path), file=out, source=path, size=size))


def preview(path):
    c = _previews[0]
    if c is None or not os.path.isfile(path):
        return None
    return c[path] if path in c else c.load(path, path, 'IMAGE')


def draw_picture(path, x, y, w, h):
    if path not in _textures:
        p = preview(path)
        size = tuple(p.image_size) if p else (0, 0)
        _textures[path] = gpu.types.GPUTexture(size, format='RGBA16F', data=gpu.types.Buffer('FLOAT', size[0] * size[1] * 4, p.image_pixels_float[:])) if size[0] else None
    if _textures[path]:
        gpu.state.blend_set('ALPHA')
        draw_texture_2d(_textures[path], (x, y), w, h)
    else:
        draw.rect(x, y, w, h, (1, 1, 1, .08), 4)


def pictures():
    """Every picture of this conversation, in the order the AI counts them."""
    return [r for m in session.current.messages for r in m.get("refs") or () if r["kind"] == "image"]


def note(refs):
    """The lines that tell the AI what is attached. Call it before the message is added."""
    out, n = [], len(pictures())
    for r in refs:
        if r["kind"] == "image":
            n += 1
            out.append("[The person attached reference picture %d, %s. Look at it with look_at_reference before you act.]" % (n, json.dumps(r["name"], ensure_ascii=False)))
        else:
            what = "%s (the whole of it: %d objects under %s; the click landed on %s)" % (r["name"], r["count"], r["root"], r["hit"]) if r["whole"] else r["hit"]
            out.append("[The person pointed at %s, at world position (%s); the surface there faces (%s).]" % (what, ", ".join("%.3f" % v for v in r["point"]), ", ".join("%.2f" % v for v in r["normal"])))
    if any(r["kind"] == "object" for r in refs):
        out.append('[Words like "this", "it" and "here" mean what they pointed at, not the selection.]')
    return "\n".join(out)


def usable():
    """Drops things that were deleted from the scene after they were pointed at."""
    draft[:] = [r for r in draft if r["kind"] == "image" or r["hit"] in bpy.data.objects]
    return list(draft)


def forget_objects():
    draft[:] = [r for r in draft if r["kind"] == "image"]


class AISTUDIO_OT_add_image(bpy.types.Operator, ImportHelper):
    """Add reference pictures to your message"""
    bl_idname = "ai_studio.add_image"
    bl_label = "Add Picture"
    bl_options = {'INTERNAL'}
    filter_glob: bpy.props.StringProperty(default=TYPES, options={'HIDDEN'})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})

    def execute(self, context):
        names = [os.path.join(self.directory, f.name) for f in self.files if f.name] or [self.filepath]
        bad = []
        for p in names[:max(0, MOST - len(draft))]:
            try:
                add_image(p)
            except (RuntimeError, OSError):
                bad.append(os.path.basename(p))
        if bad:
            self.report({'WARNING'}, "Could not read " + ", ".join(bad))
        elif len(names) > 1 and len(draft) >= MOST:
            self.report({'INFO'}, "A message can hold %d things" % MOST)
        state.redraw('prompt')
        return {'FINISHED'}


class AISTUDIO_OT_detach(bpy.types.Operator):
    """Take this out of your message"""
    bl_idname = "ai_studio.detach"
    bl_label = "Remove"
    bl_options = {'INTERNAL'}
    index: bpy.props.IntProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, p):
        return (draft[p.index]["name"] + ".\n" if p.index < len(draft) else "") + "Click to take it out of your message"

    def execute(self, context):
        if self.index < len(draft):
            draft.pop(self.index)
        state.redraw('prompt')
        return {'FINISHED'}


# --- pointing
def _see_through(o):
    """Fog boxes and cages fill the view but are not what someone points at."""
    if o.display_type in {'WIRE', 'BOUNDS'}:
        return True
    mats = [s.material for s in o.material_slots if s.material and s.material.node_tree]
    return bool(mats) and not any(l.to_node.type == 'OUTPUT_MATERIAL' and l.to_socket.name == "Surface" for m in mats for l in m.node_tree.links)


def under(v, x, y, whole=True):
    """What is under a point of the viewport, as something that can be attached; None for empty space."""
    region, r3 = v["region"], v["space_data"].region_3d
    at = view3d_utils.region_2d_to_origin_3d(region, r3, (x, y))
    way = view3d_utils.region_2d_to_vector_3d(region, r3, (x, y)).normalized()
    scene, deps = bpy.context.scene, bpy.context.evaluated_depsgraph_get()
    for _ in range(12):
        ok, spot, normal, _i, o, _m = scene.ray_cast(deps, at, way)
        if not ok:
            return None
        o = o.original
        if not _see_through(o):
            break
        at = spot + way * .001
    else:
        return None
    root = selection.group_root(o)
    m = selection.members(root) if whole else []
    all_of_it = len(m) > 1
    return dict(kind="object", name=selection.label(root) if all_of_it else o.name, hit=o.name, root=root.name, whole=all_of_it, count=len(m), point=list(spot), normal=list(normal))


def pointing():
    return _point["on"]


def _draw_label():
    f = _point["found"]
    v = state.view_context(bpy.context.window)
    if not _point["on"] or not v or bpy.context.region != v["region"]:
        return
    k, (x, y) = draw.scale(), _point["mouse"]
    if not (0 <= x < bpy.context.region.width and 0 <= y < bpy.context.region.height):
        return
    s, size = f["name"] if f else "Click something in the scene", 11 * k
    w, h = draw.text_width(s, size) + 18 * k, 24 * k
    x = x + 16 * k if x + 16 * k + w < bpy.context.region.width else x - 16 * k - w
    y = max(4 * k, y - 16 * k - h)
    box, ink = draw.accent()
    draw.rect(x, y, w, h, box if f else (.085, .085, .09, .96), 6 * k)
    draw.text(x + 9 * k, y + h / 2 - size * .36, s, size, ink if f else (.80, .80, .82, 1))


def _inside(box, x, y):
    return box and box[0] <= x <= box[0] + box[2] and box[1] <= y <= box[1] + box[3]


class AISTUDIO_OT_point(bpy.types.Operator):
    """Point at something in the scene and bring it into your message.
Click takes a whole character, double-click only one part. Hold Shift to point at several things"""
    bl_idname = "ai_studio.point"
    bl_label = "Point"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return state.in_studio(context)

    def invoke(self, context, event):
        if _point["on"] or not state.view_context(context.window):
            return {'CANCELLED'}
        _point.update(on=True, found=None, mouse=(-1, -1))
        _point["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_label, (), 'WINDOW', 'POST_PIXEL')
        self.moved, self.stale, self.cost, self.clicked = 0.0, False, 0.0, 0.0
        self.timer = context.window_manager.event_timer_add(.05, window=context.window)
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        state.redraw('prompt')
        return {'RUNNING_MODAL'}

    def end(self, context):
        stop_pointing()
        context.window_manager.event_timer_remove(self.timer)
        context.window.cursor_modal_restore()
        state.redraw()
        return {'FINISHED'}

    def cancel(self, context):
        self.end(context)

    def take(self, v, x, y, whole=True):
        r = under(v, x, y, whole)
        if r and len(draft) < MOST and not any(d["kind"] == "object" and d["hit"] == r["hit"] and d["point"] == r["point"] for d in draft):
            draft.append(r)
        state.redraw('prompt')
        return r

    def modal(self, context, event):
        v = state.view_context(context.window) if _point["on"] and state.in_studio(context) else None
        if not v:
            return self.end(context)
        r, now = v["region"], time.time()
        x, y = event.mouse_x - r.x, event.mouse_y - r.y
        inside = 0 <= x < r.width and 0 <= y < r.height
        if event.type == 'TIMER':
            if self.clicked and now - self.clicked > TWICE:
                return self.end(context)
            if self.stale and not self.clicked and now - self.moved > (0 if self.cost < .04 else .15):      # heavy scenes: look when the mouse rests
                self.stale = False
                _point["found"] = under(v, *_point["mouse"])
                self.cost = time.time() - now
                r.tag_redraw()
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            _point["mouse"] = (x, y)
            self.moved, self.stale = now, inside
            r.tag_redraw()
            return {'PASS_THROUGH'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            return self.end(context)
        if event.type != 'LEFTMOUSE':
            return {'PASS_THROUGH'}                          # wheel, trackpad and middle button still move the view
        if event.value == 'RELEASE':
            return {'RUNNING_MODAL'} if inside else {'PASS_THROUGH'}
        if self.clicked:                                     # second click: only the part under the mouse
            if event.value == 'DOUBLE_CLICK' and inside:
                if draft and draft[-1]["kind"] == "object":
                    draft.pop()
                self.take(v, x, y, whole=False)
            return self.end(context)
        if not inside:
            return self.end(context)
        bar = playbar.places(r, context.scene) if state.playbar_shown(context.workspace) else None
        if _inside(toolbar.places(r)[1], x, y) or _inside(bar and bar["box"], x, y):
            return {'PASS_THROUGH'}
        if self.take(v, x, y) and not event.shift:
            self.clicked = now
            _point["found"] = None
        return {'RUNNING_MODAL'}


def stop_pointing():
    if _point["handle"]:
        bpy.types.SpaceView3D.draw_handler_remove(_point["handle"], 'WINDOW')
    _point.update(on=False, found=None, handle=None)


# --- the row above the message
def _short(s, n):
    return s if len(s) <= n else s[:n - 1].rstrip() + "…" if n < 12 else s[:n - 7] + "…" + s[-6:]


def draw_tray(layout, width):
    """Everything attached, always in sight: names get shorter, and then disappear, when there are many."""
    if not draft:
        return
    each = width / (20 * draw.scale()) / len(draft) - .5      # room for one, in button widths
    letters = int((each - 2.6) / .36)
    for i, r in enumerate(draft):
        row = layout.row(align=True)
        name = _short(r["name"], min(letters, 20)) if letters >= 4 else ""
        p = preview(r["file"]) if r["kind"] == "image" else None
        look = dict(icon_value=p.icon_id) if p else dict(icon='IMAGE_DATA' if r["kind"] == "image" else 'RESTRICT_SELECT_OFF')
        row.operator("ai_studio.detach", text=name, translate=False, **look).index = i
        if each > 2.1:
            row.operator("ai_studio.detach", text="", icon='X').index = i


classes = (AISTUDIO_OT_add_image, AISTUDIO_OT_detach, AISTUDIO_OT_point)


def register():
    _previews[0] = bpy.utils.previews.new()


def unregister():
    stop_pointing()
    draft.clear()
    _textures.clear()
    if _previews[0] is not None:
        bpy.utils.previews.remove(_previews[0])
        _previews[0] = None
