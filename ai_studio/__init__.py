"""AI UI: a minimal workspace for Blender with a Claude Code / Codex chat."""
import bpy

from . import preferences, selection, viewport, toolbar, playbar, attach, workspace, chat_panel, operators, models, cameras

modules = (preferences, selection, viewport, toolbar, playbar, attach, workspace, chat_panel, operators, models, cameras)


def register():
    for m in modules:
        for c in getattr(m, "classes", ()):
            bpy.utils.register_class(c)
        if hasattr(m, "register"):
            m.register()


def unregister():
    for m in reversed(modules):
        if hasattr(m, "unregister"):
            m.unregister()
        for c in reversed(getattr(m, "classes", ())):
            bpy.utils.unregister_class(c)
