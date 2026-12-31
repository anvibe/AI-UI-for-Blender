"""Thin play bar at the bottom of the viewport, off until the toolbar's animation button is clicked: play or pause, a slider through the animation, current frame and last frame."""
import bpy
from mathutils import Matrix

from . import draw, state, toolbar

HEIGHT, BUTTON, WIDEST, LEAST = 34, 30, 640, 220        # layout before the interface scale is applied


def frames(scene):
    """First and last frame that Play runs through."""
    if scene.use_preview_range:
        return scene.frame_preview_start, scene.frame_preview_end
    return scene.frame_start, scene.frame_end


def places(region, scene):
    """Box, button centre, slider ends and where the slash of the frame count sits; None when the view is too narrow."""
    k = draw.scale()
    side = (toolbar.LEFT * 2 + toolbar.CELL + toolbar.PAD * 2) * k      # stays clear of the toolbar
    w = min(WIDEST * k, region.width - side * 2)
    if w < LEAST * k:
        return None
    x, y, h = (region.width - w) / 2, toolbar.LEFT * k, HEIGHT * k
    size = 11 * k
    first, last = frames(scene)
    widest = max(draw.text_width("0" * len(str(f)), size) for f in (first, last, scene.frame_current))
    slash = x + w - 14 * k - draw.text_width(f" / {last}", size)
    return dict(k=k, box=(x, y, w, h), button=(x + (4 + BUTTON / 2) * k, y + h / 2), track=(x + (BUTTON + 18) * k, slash - widest - 18 * k), slash=slash, size=size)


def set_playing(context, on):
    v = state.view_context(context.window)
    if v and context.screen.is_animation_playing != on:
        with context.temp_override(**v):
            if on:
                bpy.ops.screen.animation_play()
            else:
                bpy.ops.screen.animation_cancel(restore_frame=False)
    state.redraw('view')


class AISTUDIO_OT_play(bpy.types.Operator):
    bl_idname = "ai_studio.play"
    bl_label = "Play"
    bl_options = {'INTERNAL'}

    @classmethod
    def description(cls, context, p):
        keys = context.window_manager.keyconfigs.active
        space = getattr(keys.preferences, "spacebar_action", "") == 'PLAY' if keys else False
        return ("Pause the animation" if context.screen.is_animation_playing else "Play the animation") + (".\nThe Space key does the same" if space else "")

    def execute(self, context):
        set_playing(context, not context.screen.is_animation_playing)
        return {'FINISHED'}


class AISTUDIO_GT_play(bpy.types.Gizmo):
    bl_idname = "AISTUDIO_GT_play"

    def test_select(self, context, location):
        p = places(context.region, context.scene)
        if not p:
            return -1
        half = BUTTON * p["k"] / 2
        return 0 if abs(location[0] - p["button"][0]) <= half and abs(location[1] - p["button"][1]) <= half else -1

    def draw(self, context):
        p = places(context.region, context.scene)
        if not p:
            return
        (x, y), k, on = p["button"], p["k"], context.screen.is_animation_playing
        box, ink = draw.accent()
        if on or self.is_highlight:
            s = (BUTTON - 4) * k
            draw.rect(x - s / 2, y - s / 2, s, s, box if on else (1, 1, 1, .08), 6 * k)
        draw.icon('pause' if on else 'play', x, y, 17 * k, ink if on else (.92, .92, .93, 1) if self.is_highlight else (.66, .66, .68, 1))


