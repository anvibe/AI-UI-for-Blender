"""Runs what the AI asks for, on Blender's main thread, one task at a time.

Safety, in order:
1. Code is read before it runs: some calls are refused, file writes need a yes.
2. Each change is one undo step. A failed or cancelled change is rolled back.
3. If a change removed things the AI did not make itself, it is rolled back and asked about first.
4. Code that runs too long is interrupted.
The checks stop accidents. They are not a sandbox against hostile code."""
import ast
import base64
import contextlib
import ctypes
import inspect
import io
import json
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import traceback

import bpy
import numpy as np

from . import scene_context, session, state

MAX_OUTPUT = 12000
_inbox = queue.Queue()
_running = [None]                       # (task, generator)
_made = set()                           # session ids of data the AI created
WATCHED = ("objects", "collections", "scenes", "materials", "images", "actions", "armatures", "worlds", "cameras", "lights", "node_groups", "texts")
FORBIDDEN = {
    "bpy.ops.wm.save_mainfile": "saving the project is up to the person", "bpy.ops.wm.save_as_mainfile": "saving the project is up to the person", "bpy.ops.wm.save_homefile": "it changes Blender's startup file",
    "bpy.ops.wm.open_mainfile": "it closes the open project", "bpy.ops.wm.read_homefile": "it closes the open project", "bpy.ops.wm.read_factory_settings": "it closes the open project", "bpy.ops.wm.revert_mainfile": "it closes the open project",
    "bpy.ops.wm.recover_last_session": "it closes the open project", "bpy.ops.wm.recover_auto_save": "it closes the open project",
    "bpy.ops.wm.quit_blender": "it closes Blender", "bpy.ops.wm.save_userpref": "it changes Blender's preferences", "bpy.ops.preferences": "it changes Blender's preferences", "bpy.ops.extensions": "it changes Blender's add-ons",
    "bpy.ops.script": "it runs other scripts", "bpy.ops.text.run_script": "it runs other scripts", "bpy.ops.ai_studio": "the chat controls belong to the person", "bpy.ops.ed": "use the undo tool instead",
    "bpy.ops.workspace": "it changes the interface", "os.system": "it runs other programs", "os.popen": "it runs other programs", "os.exec": "it runs other programs", "os.spawn": "it runs other programs", "os.kill": "it stops other programs",
    "bpy.utils.register_class": "it changes Blender itself", "bpy.app.handlers": "it leaves code running in the background", "bpy.app.timers": "it leaves code running in the background",
    "bpy.data.libraries.write": "it writes a project file", "bpy.ops.render.render": "it freezes the window until it is done. Use the render tool instead"}
MODULES = {"subprocess", "ctypes", "socket", "multiprocessing", "importlib", "urllib", "requests", "http", "ftplib", "smtplib", "webbrowser", "pty", "signal", "threading", "asyncio", "runpy", "code"}
NAMES = {"eval", "exec", "compile", "__import__", "breakpoint", "input", "exit", "quit"}
FILES = {"os.remove", "os.unlink", "os.rmdir", "os.removedirs", "os.rename", "os.replace", "os.truncate", "shutil"}
FILE_METHODS = {"write_text", "write_bytes", "unlink", "rmdir", "save", "save_render"}




# --- reading code before running it
def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id] + parts[::-1])
    return ""


