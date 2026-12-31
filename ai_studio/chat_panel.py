"""The chat column. The conversation is drawn by us; the prompt box is a real Blender text editor, which gives true multiline editing."""
import time

import blf
import bpy

from . import attach, draw, models, selection, session, state, workspace

INK, SOFT, DIM = (.90, .90, .91, 1), (.68, .68, .70, 1), (.47, .47, .49, 1)
CARD, CODE, EDGE, HOVER = (.150, .150, .156, 1), (.075, .075, .080, 1), (1, 1, 1, .08), (1, 1, 1, .06)
RED, GREEN, AMBER = (.93, .47, .44, 1), (.55, .78, .58, 1), (.90, .74, .42, 1)
IDEAS = ("Describe what is in this scene", "Improve the lighting of the scene", "Add a camera with a cinematic angle")
CHEVRON = {True: [[(-3.5, 1.8), (0, -1.8), (3.5, 1.8)]], False: [[(-1.8, 3.5), (1.8, 0), (-1.8, -3.5)]]}
_view = dict(zones=[], hover=None, height=0.0, room=0.0, copied=None)


def S():
    return session.current


def clean(line):
    """Light markdown: the chat has one font, so marks are dropped rather than shown."""
    t = line.replace("**", "").replace("__", "")
    s = t.lstrip()
    if s.startswith("#"):
        t = s.lstrip("#").strip()
    elif s[:2] in ("- ", "* "):
        t = t[:len(t) - len(s)] + "•  " + s[2:]
    return t.replace("`", "")


class Page:
    """Collects boxes, text and click zones from top to bottom, then draws them with a scroll offset."""

    def __init__(self, width):
        self.k = draw.scale()
        self.x, self.w, self.y = 14 * self.k, width - 28 * self.k, 14 * self.k
        self.items, self.zones = [], []
        self.size, self.small = 12 * self.k, 11 * self.k

    def box(self, x, y, w, h, color, radius=8, border=None):
        self.items.append(("box", y, h, x, w, color, radius * self.k, border))

    def line(self, x, y, h, s, size, color, font=draw.FONT):
        self.items.append(("text", y, h, x, s, size, color, font))

    def marks(self, x, y, strokes, color):
        self.items.append(("lines", y, 0, x, strokes, color))

    def picture(self, x, y, w, h, path):
        self.items.append(("picture", y, h, x, w, path))

    def zone(self, x, y, w, h, action, value=""):
        self.zones.append((x, y, w, h, action, value))

    def paragraph(self, s, x, w, color, size=None, font=draw.FONT, leading=1.5):
        size = size or self.size
        for t in draw.wrap(s, size, w, font):
            self.line(x, self.y, size * leading, t, size, color, font)
            self.y += size * leading

    def code(self, s, x, w, color=SOFT, limit=0):
        size, pad = 10.5 * self.k, 8 * self.k
        rows = draw.wrap(s.rstrip("\n"), size, w - pad * 2, draw.MONO)
        more = len(rows) - limit if limit and len(rows) > limit else 0
        rows = rows[:limit] if more else rows
        if more:
            rows.append("… %d more lines" % more)
        h = len(rows) * size * 1.45 + pad * 2
        self.box(x, self.y, w, h, CODE, 6)
        for i, t in enumerate(rows):
            self.line(x + pad, self.y + pad + i * size * 1.45, size * 1.45, t, size, color, draw.MONO)
        self.y += h

    def button(self, x, label, action, value="", strong=False):
        w, h = draw.text_width(label, self.size) + 24 * self.k, 26 * self.k
        box, ink = draw.accent()
        self.box(x, self.y, w, h, box if strong else CARD, 6, None if strong else (1, 1, 1, .14))
        self.line(x + 12 * self.k, self.y + 4 * self.k, 18 * self.k, label, self.size, ink if strong else INK)
        self.zone(x, self.y, w, h, action, value)
        return x + w + 8 * self.k


