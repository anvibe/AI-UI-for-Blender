"""Clean viewport settings and view navigation. Everything here is stored per viewport, so other workspaces keep their own look."""
import bpy
from mathutils import Quaternion, Vector

from . import selection, state

BACKGROUND = (.0116, .0116, .0123)          # linear; #1c1c1d on screen
OFF_REGIONS = ("show_region_header", "show_region_tool_header", "show_region_toolbar", "show_region_ui", "show_region_hud", "show_region_asset_shelf")
OFF_OVERLAYS = ("show_floor", "show_ortho_grid", "show_axis_x", "show_axis_y", "show_axis_z", "show_cursor", "show_text", "show_stats",
                "show_relationship_lines", "show_object_origins", "show_annotation", "show_motion_paths")


def configure(space):
    for n in OFF_REGIONS:
        if getattr(space, n, False):
            setattr(space, n, False)
    space.show_gizmo = True
    space.show_gizmo_navigate = False
    space.show_gizmo_camera_lens = space.show_gizmo_camera_dof_distance = False      # the yellow frame around a selected camera
    o = space.overlay
    o.show_overlays = True
    for n in OFF_OVERLAYS:
        if hasattr(o, n):
            setattr(o, n, False)
    o.show_outline_selected = True
    o.show_extras = o.show_bones = state.prefs().show_helpers
    space.shading.background_type = 'VIEWPORT'
    space.shading.background_color = BACKGROUND


class AISTUDIO_OT_shading(bpy.types.Operator):
    bl_idname = "ai_studio.shading"
    bl_label = "Viewport Shading"
    bl_options = {'INTERNAL'}
    mode: bpy.props.EnumProperty(items=[('SOLID', "Solid", "Plain shapes, fastest"), ('MATERIAL', "Material Preview", "Materials with simple studio light"),
                                        ('RENDERED', "Rendered", "Materials with the lights of the scene")])

    @classmethod
    def description(cls, context, p):
        return {'SOLID': "Solid: plain shapes, fastest", 'MATERIAL': "Material Preview: materials with simple studio light",
                'RENDERED': "Rendered: materials with the lights of the scene"}[p.mode]

    def execute(self, context):
        v = state.view_context(context.window)
        if not v:
            return {'CANCELLED'}
        v["space_data"].shading.type = self.mode
        v["area"].tag_redraw()
        return {'FINISHED'}


def scene_frame(layer):
    """Centre and radius of the scene, ignoring the few huge or far things (sea, sky, horizon) that would make it tiny."""
    spots = []
    for o in layer.objects:
        if o.type in {'LIGHT', 'CAMERA', 'EMPTY', 'SPEAKER', 'LIGHT_PROBE'} or not o.visible_get():
            continue
        c = [o.matrix_world @ Vector(b) for b in o.bound_box]
        mid = sum(c, Vector()) / 8
        spots.append((mid, max((p - mid).length for p in c)))
    if not spots:
        return None
    middle = lambda q: sorted(q)[len(q) // 2]
    size = middle([s[1] for s in spots])
    kept = [s for s in spots if s[1] <= size * 60] or spots
    centre = Vector(middle([s[0][i] for s in kept]) for i in range(3))
    reach = sorted((s[0] - centre).length + s[1] for s in kept)
    return centre, max(reach[int((len(reach) - 1) * .85)], .05)


class AISTUDIO_OT_reset_view(bpy.types.Operator):
    """Show the whole scene from the standard angle"""
    bl_idname = "ai_studio.reset_view"
    bl_label = "Reset View"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        v = state.view_context(context.window)
        if not v:
            return {'CANCELLED'}
        r = v["space_data"].region_3d
        r.view_perspective = 'PERSP'
        r.view_rotation = Quaternion((.7199, .4295, .2882, .4632)).normalized()
        spot = scene_frame(context.view_layer)
        if spot:
            r.view_location, r.view_distance = spot[0], spot[1] * 2.4
        return {'FINISHED'}


class AISTUDIO_OT_nav_drag(bpy.types.Operator):
    """Orbit or pan with a left drag while that tool is on"""
    bl_idname = "ai_studio.nav_drag"
    bl_label = "Orbit or Pan"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return context.area and context.area.type == 'VIEW_3D' and state.in_studio(context)

    def invoke(self, context, event):
        if state.nav_mode is None:
            if context.mode == 'OBJECT':
                selection.pressed(event)
            return {'PASS_THROUGH'}
        if event.value == 'DOUBLE_CLICK' or event.shift or event.ctrl or event.alt or event.oskey:
            return {'PASS_THROUGH'}
        (bpy.ops.view3d.rotate if state.nav_mode == 'orbit' else bpy.ops.view3d.move)('INVOKE_DEFAULT')
        return {'FINISHED'}


classes = (AISTUDIO_OT_shading, AISTUDIO_OT_reset_view, AISTUDIO_OT_nav_drag)