def review(code):
    """-> (problems that forbid the code, reasons to ask first)"""
    tree = ast.parse(code)
    alias = {"D": "bpy.data", "C": "bpy.context"}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                alias[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom) and n.module:
            for a in n.names:
                alias[a.asname or a.name] = n.module + "." + a.name
        elif isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Attribute):
            d = _dotted(n.value)
            if d.startswith("bpy."):
                alias[n.targets[0].id] = d
    no, ask = [], []
    under = lambda name, key: name == key or name.startswith(key + ".") or (key in {"os.exec", "os.spawn"} and name.startswith(key))
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            no += ["%s is not available here" % a.name for a in n.names if a.name.split(".")[0] in MODULES]
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "").split(".")[0] in MODULES or n.level:
                no.append("%s is not available here" % (n.module or "a relative import"))
        elif isinstance(n, ast.Name) and n.id in NAMES:
            no.append("%s() is not available here" % n.id)
        elif isinstance(n, ast.Attribute) and n.attr in {"__subclasses__", "__globals__", "__builtins__", "__code__"}:
            no.append("%s is not available here" % n.attr)
        if isinstance(n, (ast.Attribute, ast.Name)):
            d = _dotted(n)
            head, _, rest = d.partition(".")
            d = alias.get(head, head) + ("." + rest if rest else "")
            for key, why in FORBIDDEN.items():
                if under(d, key):
                    no.append("%s is not allowed: %s" % (key, why))
            if any(under(d, k) for k in FILES):
                ask.append("Deletes, moves or renames files (%s)" % d)
        if isinstance(n, ast.Call):
            f = n.func
            name = _dotted(f)
            if name == "open" or name.endswith(".open"):
                mode = next((k.value for k in n.keywords if k.arg == "mode"), n.args[1] if len(n.args) > 1 else None)
                if mode is not None and not (isinstance(mode, ast.Constant) and set(str(mode.value)) <= set("rbt")):
                    ask.append("Writes to a file on disk")
            elif isinstance(f, ast.Attribute) and f.attr in FILE_METHODS:
                ask.append("Writes to a file on disk (%s)" % f.attr)
            elif name.startswith("bpy.ops.") and ("export" in name or name.endswith("_bake") or name in {"bpy.ops.image.save_as", "bpy.ops.image.save"}):
                ask.append("Writes a file with %s" % name)
            if not bpy.context.preferences.edit.use_global_undo and isinstance(f, ast.Attribute) and f.attr in {"remove", "batch_remove", "delete", "orphans_purge", "clear"}:
                ask.append("Deletes data, and undo is switched off in Blender")
    return list(dict.fromkeys(no)), list(dict.fromkeys(ask))


# --- tasks
class Cancelled(Exception):
    pass


class Task:
    def __init__(self, tool, args):
        self.tool, self.args = tool, args
        self.done, self.result = threading.Event(), None
        self.cancelled = False
        self.answer = None                                   # set by the Allow and Don't allow buttons
        self.log = None

    def finish(self, **result):
        self.result = result
        self.done.set()


def submit(tool, args):
    """Called from the bridge threads: queue the work and wait for the main thread to do it."""
    t = Task(tool, args)
    if not session.current.busy:
        return dict(ok=False, text="AI UI is not running a request")
    _inbox.put(t)
    t.done.wait()
    return t.result


def cancel_all():
    if _running[0]:
        _running[0][0].cancelled = True
    while True:
        try:
            _inbox.get_nowait().finish(ok=False, text="Stopped by the person")
        except queue.Empty:
            break


def answer(yes):
    t = session.current.confirm
    if t:
        t.answer = bool(yes)


def pump():
    """One slice of work. Called by a timer on the main thread. True while something is running."""
    if _running[0] is None:
        try:
            t = _inbox.get_nowait()
        except queue.Empty:
            return False
        _running[0] = (t, _work(t))
    t, gen = _running[0]
    s = session.current
    try:
        if t.cancelled:
            gen.throw(Cancelled())
        next(gen)
        return True
    except StopIteration as e:
        t.finish(**(e.value or dict(ok=True, text="Done")))
    except Cancelled:
        if t.log:
            t.log.update(state="denied", output="Stopped")
        t.finish(ok=False, text="Stopped by the person")
    except Exception as e:
        if t.log:
            t.log.update(state="error", output=str(e))
        t.finish(ok=False, text="%s: %s" % (type(e).__name__, e))
    if t.log and t.log.get("seconds") is None:
        t.log["seconds"] = round(time.time() - t.log["time"], 1)
    s.confirm = None
    s.progress = "Thinking"
    s.touch()
    _running[0] = None
    return True


