"""The conversation: messages, status and history on disk. No Blender data in here, so undo and file changes never touch it."""
import json
import os
import time
import uuid

import bpy

KEEP_LOG = 20000                        # characters kept per execution log


class Session:
    def __init__(self):
        self.version = 0                # changes whenever something must be redrawn
        self.scroll = 0.0
        self.open_logs = set()
        self.confirm = None             # execution task waiting for a yes or no
        self.busy = False
        self.started = 0.0
        self.progress = ""
        self.status = {}                # provider -> (state, text)
        self.new()

    def touch(self):
        self.version += 1

    def new(self):
        self.id = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.messages = []
        self.provider_sessions = {}     # provider -> its own conversation id
        self.queue = []                 # written while the AI works; sent one by one when it is done
        self.scroll = 0.0
        self.open_logs = set()
        self.touch()

    def add(self, role, text="", **extra):
        m = dict(role=role, text=text, time=time.time(), **extra)
        self.messages.append(m)
        self.touch()
        return m

    def title(self):
        return next((m["text"].strip().split("\n")[0][:60] for m in self.messages if m["role"] == "user"), "New conversation")

    # --- disk
    @staticmethod
    def folder(name="conversations"):
        return bpy.utils.extension_path_user(__package__, path=name, create=True)

    def save(self):
        if not any(m["role"] == "user" for m in self.messages):
            return
        for m in self.messages:
            for k in ("output", "code"):
                if len(m.get(k) or "") > KEEP_LOG:
                    m[k] = m[k][:KEEP_LOG] + "\n…"
        p = os.path.join(self.folder(), self.id + ".json")
        with open(p + ".tmp", "w", encoding="utf-8") as f:
            json.dump(dict(id=self.id, title=self.title(), messages=self.messages, provider_sessions=self.provider_sessions), f, ensure_ascii=False)
        os.replace(p + ".tmp", p)

    def load(self, ident):
        with open(os.path.join(self.folder(), os.path.basename(ident) + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        self.new()
        self.id, self.messages, self.provider_sessions = d["id"], d["messages"], d.get("provider_sessions", {})
        self.touch()

    def delete(self, ident):
        p = os.path.join(self.folder(), os.path.basename(ident) + ".json")
        if os.path.exists(p):
            os.remove(p)

    def past(self, limit=15):
        out = []
        folder = self.folder()
        for n in sorted((n for n in os.listdir(folder) if n.endswith(".json")), reverse=True)[:limit]:
            try:
                with open(os.path.join(folder, n), encoding="utf-8") as f:
                    out.append((n[:-5], json.load(f).get("title", "")))
            except (OSError, ValueError):
                continue
        return out


current = Session()
