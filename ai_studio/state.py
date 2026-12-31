"""Shared state. Plain Python on purpose: undoing a scene change must never undo the conversation."""
import bpy

WORKSPACE = "AI UI"
TAG = "ai_studio"                       # custom property that marks our workspace
PROMPT = "AI UI Prompt"             # text datablock behind the prompt box
nav_mode = None                         # None, 'orbit' or 'pan': what a left drag does in the viewport
hide_toolbar = False                    # True while a screenshot is taken


def prefs():
    return bpy.context.preferences.addons[__package__].preferences


def is_studio(workspace):
    return bool(workspace) and TAG in workspace


def in_studio(context=None):
    return is_studio(getattr(context or bpy.context, "workspace", None))


def playbar_shown(workspace):
    return bool(workspace) and bool(workspace.get(TAG + "_play", 0))


def show_playbar(workspace, on):
    workspace[TAG + "_play"] = int(on)      # saved with the project, like the chat panel


def studio_windows():
    return [w for w in bpy.context.window_manager.windows if is_studio(w.workspace)]


def area_role(area, space=None):
    """'view', 'chat' or 'prompt' for the three areas of the AI UI workspace."""
    if area is None:
        return None
    if area.type == 'VIEW_3D':
        return 'view'
    if area.type == 'OUTLINER':
        return 'chat'                   # the chat panel while it shows the object list
    if area.type == 'TEXT_EDITOR':
        t = (space or area.spaces.active).text
        return 'prompt' if t and t.name.startswith(PROMPT) else 'chat' if t is None else None
    return None


def find_area(window, role):
    found = [a for a in window.screen.areas if area_role(a) == role]
    return max(found, key=lambda a: a.width * a.height) if found else None


def view_context(window=None):
    """Everything an operator needs to act on the main viewport, or None."""
    wm = bpy.context.window_manager
    order = ([window] if window else []) + studio_windows() + list(wm.windows)
    for w in order:
        a = find_area(w, 'view')
        if a:
            return dict(window=w, screen=w.screen, area=a, region=next(r for r in a.regions if r.type == 'WINDOW'), space_data=a.spaces.active)
    return None


def redraw(*roles):
    for w in studio_windows():
        for a in w.screen.areas:
            if not roles or area_role(a) in roles:
                a.tag_redraw()