def _confirm(t, reasons, code=""):
    s = session.current
    m = s.add("confirm", "\n".join(reasons), code=code, answer=None)
    s.confirm, s.progress = t, "Waiting for you"
    if t.log:
        t.log["state"] = "wait"
    s.scroll = 0
    try:
        while t.answer is None:
            yield
    except Cancelled:
        m["answer"] = False
        raise
    m["answer"], yes = t.answer, t.answer
    t.answer = None
    s.confirm, s.progress = None, "Working"
    if t.log:
        t.log["state"] = "run" if yes else "denied"
    s.touch()
    return yes


def _snapshot():
    return {i.session_uid: "%s '%s'" % (kind[:-1].replace("_", " "), i.name) for kind in WATCHED for i in getattr(bpy.data, kind)}


class _Limit:
    """Interrupts Python code on the main thread after some seconds."""

    def __init__(self, seconds):
        self.seconds, self.ident, self.lock, self.active = seconds, threading.main_thread().ident, threading.Lock(), True
        self.timer = threading.Timer(seconds, self.fire)
        self.timer.daemon = True

    def fire(self):
        with self.lock:
            if self.active:
                ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(self.ident), ctypes.py_object(TimeoutError))

    def __enter__(self):
        self.timer.start()

    def __exit__(self, kind, value, tb):
        with self.lock:
            self.active = False
        self.timer.cancel()


def _undo_push(message):
    v = state.view_context()
    if v and bpy.context.preferences.edit.use_global_undo:
        with bpy.context.temp_override(**v):
            bpy.ops.ed.undo_push(message=message[:60])
        return True
    return False


def _undo():
    v = state.view_context()
    if not v:
        return False
    with bpy.context.temp_override(**v):
        if not bpy.ops.ed.undo.poll():
            return False
        bpy.ops.ed.undo()
    return True


def _roll_back():
    """Return to the state before the change."""
    return _undo_push("AI: unfinished change") and _undo()


def _trace(code):
    kind, value, tb = __import__("sys").exc_info()
    rows = [f for f in traceback.extract_tb(tb) if f.filename == "<ai>"]
    src = code.split("\n")
    where = "".join("\n  line %d: %s" % (f.lineno, src[f.lineno - 1].strip() if 0 < f.lineno <= len(src) else "") for f in rows[-4:])
    msg = "it ran longer than the time limit" if kind is TimeoutError and not str(value) else str(value)
    return "%s: %s%s" % (kind.__name__, msg, where)


