"""Send, stop, shortcuts, and the timer that connects the AI with Blender's main thread."""
import os
import re
import shutil
import sys
import threading
import time

import bpy
from bpy.app.handlers import persistent

from . import attach, execution, language, models, scene_context, selection, session, state, workspace
from .bridge import Run, claude_provider, codex_provider
from .bridge import server as bridge_server

PROVIDERS = {"claude": claude_provider, "codex": codex_provider}
_bridge, _run, _keys, _results = [None], [None], [], []
_shown = [None, None]                         # what the top bar shows
_text = [None, 0.0]                     # message being written, last redraw


def python_program():
    names = ("python.exe",) if os.name == "nt" else ("python%d.%d" % sys.version_info[:2], "python3")
    return next((p for p in (os.path.join(sys.prefix, "" if os.name == "nt" else "bin", n) for n in names) if os.path.isfile(p)), sys.executable)


def private_folder():
    f = session.Session.folder("work")
    if os.name != "nt":
        os.chmod(f, 0o700)
    return f


def clean_up():
    """Remove connection files left behind by a Blender that crashed. They hold keys that no longer work."""
    folder = private_folder()
    for f in os.listdir(folder):
        old = os.path.join(folder, f)
        if f.startswith("render-") and os.path.isdir(old) and time.time() - os.path.getmtime(old) > 86400:
            shutil.rmtree(old, ignore_errors=True)           # half a render, left behind by a crash
        m = re.fullmatch(r"(?:bridge|claude-mcp)-(\d+)\.json", f)
        if not m or int(m[1]) == os.getpid():
            continue
        try:
            if os.name == "nt":
                if time.time() - os.path.getmtime(os.path.join(folder, f)) < 7 * 86400:
                    continue
            else:
                os.kill(int(m[1]), 0)                        # signal 0 only asks whether it still runs
                continue
        except ProcessLookupError:
            pass
        except OSError:
            continue
        try:
            os.remove(os.path.join(folder, f))
        except OSError:
            pass


def check_status(name=None):
    """Ask the tool whether it is installed and signed in, without blocking the interface."""
    p = state.prefs()
    settings = type("P", (), {k: getattr(p, k) for k in ("claude_path", "codex_path", "use_api_keys")})
    s = session.current
    for n in ([name] if name else PROVIDERS):
        s.status[n] = ("wait", "Checking")

        def ask(n=n):
            try:
                r = PROVIDERS[n].status(settings)
            except Exception as e:
                r = ("error", "Not responding")
                print("AI UI:", type(e).__name__)
            _results.append((n, r))
        threading.Thread(target=ask, daemon=True).start()


def history_text(messages):
    rows = [("Person: " if m["role"] == "user" else "You: " if m["role"] == "assistant" else "You did: ") + m["text"] + ("\n" + m["note"] if m.get("note") else "") for m in messages if m["role"] in {"user", "assistant", "tool"}]
    text = "\n".join(rows)[-12000:]
    return "<conversation so far>\n%s\n</conversation so far>\n" % text if text else ""


def start(prompt, look=False, refs=(), wrote=None):
    s, wm, p = session.current, bpy.context.window_manager, state.prefs()
    name = wm.ai_studio_provider
    prov = PROVIDERS[name]
    old = list(s.messages)
    told = attach.note(refs)
    s.add("user", prompt, **(dict(refs=list(refs), note=told) if refs else {}))
    s.scroll = 0
    for w in state.studio_windows():                         # answers and questions must be visible
        a = state.find_area(w, 'chat')
        if a and a.type == 'OUTLINER' and not workspace.busy():
            workspace._run(workspace.show_panel(w, False))
    if not bpy.app.online_access:
        s.add("error", "Blender's online access is off. Turn on Preferences > System > Allow Online Access to use the chat.")
        return False
    folder = private_folder()
    if _bridge[0] is None:
        _bridge[0] = bridge_server.Bridge(folder, execution.submit)
    # what another provider said, or an edited history, travels as text; Claude Code continues its own session
    last = next((m.get("provider") for m in reversed(old) if m.get("provider")), name)
    own = s.provider_sessions.get(name) if last == name else None
    command, env, before = prov.command(p, python_program(), bridge_server.__file__, _bridge[0].path, folder, own, history_text(old))
    if command[0] is None:
        s.add("error", "%s was not found. Install it, or set its path in the add-on preferences." % prov.label)
        return False
    then = "" if wrote is None or wrote == scene_context.selected_names() else "[The person wrote this message while you were still working. Selected at that moment: %s. Words like \"this\" and \"the selected\" mean that.]\n" % (wrote or "nothing")
    text = before + scene_context.short_context() + "\n" + then + (told + "\n" if told else "") + ("The person wants you to look at the viewport first (look_at_viewport).\n" if look else "") + language.order([m["text"] for m in s.messages if m["role"] == "user"]) + "\n" + prompt
    try:
        run = Run(prov.Parser(), command, text, env, folder)
    except OSError as e:
        s.add("error", "%s could not start: %s" % (prov.label, e))
        return False
    run.name = name
    _run[0], _text[0] = run, None
    s.busy, s.started, s.progress = True, time.time(), "Thinking"
    s.touch()
    return True