def add_references(p, refs, x0, width):
    """Small pictures, and the names of things pointed at, below the words of a message."""
    k = p.k
    p.y += 5 * k
    x = x0
    for r in (r for r in refs if r["kind"] == "image"):
        h = 54 * k
        w = min(h * r["size"][0] / max(1, r["size"][1]), width)
        if x > x0 and x + w > x0 + width:
            x, p.y = x0, p.y + h + 6 * k
        p.picture(x, p.y, w, h, r["file"])
        x += w + 6 * k
    if x > x0:
        x, p.y = x0, p.y + 60 * k
    objects = [r for r in refs if r["kind"] == "object"]
    for r in objects:
        s = draw.ellipsis(r["name"], p.small, width - 34 * k)
        w, h = draw.text_width(s, p.small) + 32 * k, 22 * k
        if x > x0 and x + w > x0 + width:
            x, p.y = x0, p.y + h + 6 * k
        p.box(x, p.y, w, h, (1, 1, 1, .07), 5, EDGE)
        p.marks(x + 13 * k, p.y + h / 2, [[((a - 12) * .54, (b - 12) * .54) for a, b in q] for q in draw.ICONS["select"]], SOFT)
        p.line(x + 23 * k, p.y, h, s, p.small, SOFT)
        x += w + 6 * k
    if objects:
        p.y += 26 * k


def add_message(p, i, m):
    k, role, start = p.k, m["role"], p.y
    if role == "user":
        pad = 10 * k
        y = p.y
        slot = len(p.items)
        p.y += pad - 2 * k
        p.paragraph(m["text"], p.x + pad, p.w - pad * 2, INK)
        if m.get("refs"):
            add_references(p, m["refs"], p.x + pad, p.w - pad * 2)
        p.y += pad - 2 * k
        p.items.insert(slot, ("box", y, p.y - y, p.x, p.w, CARD, 9 * k, EDGE))
    elif role == "assistant":
        for n, part in enumerate(m["text"].strip().split("```")):
            if n % 2:
                body = part.split("\n", 1)[1] if "\n" in part else part
                p.y += 4 * k
                p.code(body, p.x, p.w)
                p.y += 8 * k
            elif part.strip():
                for row in part.strip("\n").split("\n"):
                    if row.strip():
                        p.paragraph(clean(row), p.x, p.w, INK)
                    else:
                        p.y += 7 * k
    elif role == "tool":
        shown, h = i in S().open_logs, 26 * k
        done = m.get("state", "ok")
        col = {"ok": GREEN, "error": RED, "wait": AMBER, "run": SOFT}.get(done, DIM)
        p.box(p.x + 1 * k, p.y + 9 * k, 7 * k, 7 * k, col, 3.5)
        t = m.get("seconds")
        right = {"run": "running", "wait": "waiting for you", "denied": "not allowed"}.get(done, "%.1f s" % t if t is not None else "")
        rw = draw.text_width(right, p.small)
        p.line(p.x + p.w - rw - 18 * k, p.y + 4 * k, 18 * k, right, p.small, DIM)
        p.line(p.x + 17 * k, p.y + 4 * k, 18 * k, draw.ellipsis(m["text"], p.size, p.w - rw - 46 * k), p.size, SOFT)
        p.marks(p.x + p.w - 6 * k, p.y + 13 * k, CHEVRON[shown], DIM)
        p.zone(p.x - 4 * k, p.y, p.w + 8 * k, h, "log", str(i))
        p.y += h
        if shown:
            if m.get("code"):
                p.code(m["code"], p.x, p.w, limit=60)
                p.y += 5 * k
            if m.get("output"):
                p.code(m["output"], p.x, p.w, RED if done == "error" else SOFT, limit=60)
                p.y += 5 * k
            if not m.get("code") and not m.get("output"):
                p.paragraph("No details", p.x + 17 * k, p.w, DIM, p.small)
        p.y -= 6 * k
    elif role == "confirm":
        y, slot, pad = p.y, len(p.items), 12 * k
        p.y += pad - 3 * k
        p.paragraph("Allow this change?", p.x + pad, p.w - pad * 2, INK)
        p.paragraph(m["text"], p.x + pad, p.w - pad * 2, SOFT)
        p.y += 6 * k
        if m.get("code"):
            p.code(m["code"], p.x + pad, p.w - pad * 2, limit=14)
            p.y += 10 * k
        if m.get("answer") is None:
            x = p.button(p.x + pad, "Allow once", "allow", strong=True)
            p.button(x, "Don't allow", "deny")
            p.y += 26 * k + pad
        else:
            p.paragraph("Allowed" if m["answer"] else "Not allowed", p.x + pad, p.w, DIM)
            p.y += pad - 4 * k
        p.items.insert(slot, ("box", y, p.y - y, p.x, p.w, (.115, .115, .12, 1), 9 * k, (1, 1, 1, .16)))
    else:                                                    # error or notice
        y = p.y
        p.paragraph(m["text"], p.x + 12 * k, p.w - 12 * k, RED if role == "error" else SOFT)
        p.box(p.x, y + 2 * k, 2 * k, p.y - y - 4 * k, RED if role == "error" else DIM, 0)
    if role in {"user", "assistant", "error"} and m["text"].strip():
        p.zone(p.x, start, p.w, p.y - start, "message", str(i))
        p.zone(p.x + p.w - 25 * k, start + 3 * k, 22 * k, 22 * k, "copy", str(i))
    p.y += 14 * k