def _run_python(t):
    code, title = t.args.get("code", ""), (t.args.get("title") or "Change the scene").strip()
    s = session.current
    t.log = s.add("tool", title, code=code, state="run")
    s.progress = title
    yield
    try:
        no, ask = review(code)
    except SyntaxError as e:
        t.log.update(state="error", output="SyntaxError: %s (line %s)" % (e.msg, e.lineno))
        return dict(ok=False, text=t.log["output"])
    if no:
        t.log.update(state="error", output="Refused:\n" + "\n".join(no))
        return dict(ok=False, text="Refused before running. " + "; ".join(no))
    allowed = False
    p = state.prefs()
    if ask or p.confirm == 'ALWAYS':
        if not (yield from _confirm(t, ask or ["You asked to approve every change: " + title], code)):
            t.log["output"] = "You did not allow this"
            return dict(ok=False, text="The person did not allow this. Do not try another way; ask what they prefer.")
        allowed = True
    v = state.view_context()
    if v is None:
        raise RuntimeError("There is no 3D viewport on screen")
    while True:
        before, can_undo = _snapshot(), _undo_push("Before AI: " + title)
        out, error = io.StringIO(), None
        import math
        import mathutils
        ns = {"__name__": "__ai__", "bpy": bpy, "math": math, "mathutils": mathutils, "Vector": mathutils.Vector, "Matrix": mathutils.Matrix, "Euler": mathutils.Euler, "D": bpy.data, "C": bpy.context}
        try:
            v = state.view_context()
            with contextlib.redirect_stdout(out), bpy.context.temp_override(**v), _Limit(p.time_limit):
                exec(compile(code, "<ai>", "exec"), ns)
            steps = ns.get("steps")
            if inspect.isgeneratorfunction(steps):           # long work in slices: the viewport stays alive
                g = steps()
                while True:
                    if t.cancelled:
                        raise Cancelled()
                    v = state.view_context()
                    with contextlib.redirect_stdout(out), bpy.context.temp_override(**v), _Limit(p.time_limit):
                        try:
                            note = next(g)
                        except StopIteration:
                            break
                    if note is not None:
                        s.progress = str(note)[:60]
                    yield
        except Cancelled:
            _roll_back()
            raise
        except BaseException as e:                           # SystemExit from AI code must not close Blender
            if isinstance(e, GeneratorExit):
                raise
            error = _trace(code)
        text = out.getvalue()
        text = text if len(text) <= MAX_OUTPUT else text[:MAX_OUTPUT] + "\n… output cut"
        if error:
            back = _roll_back()
            t.log.update(state="error", output=(text + "\n" if text else "") + error)
            return dict(ok=False, text="%sFailed: %s\n%s" % (("Output before the error:\n" + text + "\n") if text else "", error, "The scene was put back as it was before this call." if back else "Undo is not available, so part of the change may remain."))
        after = _snapshot()
        lost = [n for uid, n in before.items() if uid not in after and uid not in _made]
        if lost and not allowed and can_undo:
            _roll_back()
            yield
            if not (yield from _confirm(t, ["Removes %d existing item%s:" % (len(lost), "" if len(lost) == 1 else "s")] + ["•  " + n for n in lost[:8]] + (["…"] if len(lost) > 8 else []), code)):
                t.log["output"] = "You did not allow this. Nothing was changed"
                return dict(ok=False, text="The person did not allow removing: %s. The scene is unchanged. Do not try another way; ask what they prefer." % ", ".join(lost[:12]))
            allowed = True
            continue                                         # run again, now with permission
        _made.update(uid for uid in after if uid not in before)
        bpy.context.view_layer.update()
        _undo_push("AI: " + title)
        new = [n for uid, n in after.items() if uid not in before and n.startswith("object")]
        note = ("\nNew objects: " + ", ".join(n[7:] for n in new[:30])) if new else ""
        t.log.update(state="ok", output=text + note if text or note else "Done")
        state.redraw()
        return dict(ok=True, text=(text or "Done, no output.") + note)


IMPORTERS = {"glb": "import_scene.gltf", "gltf": "import_scene.gltf", "fbx": "import_scene.fbx", "obj": "wm.obj_import", "stl": "wm.stl_import", "ply": "wm.ply_import", "usd": "wm.usd_import", "usda": "wm.usd_import", "usdc": "wm.usd_import", "usdz": "wm.usd_import", "abc": "wm.alembic_import"}
EXPORTERS = {"glb": "export_scene.gltf", "gltf": "export_scene.gltf", "fbx": "export_scene.fbx", "obj": "wm.obj_export", "stl": "wm.stl_export", "ply": "wm.ply_export", "usd": "wm.usd_export", "usdc": "wm.usd_export", "usdz": "wm.usd_export", "abc": "wm.alembic_export"}
SELECTED = {"glb": "use_selection", "gltf": "use_selection", "fbx": "use_selection", "obj": "export_selected_objects", "stl": "export_selected_objects", "ply": "export_selected_objects", "usd": "selected_objects_only", "usdc": "selected_objects_only", "usdz": "selected_objects_only", "abc": "selected"}


def _operator(path):
    a, b = path.split(".")
    return getattr(getattr(bpy.ops, a), b)


def _full_path(p):
    p = os.path.expanduser(p)
    if p.startswith("//") or not os.path.isabs(p):
        base = os.path.dirname(bpy.data.filepath) or os.path.expanduser("~/Desktop")
        p = os.path.join(base, p.lstrip("/"))
    return os.path.normpath(p)