def give_back():
    """Messages that will not be sent by themselves return to the message box, so nothing is lost."""
    s = session.current
    if not s.queue:
        return
    t = workspace.prompt_text()
    words = [q["text"] for q in s.queue] + [t.as_string().strip()]
    t.clear()
    t.write("\n".join(w for w in words if w))
    attach.draft[:] = ([r for q in s.queue for r in q["refs"]] + attach.draft)[:attach.MOST]
    s.queue.clear()
    s.touch()


def leave_unsent():
    """The message box is about to disappear: keep the words in the conversation instead."""
    s = session.current
    for q in s.queue:
        s.add("notice", "Not sent: " + q["text"])
    s.queue.clear()


def send_next():
    s = session.current
    w = next(iter(state.studio_windows()), None) or bpy.context.window_manager.windows[0]
    q = s.queue.pop(0)
    refs = [r for r in q["refs"] if r["kind"] == "image" or r["hit"] in bpy.data.objects]
    with bpy.context.temp_override(window=w):
        if not start(q["text"], q["look"], refs, q["wrote"]):
            give_back()
    state.redraw()


def stop(note="Stopped"):
    s = session.current
    if not s.busy:
        return
    give_back()
    execution.cancel_all()
    if _run[0]:
        _run[0].stop()
    if note:
        s.add("notice", note)


def _events():
    s, run = session.current, _run[0]
    changed = False
    while run and not run.events.empty():
        kind, v = run.events.get()
        changed = True
        if run.stopped and kind != "done":
            continue
        if kind == "session":
            s.provider_sessions[run.name] = v
        elif kind == "begin":
            _text[0] = None
        elif kind == "delta":
            if _text[0] is None:
                _text[0] = s.add("assistant", "", provider=run.name)
            _text[0]["text"] += v
            s.progress = "Writing"
        elif kind == "text":
            if v.strip():
                s.add("assistant", v, provider=run.name)
        elif kind == "model":
            models.answered(run.name, v)
        elif kind == "progress":
            s.progress = v[:60]
        elif kind == "error":
            run.failed = True
            s.add("error", v.strip()[:1500])
            if "No conversation found" in v:                 # its own history was cleaned up: next message sends ours
                s.provider_sessions.pop(run.name, None)
        elif kind == "done":
            s.busy, _run[0] = False, None
            execution.cancel_all()
            s.messages = [m for m in s.messages if m["role"] != "assistant" or m["text"].strip()]
            if getattr(run, "failed", False):                # the next one would most likely fail too
                give_back()
            s.save()
            break
    return changed


def tick():
    """Runs on the main thread. Quick when idle; never waits for the AI."""
    s = session.current
    changed = False
    while _results:
        n, r = _results.pop()
        s.status[n] = r
        changed = True
    try:
        changed = _events() or changed
        if s.queue and not s.busy:
            send_next()
        working = execution.pump()
    except Exception as e:                                   # keep the interface alive whatever happens
        print("AI UI:", type(e).__name__, e)
        working = False
    for w in state.studio_windows():                         # the mode can also change with the Z key: keep the top bar right
        v = state.find_area(w, 'view')
        now = v and (v.spaces.active.shading.type, state.find_area(w, 'chat') is not None)
        if now and _shown[0] != now:
            _shown[0] = now
            w.workspace.use_filter_by_owner = w.workspace.use_filter_by_owner      # same value: only makes Blender redraw the window
        picked = selection.signature()
        if _shown[1] != picked:
            _shown[1] = picked
            changed = True
    if changed or working or (s.busy and time.time() - _text[1] > .3):
        _text[1] = time.time()
        state.redraw('chat', 'prompt')
    return .03 if working and s.confirm is None else .1 if s.busy else .4


class AISTUDIO_OT_send(bpy.types.Operator):
    """Send the message (Enter). While the AI is working, it waits its turn"""
    bl_idname = "ai_studio.send"
    bl_label = "Send"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return state.in_studio(context)

    def execute(self, context):
        t = workspace.prompt_text()
        words = t.as_string().strip()
        refs = attach.usable()
        if not words:
            if refs:
                self.report({'INFO'}, "Write what you want to do with it")
            return {'CANCELLED'}
        t.clear()
        s = session.current
        if s.busy:
            s.queue.append(dict(text=words, look=context.window_manager.ai_studio_look, refs=refs, wrote=scene_context.selected_names()))
            attach.draft.clear()
            s.scroll = 0
            s.touch()
        elif start(words, context.window_manager.ai_studio_look, refs):
            attach.draft.clear()
        state.redraw()
        return {'FINISHED'}


class AISTUDIO_OT_enter(bpy.types.Operator):
    """Enter sends the message. Shift + Enter starts a new line"""
    bl_idname = "ai_studio.enter"
    bl_label = "Enter"
    bl_options = {'INTERNAL'}
    new_line: bpy.props.BoolProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return state.in_studio(context) and state.area_role(context.area) == 'prompt'

    def execute(self, context):
        if self.new_line:
            return bpy.ops.text.line_break()
        if context.space_data.text and context.space_data.text.as_string().strip():
            bpy.ops.ai_studio.send()
        return {'FINISHED'}


