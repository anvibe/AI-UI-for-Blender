"""Creates, opens and leaves the AI UI workspace, and swaps the top bar only while it is open."""
import os

import bpy
from bpy.app.handlers import persistent

from . import state, viewport

CHAT_SHARE, PROMPT_SHARE = .22, .20     # chat width of the window, prompt height of the chat column
_job = [None]
_patched = {}


# --- building the layout, one step per redraw because Blender applies area changes between redraws
def _run(gen):
    _job[0] = gen
    if not bpy.app.timers.is_registered(_step):
        bpy.app.timers.register(_step, first_interval=.01)


def _step():
    try:
        next(_job[0])
        return .02
    except StopIteration:
        _job[0] = None
    except Exception as e:                                   # never leave a half built layout silently
        _job[0] = None
        print("AI UI: could not finish the layout:", e)
    return None


def busy():
    return _job[0] is not None


def _region(area):
    return next(r for r in area.regions if r.type == 'WINDOW')


def _keep_one(window):
    areas = window.screen.areas
    views = [a for a in areas if a.type == 'VIEW_3D'] or list(areas)
    keep = max(views, key=lambda a: a.width * a.height)
    for _ in range(40):
        others = [a for a in window.screen.areas if a != keep]
        if not others:
            break
        for a in sorted(others, key=lambda a: a.width * a.height):
            with bpy.context.temp_override(window=window, screen=window.screen, area=a, region=_region(a)):
                if bpy.ops.screen.area_close.poll() and bpy.ops.screen.area_close() == {'FINISHED'}:
                    break
        else:
            break
        yield
    if keep.type != 'VIEW_3D':
        keep.type = 'VIEW_3D'


def _split(window, area, direction, factor):
    before = {a.as_pointer() for a in window.screen.areas}
    with bpy.context.temp_override(window=window, screen=window.screen, area=area, region=_region(area)):
        bpy.ops.screen.area_split(direction=direction, factor=factor)
    return next((a for a in window.screen.areas if a.as_pointer() not in before), None)


def prompt_text():
    t = bpy.data.texts.get(state.PROMPT)
    if t is None:
        t = bpy.data.texts.new(state.PROMPT)
        t.use_fake_user = False
    return t


def _text_area(area, prompt):
    if area.type != 'TEXT_EDITOR':
        area.type = 'TEXT_EDITOR'
    s = area.spaces.active
    s.text = prompt_text() if prompt else None
    s.show_region_ui = False
    s.show_region_header = True
    s.show_region_footer = prompt
    s.show_line_numbers = s.show_syntax_highlight = s.show_line_highlight = s.show_margin = False
    s.show_word_wrap = True
    s.font_size = 12


def look(area):
    """Shading mode and viewpoint of a viewport."""
    s = area.spaces.active
    r = s.region_3d
    return dict(shading=s.shading.type, lens=s.lens, view_perspective=r.view_perspective, view_location=r.view_location.copy(), view_rotation=r.view_rotation.copy(), view_distance=r.view_distance)


def set_look(area, v):
    s = area.spaces.active
    s.lens = v["lens"]
    for k in ("view_perspective", "view_location", "view_rotation", "view_distance"):
        setattr(s.region_3d, k, v[k])
    if s.shading.type != v["shading"]:
        s.shading.type = v["shading"]


def _open_chat(window):
    """Blender turns Rendered into Solid in a viewport that is split, so the mode is put back afterwards."""
    view = state.find_area(window, 'view')
    if not view or state.find_area(window, 'chat'):
        return
    mode = view.spaces.active.shading.type
    yield from _build_chat(window, view)
    view = state.find_area(window, 'view')
    if view:
        view.spaces.active.shading.type = mode


def _build_chat(window, view):
    new = _split(window, view, 'VERTICAL', 1 - CHAT_SHARE)
    yield
    if new is None:
        return
    view, chat = sorted((view, new), key=lambda a: a.x)
    if view.type != 'VIEW_3D':
        view.type = 'VIEW_3D'
    _text_area(chat, False)
    yield
    new = _split(window, chat, 'HORIZONTAL', PROMPT_SHARE)
    yield
    if new is None:
        return
    low, high = sorted((chat, new), key=lambda a: a.y)
    _text_area(low, True)
    _text_area(high, False)
    yield


def show_panel(window, objects):
    """The right panel shows the chat, or Blender's own object list."""
    a = state.find_area(window, 'chat')
    if a is None or (a.type == 'OUTLINER') == objects:
        return
    if not objects:
        _text_area(a, False)
    else:
        a.type = 'OUTLINER'
        s = a.spaces.active
        s.display_mode = 'VIEW_LAYER'
        s.show_region_header = s.use_sync_select = s.use_filter_children = True
        yield
        yield
        a = state.find_area(window, 'chat')
        if a and window.view_layer.objects.active:
            with bpy.context.temp_override(window=window, screen=window.screen, area=a, region=_region(a)):
                if bpy.ops.outliner.show_active.poll():
                    bpy.ops.outliner.show_active()
    yield
    state.redraw()