def _import(t):
    path = _full_path(t.args.get("path", ""))
    kind = os.path.splitext(path)[1].lower().lstrip(".")
    t.log = session.current.add("tool", "Import " + os.path.basename(path), state="run")
    yield
    if kind not in IMPORTERS:
        raise ValueError("Cannot import .%s files. Supported: %s" % (kind, ", ".join(IMPORTERS)))
    if not os.path.isfile(path):
        raise ValueError("No file at %s" % path)
    before = _snapshot()
    _undo_push("Before AI: import")
    with bpy.context.temp_override(**state.view_context()):
        _operator(IMPORTERS[kind])(filepath=path)
    after = _snapshot()
    _made.update(u for u in after if u not in before)
    _undo_push("AI: import")
    new = [n[7:] for u, n in after.items() if u not in before and n.startswith("object")]
    t.log.update(state="ok", output=path + "\nNew objects: " + ", ".join(new[:30]))
    return dict(ok=True, text="Imported %d objects: %s" % (len(new), ", ".join(new[:60])))


def _export(t):
    path, names = _full_path(t.args.get("path", "")), t.args.get("objects") or []
    kind = os.path.splitext(path)[1].lower().lstrip(".")
    t.log = session.current.add("tool", "Export " + os.path.basename(path), state="run")
    yield
    if kind not in EXPORTERS:
        raise ValueError("Cannot export .%s files. Supported: %s" % (kind, ", ".join(EXPORTERS)))
    if not os.path.isdir(os.path.dirname(path)):
        raise ValueError("The folder %s does not exist" % os.path.dirname(path))
    if os.path.exists(path) and not (yield from _confirm(t, ["Replaces an existing file:", path])):
        t.log["output"] = "You did not allow replacing the file"
        return dict(ok=False, text="The person did not allow replacing %s. Ask for another name." % path)
    layer = bpy.context.view_layer
    old, active = [o for o in layer.objects if o.select_get()], layer.objects.active
    only = bool(names) or not t.args.get("whole_scene")
    if names:
        missing = [n for n in names if n not in layer.objects]
        if missing:
            raise ValueError("Not in the scene: " + ", ".join(missing[:10]))
        for o in old:
            o.select_set(False)
        for n in names:
            layer.objects[n].select_set(True)
        layer.objects.active = layer.objects[names[0]]
    elif only and not old:
        raise ValueError("Nothing is selected")
    try:
        args = {"filepath": path, SELECTED[kind]: only}
        if kind in {"glb", "gltf"}:
            args["export_format"] = 'GLB' if kind == "glb" else 'GLTF_SEPARATE'
        with bpy.context.temp_override(**state.view_context()):
            _operator(EXPORTERS[kind])(**args)
    finally:
        if names:
            for n in names:
                layer.objects[n].select_set(False)
            for o in old:
                o.select_set(True)
            layer.objects.active = active
    size = os.path.getsize(path) / 1e6
    t.log.update(state="ok", output="%s\n%.2f MB" % (path, size))
    return dict(ok=True, text="Exported to %s (%.2f MB)" % (path, size))


FORMATS = {"png": 'PNG', "jpg": 'JPEG', "jpeg": 'JPEG', "webp": 'WEBP', "tif": 'TIFF', "tiff": 'TIFF', "exr": 'OPEN_EXR'}


def _free_name(path):
    """The path itself, or the next free one: a render never replaces a file."""
    base, end = os.path.splitext(path)
    n = 2
    while os.path.exists(path) and not (os.path.isdir(path) and not os.listdir(path)):       # an empty folder is free
        path = "%s_%d%s" % (base, n, end)
        n += 1
    return path


def _prepare_render(folder, job):
    """A copy of the project as it is now, unsaved changes included. The project, its name and its unsaved mark stay as they are."""
    for n, i in enumerate(i for i in bpy.data.images if i.is_dirty and i.has_data and i.type != 'RENDER_RESULT'):
        px = np.empty(len(i.pixels), np.float32)
        i.pixels.foreach_get(px)
        job["pixels"][i.name] = os.path.join(folder, "%d.npy" % n)
        np.save(job["pixels"][i.name], px)
    copy = os.path.join(folder, "scene.blend")
    with bpy.context.temp_override(**state.view_context()):
        bpy.ops.wm.save_as_mainfile(filepath=copy, copy=True, check_existing=False)
    with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as f:
        json.dump(job, f)
    command = [bpy.app.binary_path, "-b", "--factory-startup"] + (["--enable-autoexec"] if bpy.context.preferences.filepaths.use_scripts_auto_execute else [])
    return command + [copy, "--python-exit-code", "4", "-P", os.path.join(os.path.dirname(__file__), "bridge", "render_job.py"), "--", os.path.join(folder, "job.json")]