class AISTUDIO_OT_stop(bpy.types.Operator):
    """Stop the AI. A change that is still running is rolled back"""
    bl_idname = "ai_studio.stop"
    bl_label = "Stop"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return session.current.busy

    def execute(self, context):
        stop()
        state.redraw()
        return {'FINISHED'}


class AISTUDIO_OT_check(bpy.types.Operator):
    """Check again whether Claude Code and Codex are installed and signed in"""
    bl_idname = "ai_studio.check"
    bl_label = "Check Connection"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        from . import bridge
        bridge._found.clear()
        bridge.version.cache_clear()
        check_status()
        return {'FINISHED'}


@persistent
def _before_load(_=None):
    leave_unsent()
    if session.current.busy:
        stop("Stopped because another file was opened")
    attach.stop_pointing()
    attach.forget_objects()                                  # they belong to the file that closes


_draft = [""]


@persistent
def _before_save(_=None):
    t = bpy.data.texts.get(state.PROMPT)                     # an unsent message does not belong in the project file
    _draft[0] = t.as_string() if t else ""
    if _draft[0]:
        t.clear()


@persistent
def _after_save(_=None):
    t = bpy.data.texts.get(state.PROMPT)
    if t and _draft[0]:
        t.write(_draft[0])


HANDLERS = (("load_pre", _before_load), ("save_pre", _before_save), ("save_post", _after_save), ("save_post_fail", _after_save))
classes = (AISTUDIO_OT_send, AISTUDIO_OT_enter, AISTUDIO_OT_stop, AISTUDIO_OT_check)


def register():
    WM = bpy.types.WindowManager
    WM.ai_studio_provider = bpy.props.EnumProperty(name="AI", description="Who answers in the chat", options={'SKIP_SAVE'},
                                                   items=[("claude", "Claude", "Use the Claude Code installed on this computer"), ("codex", "Codex", "Use the Codex installed on this computer")])
    WM.ai_studio_look = bpy.props.BoolProperty(name="Show the viewport", description="Ask the AI to look at the viewport before it answers", options={'SKIP_SAVE'})
    for n, f in HANDLERS:
        getattr(bpy.app.handlers, n).append(f)
    if not bpy.app.background:
        bpy.app.timers.register(tick, first_interval=.5, persistent=True)
        check_status()
        clean_up()
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    km = kc.keymaps.new(name='3D View', space_type='VIEW_3D')
    _keys.append((km, km.keymap_items.new("ai_studio.nav_drag", 'LEFTMOUSE', 'PRESS', any=True, head=True)))
    _keys.append((km, km.keymap_items.new("ai_studio.nav_drag", 'LEFTMOUSE', 'DOUBLE_CLICK', head=True)))
    km = kc.keymaps.new(name='Text Generic', space_type='TEXT_EDITOR')
    for op, kind, value, extra in (("ai_studio.chat_copy", 'C', 'PRESS', dict(oskey=True)), ("ai_studio.chat_copy", 'C', 'PRESS', dict(ctrl=True)), ("ai_studio.chat_click", 'LEFTMOUSE', 'PRESS', {}), ("ai_studio.chat_hover", 'MOUSEMOVE', 'ANY', {}), ("ai_studio.chat_scroll", 'WHEELUPMOUSE', 'PRESS', {}),
                                   ("ai_studio.chat_scroll", 'WHEELDOWNMOUSE', 'PRESS', {}), ("ai_studio.chat_scroll", 'TRACKPADPAN', 'ANY', {}),
                                   ("ai_studio.enter", 'RET', 'PRESS', {}), ("ai_studio.enter", 'NUMPAD_ENTER', 'PRESS', {}), ("ai_studio.enter", 'RET', 'PRESS', dict(oskey=True)), ("ai_studio.enter", 'RET', 'PRESS', dict(ctrl=True))):
        _keys.append((km, km.keymap_items.new(op, kind, value, head=True, **extra)))
    for extra in (dict(shift=True), dict(alt=True)):
        k = km.keymap_items.new("ai_studio.enter", 'RET', 'PRESS', head=True, **extra)
        k.properties.new_line = True
        _keys.append((km, k))


def unregister():
    leave_unsent()
    stop(None)
    session.current.save()
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    if _bridge[0]:
        _bridge[0].close()
        _bridge[0] = None
        config = os.path.join(private_folder(), "claude-mcp-%d.json" % os.getpid())
        if os.path.exists(config):
            os.remove(config)
    for n, f in HANDLERS:
        h = getattr(bpy.app.handlers, n)
        if f in h:
            h.remove(f)
    for km, k in _keys:
        km.keymap_items.remove(k)
    _keys.clear()
    del bpy.types.WindowManager.ai_studio_provider, bpy.types.WindowManager.ai_studio_look