def _close_chat(window):
    for _ in range(2):
        for role in ('prompt', 'chat'):
            a = state.find_area(window, role)
            if a:
                with bpy.context.temp_override(window=window, screen=window.screen, area=a, region=_region(a)):
                    bpy.ops.screen.area_close()
                yield


def _finish(window):
    v = state.find_area(window, 'view')
    if v:
        viewport.configure(v.spaces.active)
    window.screen.show_statusbar = False
    for a in window.screen.areas:
        a.tag_redraw()


def _enter(window):
    ws = next((w for w in bpy.data.workspaces if state.is_studio(w)), None)
    old = window.workspace.name
    views = [a for a in window.screen.areas if a.type == 'VIEW_3D']
    seen = look(max(views, key=lambda a: a.width * a.height)) if views else None
    if ws is None:
        with bpy.context.temp_override(window=window, screen=window.screen):
            bpy.ops.workspace.duplicate()
        for _ in range(20):
            yield
            if window.workspace.name != old:
                break
        ws = window.workspace
        if ws.name == old:                                  # duplicate did not become active by itself
            raise RuntimeError("the workspace could not be created")
        ws.name = state.WORKSPACE
        ws[state.TAG] = 1
        ws[state.TAG + "_back"] = old
        yield
        yield from _keep_one(window)
        yield
        yield from _open_chat(window)
    else:
        ws.name = state.WORKSPACE                           # files saved under an earlier name
        ws[state.TAG + "_back"] = old
        window.workspace = ws
        for _ in range(20):
            yield
            if window.workspace == ws:
                break
        if state.find_area(window, 'view') is None:
            yield from _keep_one(window)
        if ws.get(state.TAG + "_chat", 1):
            yield from _open_chat(window)
    yield
    view = state.find_area(window, 'view')
    if view and seen:                                        # same mode and same viewpoint as in the standard interface
        set_look(view, seen)
    _finish(window)


def enter(window):
    if not state.is_studio(window.workspace) and not busy():
        _run(_enter(window))


def back_workspace(ws):
    name = ws.get(state.TAG + "_back", "")
    return bpy.data.workspaces.get(name) or next((w for w in bpy.data.workspaces if not state.is_studio(w)), None)


def leave(window):
    back = back_workspace(window.workspace)
    state.nav_mode = None
    if back is None:
        return False
    window.workspace = back
    return True


class AISTUDIO_OT_toggle(bpy.types.Operator):
    bl_idname = "ai_studio.toggle"
    bl_label = "AI UI"
    bl_options = {'INTERNAL'}

    @classmethod
    def description(cls, context, p):
        return "Go back to the standard Blender interface.\nYour scene stays exactly as it is" if state.in_studio(context) else "Open the minimal AI UI workspace.\nYour scene stays exactly as it is"

    def execute(self, context):
        if busy():
            return {'CANCELLED'}
        if state.in_studio(context):
            if not leave(context.window):
                self.report({'WARNING'}, "This file has no other workspace. Add one with Window > New Main Window")
                return {'CANCELLED'}
        else:
            enter(context.window)
        return {'FINISHED'}


class AISTUDIO_OT_panel(bpy.types.Operator):
    bl_idname = "ai_studio.panel"
    bl_label = "Panel"
    bl_options = {'INTERNAL'}
    objects: bpy.props.BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, p):
        return "Every object in the scene. Pick single parts here by hand" if p.objects else "Talk to the AI about the scene"

    @classmethod
    def poll(cls, context):
        return state.in_studio(context) and not busy()

    def execute(self, context):
        _run(show_panel(context.window, self.objects))
        return {'FINISHED'}


class AISTUDIO_OT_toggle_chat(bpy.types.Operator):
    """Show or hide the chat panel"""
    bl_idname = "ai_studio.toggle_chat"
    bl_label = "Chat Panel"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return state.in_studio(context) and not busy()

    def execute(self, context):
        w = context.window
        shown = state.find_area(w, 'chat') is not None
        w.workspace[state.TAG + "_chat"] = 0 if shown else 1

        def job():
            yield from (_close_chat(w) if shown else _open_chat(w))
            yield
            _finish(w)
        _run(job())
        return {'FINISHED'}


# --- top bar
def file_label():
    p = bpy.data.filepath
    return (os.path.basename(p) if p else "Untitled") + (" •" if bpy.data.is_dirty else "")


