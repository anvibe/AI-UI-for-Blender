"""The model menu: which models each AI offers, which one is chosen, and the name of the one that really answers."""
import json
import os
import re

import bpy

from . import bridge, state

# id, name, what it is for, the first Claude Code version known to accept it
CLAUDE = (("claude-fable-5-2", "Fable 5.2", "The most capable, slower and uses more of your plan", (2, 1, 290)),
          ("claude-opus-5-6", "Opus 5.6", "For building and changing complex scenes", (0,)),
          ("claude-sonnet-5-6", "Sonnet 5.6", "For everyday requests", (0,)),
          ("claude-haiku-5-5", "Haiku 5.5", "For quick, simple questions", (0,)))
LABEL = {"claude": "Claude", "codex": "Codex"}
_numbers, _items, _codex = {}, [], [0.0, []]
_look = dict(narrow=False, loading=False)
_real = {}                                                   # the model behind "default", as the AI reported it


def nice(model):
    """claude-opus-4-8-20260101 -> Opus 4.8, gpt-6.3-astra -> 6.3 Astra"""
    m = re.match(r"claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?!\d)", model)
    if m:
        return m[1].capitalize() + " " + m[2] + ("." + m[3] if m[3] else "")
    return re.sub(r"^gpt[- ]", "", model, flags=re.I).replace("-", " ").title() or model


def offered(name):
    if name == "claude":
        exe = bridge._found.get("claude")                    # already looked up by the status check; never wait for it here
        have = bridge.version(exe) if exe and not state.prefs().claude_path else (0,)
        return [(i, n, d) for i, n, d, need in CLAUDE if have >= need]
    path = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "models_cache.json")
    try:                                                     # the list Codex keeps for its own menu
        when = os.path.getmtime(path)
        if when != _codex[0]:
            with open(path, encoding="utf-8") as f:
                found = [m for m in json.load(f)["models"] if m.get("visibility") == "list"]
            _codex[:] = [when, [(m["slug"], nice(m["slug"]), m.get("description") or m.get("display_name") or m["slug"]) for m in sorted(found, key=lambda m: m.get("priority", 99))[:8]]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        _codex[:] = [0.0, []]
    return _codex[1]


def chosen(name):
    return getattr(state.prefs(), name + "_model").strip()


def shown(name):
    """What the button says."""
    m = chosen(name) or _real.get(name)
    return nice(m) if m else "Default"


def _number(key):
    return _numbers.setdefault(key, len(_numbers) + 1)


def items(self, context):
    current = context.window_manager.ai_studio_provider
    out = []
    for name in LABEL if _look["narrow"] else (current,):
        if _look["narrow"]:
            out.append(("", LABEL[name], ""))
        real = _real.get(name)
        out.append((name + "|", "Default (%s)" % nice(real) if real else "Default", "The model %s picks by itself" % ("Claude Code" if name == "claude" else "Codex"), 'NONE', _number(name + "|")))
        listed = offered(name)
        mine = chosen(name)
        if mine and mine not in [i for i, _, _ in listed]:
            listed = [(mine, nice(mine), "Set in the add-on preferences")] + listed
        out += [(name + "|" + i, n, d, 'NONE', _number(name + "|" + i)) for i, n, d in listed]
    _items[:] = out                                          # Blender needs these texts to stay alive
    return _items


def _get(self):
    name = self.ai_studio_provider
    return _number(name + "|" + chosen(name))


def _set(self, value):
    key = next((k for k, n in _numbers.items() if n == value), None)
    if key:
        name, model = key.split("|", 1)
        self.ai_studio_provider = name
        setattr(state.prefs(), name + "_model", model)
        state.redraw('chat')


def answered(name, model):
    """The AI said which model it is. Remember it when the choice was left to the AI."""
    if model and not chosen(name) and _real.get(name) != model:
        _real[name] = model
        remember()


# --- kept in a small file of our own, because Blender only stores preferences when it closes normally
def _file():
    from . import operators
    return os.path.join(operators.private_folder(), "models.json")


def remember():
    if _look["loading"]:
        return
    try:
        with open(_file(), "w", encoding="utf-8") as f:
            json.dump(dict(chosen={n: chosen(n) for n in LABEL}, real=_real), f)
    except OSError:
        pass


def draw(layout, narrow, enabled):
    """The button. In a narrow panel it also holds the choice between Claude and Codex."""
    _look["narrow"] = narrow
    wm = bpy.context.window_manager
    row = layout.row(align=True)
    row.enabled = enabled
    row.ui_units_x = 4.3 if narrow else 4.6
    row.prop_menu_enum(wm, "ai_studio_model", text=shown(wm.ai_studio_provider))


def register():
    bpy.types.WindowManager.ai_studio_model = bpy.props.EnumProperty(name="Model", description="The model that answers. Applies from your next message", items=items, get=_get, set=_set, options={'SKIP_SAVE'})
    try:
        with open(_file(), encoding="utf-8") as f:
            d = json.load(f)
        _real.update({n: str(m) for n, m in d.get("real", {}).items() if n in LABEL})
        _look["loading"] = True
        for n, m in d.get("chosen", {}).items():
            if n in LABEL and not chosen(n):
                setattr(state.prefs(), n + "_model", str(m))
    except (OSError, ValueError, AttributeError):
        pass
    finally:
        _look["loading"] = False


def unregister():
    del bpy.types.WindowManager.ai_studio_model
    _real.clear()
