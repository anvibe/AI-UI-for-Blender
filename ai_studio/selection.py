"""A click in the viewport selects a whole character; a double click selects only the part under the mouse.
Works on top of Blender's own selection. Picks in the object list and selections made by the AI are left exactly as they are."""
import time

import bpy

from . import state

LARGEST = 300                           # a parent with more children than this is a scene, not a character
_press = dict(time=0.0, twice=0.0, double=False, shift=False, before=None)


def follows(o):
    """The object a loose part is attached to by a modifier instead of a parent, such as a ponytail that follows a head."""
    for m in o.modifiers:
        if m.type == 'ARMATURE' and m.object:
            return m.object
        if m.type == 'NODES' and m.node_group:
            for n in m.node_group.nodes:
                if n.bl_idname == 'GeometryNodeObjectInfo' and n.inputs["Object"].default_value:
                    return n.inputs["Object"].default_value
    return None


def group_root(o):
    """The skeleton that carries this object, or else its topmost parent, or the object itself."""
    if o.parent is None and o.type != 'ARMATURE':
        o = follows(o) or o
    top, rig = o, o if o.type == 'ARMATURE' else None
    while top.parent:
        top = top.parent
        if top.type == 'ARMATURE':
            rig = top
    if rig:
        return rig
    return top if len(top.children_recursive) <= LARGEST else o


def _parents(o):
    while o.parent:
        o = o.parent
        yield o


def members(root):
    return [o for o in [root, *root.children_recursive] if o.name in bpy.context.view_layer.objects and o.visible_get() and not o.hide_select]


def label(root):
    n = root.name
    for end in ("_Rig", ".Rig", " Rig", "_Armature", "_rig"):
        n = n.removesuffix(end)
    return n


def groups(objects):
    """Selected objects sorted into wholes and single parts -> [(name, objects, whole)]"""
    out, seen = [], set()
    chosen = {o.session_uid for o in objects}
    for o in objects:
        if o.session_uid in seen:
            continue
        root = group_root(o)
        m = members(root)
        if len(m) > 1 and all(x.session_uid in chosen for x in m):
            seen.update(x.session_uid for x in m)
            out.append((label(root), m, True))
        else:
            seen.add(o.session_uid)
            out.append((o.name, [o], False))
    return out


def selected():
    return list(bpy.context.view_layer.objects.selected)


def summary():
    g = groups(selected())
    return "" if not g else g[0][0] if len(g) == 1 else "%d selected" % len(g)


def signature():
    a = bpy.context.view_layer.objects.active
    return a.session_uid if a else 0, frozenset(o.session_uid for o in selected())


def pressed(event):
    """Called for every left press in the viewport, before Blender handles it."""
    now = time.time()
    if event.value == 'DOUBLE_CLICK':                        # Blender sends the same press again as a normal one right after this
        _press["twice"] = now
        return
    _press.update(double=now - _press["twice"] < .2, time=now, twice=0.0, shift=event.shift, before=signature())
    if not bpy.app.timers.is_registered(_watch):
        bpy.app.timers.register(_watch, first_interval=.02)


def _watch():
    """Wait until Blender has changed the selection, then complete it."""
    if not state.studio_windows() or bpy.context.mode != 'OBJECT' or time.time() - _press["time"] > 20:
        return None
    if signature() == _press["before"]:
        return .03
    if not _press["double"]:
        _complete(*_press["before"])
    state.redraw()
    return None


def _complete(old_active, old):
    layer = bpy.context.view_layer
    active = layer.objects.active
    roots = {}
    for o in selected() + ([active] if active and _press["shift"] else []):
        r = group_root(o)
        roots[r.session_uid] = r
    changed = False
    for o in selected():                                     # a follower moves by itself: selecting it too would move it twice
        r = group_root(o)
        if o != r and r not in _parents(o):
            o.select_set(False)
            changed = True
            if active == o:
                layer.objects.active = active = r
    for r in roots.values():
        m = members(r)
        if len(m) < 2:
            continue
        ids = {o.session_uid for o in m}
        clicked = active and active.session_uid in ids and active.session_uid != old_active
        off = _press["shift"] and ids <= old and (clicked or not all(o.select_get() for o in m))      # shift click on a selected character lets it go
        for o in m:
            if o.select_get() == off:
                o.select_set(not off)
                changed = True
        if not off and active and active.session_uid in ids and active != r and r in m:
            layer.objects.active = r
            changed = True
    if changed:                                              # so that undoing a move brings back the whole character, not one part
        v = state.view_context()
        if v and bpy.context.preferences.edit.use_global_undo:
            with bpy.context.temp_override(**v):
                bpy.ops.ed.undo_push(message="Select")


def unregister():
    if bpy.app.timers.is_registered(_watch):
        bpy.app.timers.unregister(_watch)
