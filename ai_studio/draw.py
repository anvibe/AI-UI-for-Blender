"""Small 2D drawing helpers (gpu + blf), shared by the toolbar and the chat."""
import json
import math
import os

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader

FONT, MONO = 0, 1
with open(os.path.join(os.path.dirname(__file__), "icons", "icons.json"), encoding="utf-8") as _f:
    _RAW = json.load(_f)
_FLAT, _LINE = [None], [None]


def scale():
    return bpy.context.preferences.system.ui_scale


def accent():
    """Blender's own colours for a selected tool: box and icon. Follows the person's theme."""
    c = bpy.context.preferences.themes[0].user_interface.wcol_toolbar_item
    return tuple(c.inner_sel), (*c.text_sel, 1.0)


def _strokes(raw):
    out = []
    for s in raw:
        if s[0] == "e":                                     # ellipse: centre, radii
            out.append([(s[1] + s[3] * math.cos(i / 32 * math.tau), s[2] + s[4] * math.sin(i / 32 * math.tau)) for i in range(33)])
        elif s[0] == "a":                                   # arc: centre, radius, start and end angle
            a, b = math.radians(s[4]), math.radians(s[5])
            out.append([(s[1] + s[3] * math.cos(a + (b - a) * i / 28), s[2] + s[3] * math.sin(a + (b - a) * i / 28)) for i in range(29)])
        else:
            out.append([tuple(p) for p in s])
    return out


ICONS = {name: _strokes(raw) for name, raw in _RAW.items()}


def _flat():
    if _FLAT[0] is None:
        _FLAT[0] = gpu.shader.from_builtin('UNIFORM_COLOR')
    return _FLAT[0]


def _line():
    if _LINE[0] is None:
        _LINE[0] = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    return _LINE[0]


def lines(strokes, color, width=1.4):
    sh = _line()
    gpu.state.blend_set('ALPHA')
    sh.bind()
    sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    sh.uniform_float("lineWidth", width)
    sh.uniform_float("color", color)
    for pts in strokes:
        batch_for_shader(sh, 'LINE_STRIP', {"pos": [(p[0], p[1], 0.0) for p in pts]}).draw(sh)


def _outline(x, y, w, h, r):
    r = max(0.0, min(r, w / 2, h / 2))
    if r < .5:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    pts = []
    for cx, cy, a0 in ((x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180), (x + w - r, y + r, 270)):
        pts += [(cx + r * math.cos(math.radians(a0 + i * 15)), cy + r * math.sin(math.radians(a0 + i * 15))) for i in range(7)]
    return pts


def rect(x, y, w, h, color, radius=0.0, border=None):
    """Filled box, lower left corner at x, y."""
    pts = _outline(x, y, w, h, radius)
    sh = _flat()
    gpu.state.blend_set('ALPHA')
    sh.bind()
    sh.uniform_float("color", color)
    batch_for_shader(sh, 'TRIS', {"pos": pts}, indices=[(0, i, i + 1) for i in range(1, len(pts) - 1)]).draw(sh)
    if border:
        lines([pts + pts[:1]], border, 1.0)
    elif radius:
        lines([pts + pts[:1]], color, 1.0)                   # softens the rounded corners


def icon(name, cx, cy, size, color, width=None):
    k = size / 24
    lines([[(cx + (px - 12) * k, cy + (py - 12) * k) for px, py in s] for s in ICONS[name]], color, width or max(1.2, 1.35 * scale()))


def text(x, y, s, size, color, font=FONT):
    blf.size(font, size)
    blf.color(font, *color)
    blf.position(font, x, y, 0)
    blf.draw(font, s)


def text_width(s, size, font=FONT):
    blf.size(font, size)
    return blf.dimensions(font, s)[0]


def wrap(s, size, width, font=FONT):
    """Split text into lines that fit a width; long words are broken."""
    blf.size(font, size)
    fits = lambda t: blf.dimensions(font, t)[0] <= width
    out = []
    for para in s.replace("\t", "    ").split("\n"):
        if fits(para):
            out.append(para)
            continue
        indent = para[:len(para) - len(para.lstrip(" "))]
        cur = None
        for word in para.split(" "):
            trial = word if cur is None else cur + " " + word
            if fits(trial):
                cur = trial
                continue
            if cur is not None and cur.strip():
                out.append(cur)
            word = indent + word
            while not fits(word) and len(word) > 1:
                n = max(1, int(len(word) * width / max(1.0, blf.dimensions(font, word)[0])))
                while n > 1 and not fits(word[:n]):
                    n -= 1
                out.append(word[:n])
                word = word[n:]
            cur = word
        out.append(cur or "")
    return out


def ellipsis(s, size, width, font=FONT):
    if text_width(s, size, font) <= width:
        return s
    while s and text_width(s + "…", size, font) > width:
        s = s[:-1]
    return s + "…"
