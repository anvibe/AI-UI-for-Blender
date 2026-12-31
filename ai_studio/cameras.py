"""A click on a camera in the Objects list looks through it. Orbiting leaves it again, as everywhere in Blender."""
import bpy

from . import state

_keys = []


def look_through(window, camera):
    v = state.view_context(window)
    if not v:
        return
    space = v["space_data"]
    space.lock_camera = False                                # or else orbiting would move the camera instead of leaving it
    space.use_local_camera = False
    space.show_gizmo_camera_lens = space.show_gizmo_camera_dof_distance = False
    if camera:
        window.scene.camera = camera                         # the markers of an animation stay: they take over when the frame changes
    space.region_3d.view_perspective = 'CAMERA'
    with bpy.context.temp_override(**v):
        bpy.ops.view3d.view_center_camera()                  # the whole picture, not the part someone zoomed into earlier
    v["area"].tag_redraw()


class AISTUDIO_OT_list_click(bpy.types.Operator):
    """Select. A camera is also looked through"""
    bl_idname = "ai_studio.list_click"
    bl_label = "Select"
    bl_options = {'INTERNAL', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.area and context.area.type == 'OUTLINER' and state.in_studio(context)

    def invoke(self, context, event):
        done = bpy.ops.outliner.item_activate('INVOKE_DEFAULT', False, deselect_all=True)
        o = context.view_layer.objects.active
        # not finished means the click was on an arrow, an eye or beside the rows
        if 'FINISHED' in done and o and o.type == 'CAMERA' and o.select_get():
            look_through(context.window, o)
        return done


class AISTUDIO_OT_number_key(bpy.types.Operator):
    """0 looks through the camera, or leaves it. The other numbers do nothing here.
    In Blender they show one collection and hide all the others, which looks as if the scene were gone"""
    bl_idname = "ai_studio.number_key"
    bl_label = "Look Through the Camera"
    bl_options = {'INTERNAL'}
    zero: bpy.props.BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.area and context.area.type == 'VIEW_3D' and state.in_studio(context)

    def execute(self, context):
        if self.zero and context.scene.camera:
            r = context.space_data.region_3d
            if r.view_perspective == 'CAMERA':
                bpy.ops.view3d.view_camera()                 # back to the view from before
            else:
                look_through(context.window, None)
        return {'FINISHED'}


NUMBERS = ('ZERO', 'ONE', 'TWO', 'THREE', 'FOUR', 'FIVE', 'SIX', 'SEVEN', 'EIGHT', 'NINE')
classes = (AISTUDIO_OT_list_click, AISTUDIO_OT_number_key)


def register():
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="Outliner", space_type='OUTLINER')
        _keys.append((km, km.keymap_items.new("ai_studio.list_click", 'LEFTMOUSE', 'CLICK', head=True)))
        km = kc.keymaps.new(name="Object Mode", space_type='EMPTY')
        for n in NUMBERS:
            for extra in ({}, dict(shift=True)):
                k = km.keymap_items.new("ai_studio.number_key", n, 'PRESS', head=True, **extra)
                k.properties.zero = n == 'ZERO' and not extra
                _keys.append((km, k))


def unregister():
    for km, k in _keys:
        km.keymap_items.remove(k)
    _keys.clear()