def draw_topbar(self, context):
    if not state.in_studio(context):
        return _patched["TOPBAR_HT_upper_bar"][1](self, context)
    layout, w = self.layout, context.window
    if context.region.alignment == 'RIGHT':
        layout.template_reports_banner()
        layout.template_running_jobs()
        view = state.find_area(w, 'view')
        if view:
            now = view.spaces.active.shading.type
            row = layout.row(align=True)
            for m, icon in (('SOLID', 'SHADING_SOLID'), ('MATERIAL', 'SHADING_TEXTURE'), ('RENDERED', 'SHADING_RENDERED')):
                row.operator("ai_studio.shading", text="", icon=icon, depress=now == m).mode = m
        layout.operator("ai_studio.toggle_chat", text="", icon='TEXT', depress=state.find_area(w, 'chat') is not None)
        layout.operator("ai_studio.toggle", text="Standard Blender", emboss=True)
        return
    layout.label(text=file_label(), translate=False)
    layout.separator(type='LINE')
    row = layout.row(align=True)
    row.emboss = 'NONE'
    row.operator("wm.open_mainfile", text="Open")
    row.operator("wm.save_mainfile", text="Save")
    row.menu("TOPBAR_MT_file_import", text="Import")
    row.menu("TOPBAR_MT_file_export", text="Export")
    row.operator("ai_studio.render", text="Render")


def draw_enter_button(self, context):
    if not state.in_studio(context) and context.region.alignment == 'RIGHT':
        self.layout.operator("ai_studio.toggle", text="AI UI")


class AISTUDIO_OT_render(bpy.types.Operator):
    """Render an image from the scene camera"""
    bl_idname = "ai_studio.render"
    bl_label = "Render"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        if context.scene.camera is None:
            self.report({'WARNING'}, "This scene has no camera yet. Ask the chat to add one")
            return {'CANCELLED'}
        bpy.ops.render.render('INVOKE_DEFAULT', use_viewport=True)
        return {'FINISHED'}


def patch(cls_name, fn):
    """Replace a header's draw function; fn must call the original outside AI UI."""
    cls = getattr(bpy.types, cls_name)
    _patched[cls_name] = (fn, cls.draw)
    cls.draw = fn


def unpatch():
    for name, (fn, old) in list(_patched.items()):
        cls = getattr(bpy.types, name)
        chain = getattr(cls.draw, "_draw_funcs", None)
        if cls.draw is fn:
            cls.draw = old
        elif chain and fn in chain:                          # another add-on appended to it after us
            chain[chain.index(fn)] = old
        del _patched[name]


def original(cls_name):
    return _patched[cls_name][1]


@persistent
def _on_load(_=None):
    state.nav_mode = None
    if bpy.app.background:
        return

    def later():
        wm = bpy.context.window_manager
        if not wm.windows:
            return .1
        w = wm.windows[0]
        if state.is_studio(w.workspace):
            def job():
                if state.find_area(w, 'view') is None:
                    yield from _keep_one(w)
                if w.workspace.get(state.TAG + "_chat", 1):
                    yield from _open_chat(w)
                yield
                _finish(w)
            _run(job())
        elif _on_load.keep or state.prefs().open_at_start:
            enter(w)
        return None
    bpy.app.timers.register(later, first_interval=.1)


_on_load.keep = False


@persistent
def _before_load(_=None):
    _job[0] = None
    _on_load.keep = bool(state.studio_windows())             # stay in AI UI when another file is opened


classes = (AISTUDIO_OT_toggle, AISTUDIO_OT_panel, AISTUDIO_OT_toggle_chat, AISTUDIO_OT_render)


def register():
    patch("TOPBAR_HT_upper_bar", draw_topbar)
    bpy.types.TOPBAR_HT_upper_bar.append(draw_enter_button)
    bpy.app.handlers.load_post.append(_on_load)
    bpy.app.handlers.load_pre.append(_before_load)
    _on_load.keep = False
    _on_load()


def unregister():
    bpy.types.TOPBAR_HT_upper_bar.remove(draw_enter_button)
    unpatch()
    for h, f in ((bpy.app.handlers.load_post, _on_load), (bpy.app.handlers.load_pre, _before_load)):
        if f in h:
            h.remove(f)
    _job[0] = None
    windows = state.studio_windows()
    ours = [w.name for w in bpy.data.workspaces if state.is_studio(w)]
    for w in windows:
        leave(w)
    tag, prompt = state.TAG, state.PROMPT

    def clean():                                             # Blender switches workspaces after this call, so remove ours a moment later
        if any(tag in w.workspace for w in bpy.context.window_manager.windows):
            clean.tries += 1
            return .1 if clean.tries < 50 else None
        gone = [bpy.data.workspaces[n] for n in ours if n in bpy.data.workspaces]
        if gone:
            bpy.data.batch_remove(gone)
        if prompt in bpy.data.texts:
            bpy.data.texts.remove(bpy.data.texts[prompt])
        return None
    clean.tries = 0
    if ours and not bpy.app.background:
        bpy.app.timers.register(clean, first_interval=.1)