def _render(t):
    """Renders in a hidden Blender, so the window stays usable and Stop works at once."""
    a, scene, s = t.args, bpy.context.scene, session.current
    first, last = a.get("first_frame"), a.get("last_frame")
    moving = last is not None
    path = _full_path(str(a.get("path") or "render"))
    kind = os.path.splitext(path)[1].lower().lstrip(".")
    if not kind and not moving:
        path, kind = path + ".png", "png"
    t.log = s.add("tool", "Render " + os.path.basename(path), state="run")
    yield
    camera = str(a.get("camera") or "")
    if camera and (camera not in scene.objects or scene.objects[camera].type != 'CAMERA'):
        raise ValueError("There is no camera called %s in this scene" % camera)
    if not camera and not scene.camera:
        raise ValueError("The scene has no camera")
    if not moving and kind not in FORMATS:
        raise ValueError("Cannot render to .%s. Supported: %s" % (kind, ", ".join(FORMATS)))
    if moving and kind:
        raise ValueError("Frames are written as numbered PNG pictures into a folder: give a folder name without an extension")
    if not os.path.isdir(os.path.dirname(path)):
        raise ValueError("The folder %s does not exist" % os.path.dirname(path))
    first = scene.frame_current if first is None else int(first)
    if moving and int(last) < first:
        raise ValueError("last_frame is before first_frame")
    path = _free_name(path)
    t.log["text"] = "Render " + os.path.basename(path)
    size = [max(4, min(16384, int(a[k]))) if a.get(k) else 0 for k in ("width", "height")]
    what = "%d frames into the folder" % (int(last) - first + 1) if moving else "a picture to"
    # a render only ever adds a new file, so it asks only when the person wants to approve everything
    if state.prefs().confirm == 'ALWAYS' and not (yield from _confirm(t, ["Renders %s:" % what, path])):
        t.log["output"] = "You did not allow this"
        return dict(ok=False, text="The person did not allow this render. Do not try another way; ask what they prefer.")
    s.progress = "Preparing the render"
    yield
    from . import operators
    folder = tempfile.mkdtemp(prefix="render-", dir=operators.private_folder())
    process, start = None, time.time()
    try:
        cycles = bpy.context.preferences.addons.get("cycles")
        out = os.path.join(folder, "frame_####" if moving else "picture." + kind)
        job = dict(scene=scene.name, camera=camera, width=size[0], height=size[1], samples=max(0, min(16384, int(a.get("samples") or 0))), first=first, last=int(last) if moving else None,
                   format=FORMATS.get(kind, 'PNG'), out=out, pixels={}, cycles=cycles.preferences.compute_device_type if cycles and scene.cycles.device == 'GPU' else 'NONE')
        command = _prepare_render(folder, job)
        log = os.path.join(folder, "log.txt")
        with open(log, "wb") as f:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        seen = 0.0
        while process.poll() is None:
            if time.time() - seen > .5:
                seen = time.time()
                with open(log, "rb") as f:
                    f.seek(max(0, os.path.getsize(log) - 4000))
                    tail = f.read().decode("utf-8", "replace")
                if moving:
                    done = sum(n.startswith("frame_") for n in os.listdir(folder))
                    s.progress = "Rendering frame %d of %d" % (min(done + 1, int(last) - first + 1), int(last) - first + 1)
                else:
                    n = re.findall(r"PROGRESS (\d+)/(\d+)", tail)
                    s.progress = "Rendering %d%%" % (100 * int(n[-1][0]) / max(1, int(n[-1][1]))) if n and int(n[-1][0]) > 1 else "Rendering"
            yield
        with open(log, encoding="utf-8", errors="replace") as f:
            text = f.read()
        if process.returncode or "RENDER_JOB_DONE" not in text:
            raise RuntimeError("The render stopped with code %s\n%s" % (process.returncode, "\n".join(text.strip().split("\n")[-8:])))
        if moving:
            os.makedirs(path, exist_ok=True)
            files = sorted(n for n in os.listdir(folder) if n.startswith("frame_"))
            for n in files:
                shutil.move(os.path.join(folder, n), os.path.join(path, n))
            told = "%s\n%d frames" % (path, len(files))
        else:
            path = _free_name(path)                          # someone may have saved there meanwhile
            shutil.move(out, path)
            told = "%s\n%.1f MB" % (path, os.path.getsize(path) / 1e6)
        told += ", rendered in %d s" % (time.time() - start)
        t.log.update(state="ok", output=told)
        return dict(ok=True, text="Rendered to " + told)
    finally:                                                 # also when the person presses Stop
        if process and process.poll() is None:
            process.kill()
            process.wait(5)
        shutil.rmtree(folder, ignore_errors=True)