def add_waiting(p, i, q):
    """A message that is sent when the AI is done."""
    k, pad, y, slot = p.k, 10 * p.k, p.y, len(p.items)
    p.y += pad - 2 * k
    p.paragraph(q["text"], p.x + pad, p.w - pad * 2 - 18 * k, SOFT)
    if q["refs"]:
        add_references(p, q["refs"], p.x + pad, p.w - pad * 2)
    p.paragraph("Sent after your answer above" if S().confirm else "Sent when this is done", p.x + pad, p.w - pad * 2, DIM, p.small)
    p.y += pad - 4 * k
    p.items.insert(slot, ("box", y, p.y - y, p.x, p.w, (1, 1, 1, .02), 9 * k, EDGE))
    p.marks(p.x + p.w - 15 * k, y + 16 * k, [[(-3.5, -3.5), (3.5, 3.5)], [(-3.5, 3.5), (3.5, -3.5)]], SOFT)
    p.zone(p.x + p.w - 26 * k, y + 5 * k, 22 * k, 22 * k, "unsend", str(i))
    p.y += 10 * k


def build(width, room):
    p, s = Page(width), S()
    if not s.messages:
        p.y = max(24 * p.k, room * .30)
        p.paragraph("What should we build?", p.x, p.w, INK, 17 * p.k)
        p.y += 6 * p.k
        p.paragraph("Write below, or start with one of these.", p.x, p.w, DIM)
        p.y += 12 * p.k
        for t in IDEAS:
            h = 32 * p.k
            p.box(p.x, p.y, p.w, h, CARD, 7, EDGE)
            p.line(p.x + 11 * p.k, p.y + 7 * p.k, 18 * p.k, draw.ellipsis(t, p.size, p.w - 22 * p.k), p.size, SOFT)
            p.zone(p.x, p.y, p.w, h, "idea", t)
            p.y += h + 7 * p.k
    for i, m in enumerate(s.messages):
        add_message(p, i, m)
    if s.busy:
        dots = int(time.time() * 2.5) % 3
        for n in range(3):
            p.box(p.x + n * 9 * p.k, p.y + 7 * p.k, 5 * p.k, 5 * p.k, INK if n == dots else DIM, 2.5)
        sec = int(time.time() - s.started)
        p.line(p.x + 36 * p.k, p.y, 18 * p.k, "%s  %s" % (s.progress or "Working", "%d:%02d" % divmod(sec, 60)), p.small, DIM)
        p.y += 30 * p.k
    for i, q in enumerate(s.queue):
        add_waiting(p, i, q)
    return p


