"""Add-on preferences."""
import bpy


def _apply(self, context):
    from . import state, viewport
    for w in state.studio_windows():
        a = state.find_area(w, 'view')
        if a:
            viewport.configure(a.spaces.active)


def _model(self, context):
    from . import models, state
    models.remember()
    state.redraw('chat')


class AISTUDIO_Preferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    open_at_start: bpy.props.BoolProperty(name="Open AI UI when Blender starts", default=False)
    show_helpers: bpy.props.BoolProperty(name="Show lights, cameras and bones in the viewport", default=False, update=_apply)

    animate_hint: bpy.props.BoolProperty(name="Animate the hint in the empty message box", default=True)
    confirm: bpy.props.EnumProperty(name="Ask me before", items=[('RISKY', "Risky changes", "Removing things you made, writing or replacing files"), ('ALWAYS', "Every change", "Approve each change before it runs")])
    time_limit: bpy.props.IntProperty(name="Time limit per step", description="Code that blocks Blender longer than this is interrupted and rolled back", default=60, min=5, max=1800, subtype='TIME_ABSOLUTE')
    claude_path: bpy.props.StringProperty(name="Claude Code", description="Leave empty to use the newest one installed", subtype='FILE_PATH')
    codex_path: bpy.props.StringProperty(name="Codex", description="Leave empty to use the newest one installed", subtype='FILE_PATH')
    claude_model: bpy.props.StringProperty(name="Claude model", description="Leave empty for the default of Claude Code. The chat has a menu for this", update=_model)
    codex_model: bpy.props.StringProperty(name="Codex model", description="Leave empty for the default of Codex. The chat has a menu for this", update=_model)
    use_api_keys: bpy.props.BoolProperty(name="Allow API keys from the environment", description="Off: your normal sign-in is used, and API keys set on this computer are ignored, so nothing is billed to them", default=False)

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "open_at_start")
        col.prop(self, "show_helpers")
        col.prop(self, "animate_hint")
        col.separator()
        col.prop(self, "confirm")
        col.prop(self, "time_limit")
        col.separator()
        for n in ("claude_path", "claude_model", "codex_path", "codex_model", "use_api_keys"):
            col.prop(self, n)
        col.operator("ai_studio.check")


classes = (AISTUDIO_Preferences,)
