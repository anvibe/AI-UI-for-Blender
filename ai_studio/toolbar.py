"""Floating toolbar on the left of the viewport: native gizmos with our own line icons, so tooltips and undo work as usual."""
import bpy
from mathutils import Matrix

from . import draw, state

ACTIONS = (                             # id, tooltip; None starts a new group
    ('select', "Select objects.\nClick an object, or drag a box around several"),
    ('orbit', "Orbit.\nDrag in the scene to turn around it. Click again to stop"),
    ('pan', "Pan.\nDrag in the scene to slide the view. Click again to stop"),
    ('zoom_in', "Zoom in"),
    ('zoom_out', "Zoom out"),
    None,
    ('move', "Move the selected objects.\nDrag the arrows in the scene"),
    ('rotate', "Rotate the selected objects.\nDrag the rings in the scene"),
    ('scale', "Scale the selected objects.\nDrag the handles in the scene"),
    None,
    ('focus', "Focus on the selected objects"),
    ('reset', "Reset the view.\nShows the whole scene from the standard angle"),
    None,
    ('undo', "Undo"),
    ('redo', "Redo"),
    None,
    ('animation', "Animation.\nShow or hide the play bar"),
)
TIPS = dict(a for a in ACTIONS if a)
TOOLS = {'select': "builtin.select_box", 'move': "builtin.move", 'rotate': "builtin.rotate", 'scale': "builtin.scale"}
CELL, GAP, PAD, LEFT = 34, 9, 5, 12     # layout before the interface scale is applied


def active_action(context):
    if state.nav_mode:
        return state.nav_mode
    tool = context.workspace.tools.from_space_view3d_mode(context.mode, create=False)
    return next((k for k, v in TOOLS.items() if tool and tool.idname.startswith(v.replace("_box", ""))), None)


def places(region):
    """Centre of every button and the box around them."""
    k = draw.scale()
    n = sum(1 for a in ACTIONS if a)
    h = (n * CELL + (len(ACTIONS) - n) * GAP + PAD * 2) * k
    k *= min(1.0, (region.height - 16) / max(h, 1))         # shrinks on very small windows
    h = (n * CELL + (len(ACTIONS) - n) * GAP + PAD * 2) * k
    x, top = LEFT * k, (region.height + h) / 2
    y, out, rules = top - PAD * k, {}, []
    for a in ACTIONS:
        if a is None:
            rules.append(y - GAP * k / 2)
            y -= GAP * k
        else:
            out[a[0]] = (x + (PAD + CELL / 2) * k, y - CELL * k / 2)
            y -= CELL * k
    return out, (x, top - h, (CELL + PAD * 2) * k, h), rules, k


def visible(context):
    return state.in_studio(context) and not state.hide_toolbar and context.area == state.find_area(context.window, 'view')


class AISTUDIO_OT_toolbar(bpy.types.Operator):
    bl_idname = "ai_studio.toolbar"
    bl_label = "AI UI Tool"
    bl_options = {'INTERNAL'}
    action: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, p):
        return TIPS.get(p.action, "")

    def execute(self, context):
        v = state.view_context(context.window)
        if not v:
            return {'CANCELLED'}
        a = self.action
        with context.temp_override(**v):
            try:
                if a in TOOLS:
                    state.nav_mode = None
                    bpy.ops.wm.tool_set_by_id(name=TOOLS[a], space_type='VIEW_3D')
                elif a in {'orbit', 'pan'}:
                    state.nav_mode = None if state.nav_mode == a else a
                elif a in {'zoom_in', 'zoom_out'}:
                    bpy.ops.view3d.zoom(delta=1 if a == 'zoom_in' else -1)
                elif a == 'focus':
                    if not context.selected_objects:
                        self.report({'INFO'}, "Select an object first")
                        return {'CANCELLED'}
                    bpy.ops.view3d.view_selected()
                elif a == 'reset':
                    bpy.ops.ai_studio.reset_view()
                elif a == 'animation':
                    state.show_playbar(context.workspace, not state.playbar_shown(context.workspace))
                elif a in {'undo', 'redo'}:
                    op = getattr(bpy.ops.ed, a)
                    if not op.poll():
                        self.report({'INFO'}, "Nothing to " + a)
                        return {'CANCELLED'}
                    op()
            except RuntimeError as e:
                self.report({'INFO'}, str(e).replace("Error: ", "").strip())
                return {'CANCELLED'}
        state.redraw('view')
        return {'FINISHED'}


class AISTUDIO_GT_button(bpy.types.Gizmo):
    bl_idname = "AISTUDIO_GT_button"
    __slots__ = ("action", "k")

    def setup(self):
        self.action, self.k = "", 1.0

    def test_select(self, context, location):
        c = self.matrix_basis.translation
        half = CELL * self.k / 2
        return 0 if abs(location[0] - c.x) <= half and abs(location[1] - c.y) <= half else -1

    def draw(self, context):
        c, k = self.matrix_basis.translation, self.k
        on = state.playbar_shown(context.workspace) if self.action == 'animation' else active_action(context) == self.action
        box, ink = draw.accent()
        if on or self.is_highlight:
            s = (CELL - 4) * k
            draw.rect(c.x - s / 2, c.y - s / 2, s, s, box if on else (1, 1, 1, .08), 7 * k)
        draw.icon(self.action, c.x, c.y, 19 * k, ink if on else (.92, .92, .93, 1) if self.is_highlight else (.66, .66, .68, 1))


class AISTUDIO_GT_panel(bpy.types.Gizmo):
    """The box behind the buttons"""
    bl_idname = "AISTUDIO_GT_panel"

    def test_select(self, context, location):
        return -1

    def draw(self, context):
        _, (x, y, w, h), rules, k = places(context.region)
        draw.rect(x, y, w, h, (.085, .085, .09, .96), 10 * k, (1, 1, 1, .09))
        draw.lines([[(x + 9 * k, r), (x + w - 9 * k, r)] for r in rules], (1, 1, 1, .11), 1.0)


class AISTUDIO_GGT_toolbar(bpy.types.GizmoGroup):
    bl_idname = "AISTUDIO_GGT_toolbar"
    bl_label = "AI UI Toolbar"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'PERSISTENT', 'SCALE', 'SHOW_MODAL_ALL'}      # the last one keeps it on screen while anything is dragged

    @classmethod
    def poll(cls, context):
        return visible(context)

    def setup(self, context):
        self.buttons = []
        for name in TIPS:
            g = self.gizmos.new("AISTUDIO_GT_button")
            g.action = name
            g.use_draw_modal = True
            g.use_tooltip = True
            g.target_set_operator("ai_studio.toolbar").action = name
            self.buttons.append(g)
        self.back = self.gizmos.new("AISTUDIO_GT_panel")     # last in the list is drawn first
        self.back.use_draw_modal = True

    def draw_prepare(self, context):
        spots, _, _, k = places(context.region)
        for g in self.buttons:
            g.k = k
            g.matrix_basis = Matrix.Translation((*spots[g.action], 0))


classes = (AISTUDIO_OT_toolbar, AISTUDIO_GT_button, AISTUDIO_GT_panel, AISTUDIO_GGT_toolbar)