def draw_chat():
    context = bpy.context
    if not state.in_studio(context) or state.area_role(context.area) != 'chat':
        return
    r = context.region
    draw.rect(0, 0, r.width, r.height, (.092, .092, .096, 1))
    p = build(r.width, r.height)
    s = S()
    _view["height"], _view["room"] = p.y, r.height
    s.scroll = max(0.0, min(s.scroll, max(0.0, p.y - r.height)))
    top = r.height if p.y <= r.height else p.y - s.scroll    # y is measured down from here
    _view["zones"] = [(x, top - y - h, w, h, a, v) for x, y, w, h, a, v in p.zones]
    for it in p.items:
        y1 = top - it[1]
        if y1 < -4 or y1 - it[2] > r.height + 4:
            continue
        if it[0] == "box":
            draw.rect(it[3], y1 - it[2], it[4], it[2], it[5], it[6], it[7])
        elif it[0] == "text":
            draw.text(it[3], y1 - it[2] / 2 - it[5] * .36, it[4], it[5], it[6], it[7])
        elif it[0] == "picture":
            attach.draw_picture(it[5], it[3], y1 - it[2], it[4], it[2])
        else:
            draw.lines([[(it[3] + a * p.k, y1 + b * p.k) for a, b in q] for q in it[4]], it[5], 1.3 * p.k)
    h = _view["hover"]
    if h:
        for x, y, w, hh, a, v in _view["zones"]:
            if a == "copy" and v == h[1] and h[0] in {"copy", "message"}:       # shows up while the mouse is on a message
                done = _view["copied"] == v
                draw.rect(x, y, w, hh, (.21, .21, .22, 1), 5 * p.k, (1, 1, 1, .12))
                draw.icon("check" if done else "copy", x + w / 2, y + hh / 2, 13 * p.k, GREEN if done else INK if h[0] == "copy" else SOFT)
            elif (a, v) == h and a != "message":
                draw.rect(x, y, w, hh, HOVER, 7 * p.k)
    if p.y > r.height:
        bar = max(30 * p.k, r.height * r.height / p.y)
        at = (r.height - bar) * (s.scroll / (p.y - r.height))
        draw.rect(r.width - 5 * p.k, at, 3 * p.k, bar, (1, 1, 1, .20), 1.5 * p.k)


HINTS = ("Ask for anything in 3D…", "Add a crate next to the door…", "Make the light warmer…", "Animate the selected character…")
TYPE, HOLD, ERASE = 24, 4.5, 70                             # letters per second, seconds, letters per second
_hint = dict(start=0.0, text=HINTS[0], drawn=None)


def hint_at(t):
    """The hint t seconds after the box became empty -> (text, True while it is changing)."""
    spans = [len(h) / TYPE + HOLD + len(h) / ERASE + .35 for h in HINTS]
    t %= sum(spans)
    for h, span in zip(HINTS, spans):
        if t < span:
            n = len(h)
            if t < n / TYPE:
                return h[:int(t * TYPE)], True
            t -= n / TYPE
            if t < HOLD:
                return h, False
            return h[:max(0, n - int((t - HOLD) * ERASE))], True
        t -= span
    return HINTS[0], False


def animate_hint():
    """Types the hint while the box is empty. Rests while the AI works, during Play, and when there is nothing to show."""
    t = bpy.data.texts.get(state.PROMPT)
    empty = t is not None and len(t.lines) == 1 and not t.lines[0].body
    shown = [w for w in state.studio_windows() if state.find_area(w, 'prompt')]
    if not empty or not shown:
        _hint["start"] = 0.0
        return .4
    if S().busy or not state.prefs().animate_hint or any(w.screen.is_animation_playing for w in shown):
        _hint.update(start=0.0, text=HINTS[0])
        moving = False
    else:
        _hint["start"] = _hint["start"] or time.time()
        _hint["text"], moving = hint_at(time.time() - _hint["start"])
    if _hint["text"] != _hint["drawn"]:
        _hint["drawn"] = _hint["text"]
        state.redraw('prompt')
    return .045 if moving else .2


def draw_placeholder():
    context = bpy.context
    if not state.in_studio(context) or state.area_role(context.area) != 'prompt':
        return
    t = context.space_data.text
    if len(t.lines) == 1 and not t.lines[0].body:
        k = draw.scale()
        draw.text(16 * k, context.region.height - 12.5 * k, _hint["text"], 12 * k, DIM)


def draw_padding():
    """The empty header of the prompt box, painted like the box itself: air above the first line."""
    context = bpy.context
    if state.in_studio(context) and state.area_role(context.area) == 'prompt' and not attach.draft:
        r = context.region
        draw.rect(0, 0, r.width, r.height, (*context.preferences.themes[0].text_editor.space.back, 1.0), 0)


def zone_at(event):
    for x, y, w, h, a, v in reversed(_view["zones"]):
        if x <= event.mouse_region_x <= x + w and y <= event.mouse_region_y <= y + h:
            return a, v
    return None


class ChatArea:
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return state.in_studio(context) and state.area_role(context.area) == 'chat' and context.region.type == 'WINDOW'


def copy_message(i):
    m = S().messages[int(i)]
    bpy.context.window_manager.clipboard = m["text"].strip()
    _view["copied"] = str(i)
    state.redraw('chat')

    def back():
        _view["copied"] = None
        state.redraw('chat')
    bpy.app.timers.register(back, first_interval=1.4)