def _look(t):
    view = "camera" if t.args.get("view") == "camera" else "current"
    t.log = session.current.add("tool", "Look through the camera" if view == "camera" else "Look at the viewport", state="run")
    session.current.progress = "Looking at the scene"
    r = yield from scene_context.capture(view)
    t.log.update(state="ok", output=r["note"])
    return dict(ok=True, text=r["note"] + ". " + scene_context.view_line(), image=r["image"])


def _reference(t):
    from . import attach
    all_of_them = attach.pictures()
    n = int(t.args.get("number") or len(all_of_them))
    if not 1 <= n <= len(all_of_them):
        raise ValueError("There is no reference picture %d. This conversation has %d" % (n, len(all_of_them)))
    r = all_of_them[n - 1]
    t.log = session.current.add("tool", "Look at " + r["name"], state="run")
    session.current.progress = "Looking at your picture"
    yield
    if not os.path.isfile(r["file"]):
        raise ValueError("The copy of this picture is gone. Ask the person to add it again")
    with open(r["file"], "rb") as f:
        data = base64.b64encode(f.read()).decode()
    text = "Reference picture %d, %d x %d. To use it as a texture, load %s" % (n, *r["size"], r["source"] if os.path.isfile(r["source"]) else r["file"])
    t.log.update(state="ok", output="%d x %d" % tuple(r["size"]))
    return dict(ok=True, text=text, image=data)


def _read(t, title, fn):
    t.log = session.current.add("tool", title, state="run")
    session.current.progress = title
    yield
    text = json.dumps(fn(), ensure_ascii=False, separators=(",", ":"))
    t.log.update(state="ok", output=text[:1500] + ("…" if len(text) > 1500 else ""))
    return dict(ok=True, text=text)


def _undo_tool(t):
    t.log = session.current.add("tool", "Undo the last change", state="run")
    yield
    ok = _undo()
    t.log.update(state="ok" if ok else "error", output="Undone" if ok else "Nothing to undo")
    state.redraw()
    return dict(ok=ok, text="Undone" if ok else "Nothing to undo")


def _work(t):
    a, n = t.args, t.tool
    if n == "run_python":
        return (yield from _run_python(t))
    if n == "get_scene":
        return (yield from _read(t, "Read the scene", lambda: scene_context.scene_info(str(a.get("name_contains") or ""), str(a.get("type") or ""), str(a.get("collection") or ""), a.get("limit") or 80)))
    if n == "get_object":
        return (yield from _read(t, "Inspect " + str(a.get("name", "")), lambda: scene_context.object_info(str(a.get("name", "")))))
    if n == "look_at_viewport":
        return (yield from _look(t))
    if n == "render":
        return (yield from _render(t))
    if n == "look_at_reference":
        return (yield from _reference(t))
    if n == "import_file":
        return (yield from _import(t))
    if n == "export_file":
        return (yield from _export(t))
    if n == "undo":
        return (yield from _undo_tool(t))
    raise ValueError("Unknown tool %r" % n)