class AISTUDIO_GT_slider(bpy.types.Gizmo):
    """Slider and frame count. Covers the rest of the bar, so a click there never reaches the scene behind it"""
    bl_idname = "AISTUDIO_GT_slider"
    __slots__ = ("before", "resume", "dragging")

    def setup(self):
        self.before, self.resume, self.dragging = 0, False, False

    def test_select(self, context, location):
        p = places(context.region, context.scene)
        if not p:
            return -1
        x, y, w, h = p["box"]
        return 0 if x + (BUTTON + 6) * p["k"] <= location[0] <= x + w and y <= location[1] <= y + h else -1

    def go(self, context, mouse_x):
        p = places(context.region, context.scene)
        if not p:
            return
        (a, b), (first, last) = p["track"], frames(context.scene)
        f = round(first + min(1.0, max(0.0, (mouse_x - a) / (b - a))) * (last - first))
        if f != context.scene.frame_current:
            context.scene.frame_set(f)
        context.area.tag_redraw()

    def invoke(self, context, event):
        p = places(context.region, context.scene)
        if not p or event.mouse_region_x > p["track"][1] + 9 * p["k"]:
            self.dragging = False
            return {'RUNNING_MODAL'}                         # on the frame count: hold the click, or it would select what is behind the bar
        self.before, self.resume, self.dragging = context.scene.frame_current, context.screen.is_animation_playing, True
        if self.resume:
            set_playing(context, False)                      # waits while the slider is held
        self.go(context, event.mouse_region_x)
        return {'RUNNING_MODAL'}

    def modal(self, context, event, tweak):
        if self.dragging and event.type == 'MOUSEMOVE':
            self.go(context, event.mouse_region_x)
        return {'RUNNING_MODAL'}

    def exit(self, context, cancel):
        if not self.dragging:
            return
        self.dragging = False
        if cancel:
            context.scene.frame_set(self.before)
        if self.resume:
            set_playing(context, True)
        context.area.tag_redraw()

    def draw(self, context):
        s = context.scene
        p = places(context.region, s)
        if not p:
            return
        k, (a, b), (first, last), y = p["k"], p["track"], frames(s), p["button"][1]
        at = a + (b - a) * min(1.0, max(0.0, (s.frame_current - first) / max(1, last - first)))
        lit, t = self.is_highlight or self.dragging, 3 * k
        draw.rect(a, y - t / 2, b - a, t, (1, 1, 1, .16), t / 2)
        if at - a > t:
            draw.rect(a, y - t / 2, at - a, t, draw.accent()[0], t / 2)
        r = (6 if lit else 5) * k
        draw.rect(at - r, y - r, r * 2, r * 2, (.92, .92, .93, 1) if lit else (.74, .74, .76, 1), r)
        base, now = y - p["size"] * .36, str(s.frame_current)
        draw.text(p["slash"] - draw.text_width(now, p["size"]), base, now, p["size"], (.86, .86, .88, 1))
        draw.text(p["slash"], base, f" / {last}", p["size"], (.55, .55, .57, 1))


class AISTUDIO_GT_playbox(bpy.types.Gizmo):
    """The box behind the play bar"""
    bl_idname = "AISTUDIO_GT_playbox"

    def test_select(self, context, location):
        return -1

    def draw(self, context):
        p = places(context.region, context.scene)
        if p:
            draw.rect(*p["box"], (.085, .085, .09, .96), 10 * p["k"], (1, 1, 1, .09))


class AISTUDIO_GGT_playbar(bpy.types.GizmoGroup):
    bl_idname = "AISTUDIO_GGT_playbar"
    bl_label = "AI UI Play Bar"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT', 'SCALE', 'SHOW_MODAL_ALL'}

    @classmethod
    def poll(cls, context):
        return state.playbar_shown(context.workspace) and toolbar.visible(context)

    def setup(self, context):
        g = self.gizmos.new("AISTUDIO_GT_play")
        g.use_tooltip = True
        g.target_set_operator("ai_studio.play")
        for g in (g, self.gizmos.new("AISTUDIO_GT_slider"), self.gizmos.new("AISTUDIO_GT_playbox")):     # last in the list is drawn first
            g.use_draw_modal = True
            g.matrix_basis = Matrix.Identity(4)


classes = (AISTUDIO_OT_play, AISTUDIO_GT_play, AISTUDIO_GT_slider, AISTUDIO_GT_playbox, AISTUDIO_GGT_playbar)