class AISTUDIO_OT_chat_copy(ChatArea, bpy.types.Operator):
    """Copy the message under the mouse, or else the newest answer"""
    bl_idname = "ai_studio.chat_copy"
    bl_label = "Copy Message"

    def invoke(self, context, event):
        z = zone_at(event)
        i = z[1] if z and z[0] in {"message", "copy"} else next((n for n in reversed(range(len(S().messages))) if S().messages[n]["role"] == "assistant"), None)
        if i is None:
            return {'CANCELLED'}
        copy_message(i)
        self.report({'INFO'}, "Message copied")
        return {'FINISHED'}


class AISTUDIO_OT_chat_click(ChatArea, bpy.types.Operator):
    """Open a log, pick a suggestion or answer a question"""
    bl_idname = "ai_studio.chat_click"
    bl_label = "Chat"

    def invoke(self, context, event):
        z = zone_at(event)
        if not z:
            return {'PASS_THROUGH'}
        a, v = z
        if a == "log":
            S().open_logs ^= {int(v)}
            S().touch()
        elif a == "copy":
            copy_message(v)
        elif a == "idea":
            t = workspace.prompt_text()
            t.clear()
            t.write(v)
            state.redraw('prompt')
        elif a == "unsend":
            if int(v) < len(S().queue):
                S().queue.pop(int(v))
                S().touch()
        elif a in {"allow", "deny"}:
            from . import execution
            execution.answer(a == "allow")
        context.area.tag_redraw()
        return {'FINISHED'}


class AISTUDIO_OT_chat_hover(ChatArea, bpy.types.Operator):
    bl_idname = "ai_studio.chat_hover"
    bl_label = "Chat Hover"

    def invoke(self, context, event):
        z = zone_at(event)
        if z != _view["hover"]:
            _view["hover"] = z
            context.area.tag_redraw()
        return {'PASS_THROUGH'}


class AISTUDIO_OT_chat_scroll(ChatArea, bpy.types.Operator):
    bl_idname = "ai_studio.chat_scroll"
    bl_label = "Scroll Chat"

    def invoke(self, context, event):
        step = 46 * draw.scale()
        d = {'WHEELUPMOUSE': step, 'WHEELDOWNMOUSE': -step}.get(event.type)
        S().scroll += (event.mouse_prev_y - event.mouse_y) if d is None else d
        context.area.tag_redraw()
        return {'FINISHED'}


class AISTUDIO_OT_new_chat(bpy.types.Operator):
    """Start a new conversation. The current one stays in the history"""
    bl_idname = "ai_studio.new_chat"
    bl_label = "New Conversation"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        return not S().busy

    def execute(self, context):
        S().save()
        S().new()
        state.redraw()
        return {'FINISHED'}


class AISTUDIO_OT_open_chat(bpy.types.Operator):
    """Continue this conversation"""
    bl_idname = "ai_studio.open_chat"
    bl_label = "Open Conversation"
    bl_options = {'INTERNAL'}
    ident: bpy.props.StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return not S().busy

    def execute(self, context):
        S().save()
        try:
            S().load(self.ident)
        except (OSError, ValueError, KeyError) as e:
            self.report({'WARNING'}, "Could not open that conversation: %s" % e)
            return {'CANCELLED'}
        state.redraw()
        return {'FINISHED'}


class AISTUDIO_OT_copy_chat(bpy.types.Operator):
    """Copy the whole conversation, with its logs, to the clipboard"""
    bl_idname = "ai_studio.copy_chat"
    bl_label = "Copy Conversation"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        context.window_manager.clipboard = "\n\n".join(
            "%s: %s%s%s" % (m["role"].capitalize(), m["text"], "\n" + m["code"] if m.get("code") else "", "\n" + m["output"] if m.get("output") else "") for m in S().messages)
        self.report({'INFO'}, "Conversation copied")
        return {'FINISHED'}


class AISTUDIO_MT_history(bpy.types.Menu):
    bl_idname = "AISTUDIO_MT_history"
    bl_label = "Conversations"

    def draw(self, context):
        past = S().past()
        for ident, title in past:
            self.layout.operator("ai_studio.open_chat", text=title or "Untitled", translate=False).ident = ident
        if not past:
            self.layout.label(text="No earlier conversations")
        self.layout.separator()
        self.layout.operator("ai_studio.copy_chat")


