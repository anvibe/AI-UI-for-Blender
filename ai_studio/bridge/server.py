"""The bridge between Blender and the AI.

Inside Blender, Bridge listens on 127.0.0.1 with a random port and a random key that lives in a private file for this Blender window.
Started as a program by Claude Code or Codex, this file is a small MCP server (standard input and output) that passes tool calls to that bridge.
It uses only Python's standard library, and never sees any sign-in."""
import hmac
import json
import os
import secrets
import socket
import sys
import threading

LIMIT = 64 * 1024 * 1024
_text = lambda d: {"type": "string", "description": d}
TOOLS = [
    dict(name="get_scene", description="Overview of the open Blender scene: units, frame range, collections, selection, camera, and objects with position and size. Use the filters on large scenes.",
         inputSchema=dict(type="object", properties=dict(name_contains=_text("Only objects whose name contains this"), type=_text("Only this type: MESH, LIGHT, CAMERA, ARMATURE, CURVE, EMPTY"),
                                                         collection=_text("Only objects in this collection"), limit=dict(type="integer", description="Most objects to list, 1 to 400. Default 80")))),
    dict(name="get_object", description="Everything about one object: transform, bounds, mesh, modifiers, materials, bones, animation, camera or light settings.",
         inputSchema=dict(type="object", properties=dict(name=_text("Exact object name")), required=["name"])),
    dict(name="run_python", description="Run Blender Python in the open scene. One undo step; rolled back if it fails. Printed text is returned. For long work define a generator `def steps():` that yields between parts.",
         inputSchema=dict(type="object", properties=dict(title=_text("What this does, in a few plain words, shown to the person"), code=_text("The Python code")), required=["title", "code"])),
    dict(name="look_at_viewport", description="A picture of the 3D viewport as the person sees it, or through the scene camera.",
         inputSchema=dict(type="object", properties=dict(view=dict(type="string", enum=["current", "camera"], description="Default: current")))),
    dict(name="look_at_reference", description="A reference picture the person attached to the chat. They are numbered in the order they were added.",
         inputSchema=dict(type="object", properties=dict(number=dict(type="integer", description="Which picture. Default: the newest")))),
    dict(name="render", description="Render a finished picture, or a range of frames, to disk with the scene's own look. It runs beside Blender, so the person can keep working. The settings here apply to this render only; the scene keeps its own. There is no time limit, so render once, directly at the size and quality asked for. An existing file is never replaced: a number is added to the name.",
         inputSchema=dict(type="object", properties=dict(path=_text("File name or path: png, jpg, webp, tif or exr. A bare name is saved next to the project. For frames: a folder name"), camera=_text("Exact name of the camera. Default: the scene's camera at that frame"),
                                                         width=dict(type="integer", description="Pixels. Default: the scene's size"), height=dict(type="integer", description="Pixels"), samples=dict(type="integer", description="Default: the scene's setting"),
                                                         first_frame=dict(type="integer", description="Default: the current frame"), last_frame=dict(type="integer", description="Give this only to render a range of frames")), required=["path"])),
    dict(name="import_file", description="Import a GLB, FBX, OBJ, STL, PLY, USD or Alembic file into the scene.", inputSchema=dict(type="object", properties=dict(path=_text("File path")), required=["path"])),
    dict(name="export_file", description="Export the selection, the named objects or the whole scene. The extension picks the format: glb, gltf, fbx, obj, stl, ply, usd, abc. A bare name is saved next to the project.",
         inputSchema=dict(type="object", properties=dict(path=_text("File path or name"), objects=dict(type="array", items={"type": "string"}, description="Object names. Default: the selection"),
                                                         whole_scene=dict(type="boolean", description="Export everything")), required=["path"])),
    dict(name="undo", description="Undo the last change in Blender.", inputSchema=dict(type="object", properties={})),
]
NAMES = [t["name"] for t in TOOLS]


class Bridge:
    """Runs inside Blender. handler(tool, args) may block; it is called on a thread of its own."""

    def __init__(self, folder, handler):
        self.handler, self.key = handler, secrets.token_hex(32)
        self.path = os.path.join(folder, "bridge-%d.json" % os.getpid())
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(4)
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(dict(port=self.socket.getsockname()[1], key=self.key), f)
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                c, _ = self.socket.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _serve(self, c):
        with c, c.makefile("rwb") as f:
            c.settimeout(10)
            try:
                hello = json.loads(f.readline(4096) or b"{}")
                if not hmac.compare_digest(str(hello.get("key", "")).encode(), self.key.encode()):
                    return
                c.settimeout(None)
                f.write(b'{"ok":true}\n')
                f.flush()
                while True:
                    line = f.readline(LIMIT)
                    if not line:
                        return
                    q = json.loads(line)
                    if q.get("tool") not in NAMES:
                        r = dict(ok=False, text="Unknown tool")
                    else:
                        r = self.handler(q["tool"], q.get("args") or {})
                    f.write(json.dumps(r).encode() + b"\n")
                    f.flush()
            except (OSError, ValueError):
                return

    def close(self):
        try:
            self.socket.close()
        finally:
            if os.path.exists(self.path):
                os.remove(self.path)


def call(link, tool, args):
    f = link.get("file")
    if f is None:
        with open(link["path"], encoding="utf-8") as d:
            d = json.load(d)
        s = socket.create_connection(("127.0.0.1", d["port"]), 10)
        s.settimeout(None)
        f = s.makefile("rwb")
        f.write(json.dumps({"key": d["key"]}).encode() + b"\n")
        f.flush()
        if not f.readline():
            raise OSError("Blender refused the connection")
        link["file"] = f
    f.write(json.dumps(dict(tool=tool, args=args)).encode() + b"\n")
    f.flush()
    line = f.readline(LIMIT)
    if not line:
        link["file"] = None
        raise OSError("Blender closed the connection")
    return json.loads(line)


def main(path):
    """MCP over standard input and output, one JSON message per line."""
    link = {"path": path}
    say = lambda m: (sys.stdout.write(json.dumps(m) + "\n"), sys.stdout.flush())
    for line in sys.stdin:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if not isinstance(m, dict) or "id" not in m or "method" not in m:
            continue
        kind, p, r = m["method"], m.get("params") or {}, None
        if kind == "initialize":
            r = dict(protocolVersion=p.get("protocolVersion", "2025-06-18"), capabilities={"tools": {}}, serverInfo=dict(name="blender", version="0.1.0"))
        elif kind == "ping":
            r = {}
        elif kind == "tools/list":
            r = dict(tools=TOOLS)
        elif kind == "tools/call":
            try:
                a = call(link, p.get("name"), p.get("arguments") or {})
            except (OSError, ValueError) as e:
                a = dict(ok=False, text="Blender is not reachable: %s" % e)
            content = [dict(type="text", text=a.get("text", ""))]
            if a.get("image"):
                content.append(dict(type="image", data=a["image"], mimeType="image/png"))
            r = dict(content=content, isError=not a.get("ok"))
        say(dict(jsonrpc="2.0", id=m["id"], result=r) if r is not None else dict(jsonrpc="2.0", id=m["id"], error=dict(code=-32601, message="Not supported: " + kind)))


if __name__ == "__main__" and len(sys.argv) == 3 and sys.argv[1] == "--bridge":
    main(sys.argv[2])