STATUS_ICON = {"ok": 'RADIOBUT_ON', "wait": 'RADIOBUT_OFF', "error": 'ERROR'}


def draw_switch(layout, objects):
    row = layout.row(align=True)
    row.operator("ai_studio.panel", text="Chat", depress=not objects).objects = False
    row.operator("ai_studio.panel", text="Objects", depress=objects).objects = True


def draw_objects_header(self, context):
    if not state.in_studio(context):
        return workspace.original("OUTLINER_HT_header")(self, context)
    layout = self.layout
    draw_switch(layout, True)
    layout.prop(context.space_data, "filter_text", text="", icon='VIEWZOOM')
    layout.operator("ai_studio.toggle_chat", text="", icon='PANEL_CLOSE')


def draw_header(self, context):
    if state.in_studio(context) and state.area_role(context.area) == 'prompt':
        attach.draw_tray(self.layout, context.region.width)
        return
    if not state.in_studio(context) or state.area_role(context.area) != 'chat':
        return workspace.original("TEXT_HT_header")(self, context)
    layout, wm = self.layout, context.window_manager
    draw_switch(layout, False)
    narrow = context.region.width < 22.5 * 20 * context.preferences.system.ui_scale
    if not narrow:
        row = layout.row(align=True)
        row.enabled = not S().busy
        row.ui_units_x = 4.4
        row.prop(wm, "ai_studio_provider", text="")
    models.draw(layout, narrow, not S().busy)
    st = S().status.get(wm.ai_studio_provider, ("wait", "Checking"))
    wide = context.region.width > 580 * context.preferences.system.ui_scale
    layout.label(text=st[1] if wide or st[0] != "ok" else "", icon=STATUS_ICON[st[0]])
    layout.separator_spacer()
    row = layout.row(align=True)
    row.menu("AISTUDIO_MT_history", text="", icon='RECOVER_LAST')
    row.operator("ai_studio.new_chat", text="", icon='ADD')
    row.operator("ai_studio.toggle_chat", text="", icon='PANEL_CLOSE')


def draw_footer(self, context):
    if not state.in_studio(context) or state.area_role(context.area) != 'prompt':
        return workspace.original("TEXT_HT_footer")(self, context)
    layout, wm = self.layout, context.window_manager
    row = layout.row(align=True)
    row.operator("ai_studio.add_image", text="", icon='IMAGE_DATA')
    row.operator("ai_studio.point", text="", icon='RESTRICT_SELECT_OFF', depress=attach.pointing())
    row.prop(wm, "ai_studio_look", text="", icon='HIDE_OFF')
    layout.label(text=selection.summary())
    layout.separator_spacer()
    if S().busy:
        layout.operator("ai_studio.send", text="", icon='PLAY')
        layout.operator("ai_studio.stop", text="Stop", icon='SNAP_FACE')
    else:
        layout.operator("ai_studio.send", text="Send", icon='PLAY')


_handles = []
classes = (AISTUDIO_OT_chat_copy, AISTUDIO_OT_chat_click, AISTUDIO_OT_chat_hover, AISTUDIO_OT_chat_scroll, AISTUDIO_OT_new_chat, AISTUDIO_OT_open_chat, AISTUDIO_OT_copy_chat, AISTUDIO_MT_history)


def register():
    for f in (draw_chat, draw_placeholder):
        _handles.append(bpy.types.SpaceTextEditor.draw_handler_add(f, (), 'WINDOW', 'POST_PIXEL'))
    _handles.append(bpy.types.SpaceTextEditor.draw_handler_add(draw_padding, (), 'HEADER', 'POST_PIXEL'))
    workspace.patch("TEXT_HT_header", draw_header)
    bpy.app.timers.register(animate_hint, first_interval=.5, persistent=True)
    workspace.patch("TEXT_HT_footer", draw_footer)
    workspace.patch("OUTLINER_HT_header", draw_objects_header)


def unregister():
    if bpy.app.timers.is_registered(animate_hint):
        bpy.app.timers.unregister(animate_hint)
    for i, h in enumerate(_handles):
        bpy.types.SpaceTextEditor.draw_handler_remove(h, 'HEADER' if i == len(_handles) - 1 else 'WINDOW')
    _handles.clear()
