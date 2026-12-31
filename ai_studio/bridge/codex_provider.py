"""Codex through its documented non-interactive mode (codex exec). It uses the sign-in already stored by Codex; this add-on never reads it."""
import json
import re
import subprocess

from . import RULES, environment, find, version

name, label, program = "codex", "Codex", "codex"
KEYS = ("OPENAI_API_KEY", "CODEX_API_KEY")
# Codex tools that reach beyond Blender
OFF = [x for f in ("shell_tool", "unified_exec", "apps", "browser_use", "browser_use_external", "browser_use_full_cdp_access", "computer_use", "plugins", "memories", "multi_agent", "hooks", "image_generation")
       for x in ("-c", "features.%s=false" % f)]


def status(p):
    exe = find(program, p.codex_path)
    if not exe:
        return "error", "Not installed"
    r = subprocess.run([exe, "login", "status"], capture_output=True, text=True, timeout=30, env=environment(exe, () if p.use_api_keys else KEYS), stdin=subprocess.DEVNULL)
    return ("ok", "Connected") if r.returncode == 0 else ("error", "Not signed in")


def command(p, python, server, bridge, folder, session_id, history):
    exe = find(program, p.codex_path)
    if not exe:
        return [None], {}, ""
    s = json.dumps                                           # a JSON string is also a valid TOML string
    new = version(exe) >= (0, 100, 0)
    server_table = "mcp_servers={blender={command=%s,args=%s,startup_timeout_sec=30,tool_timeout_sec=3600%s}}" % (
        s(python), s(["-I", server, "--bridge", bridge]), ',default_tools_approval_mode="approve"' if new else "")
    c = [exe, "exec"]
    if new and session_id:
        c += ["resume", session_id]
    c += ["--json", "--skip-git-repo-check", "-c", server_table, "-c", 'sandbox_mode="read-only"', "-c", 'approval_policy="never"']
    if new:                                                  # only our tools and rules: not the person's other servers, and no terminal
        c += ["--ignore-user-config", "--ignore-rules", *OFF, "-c", 'web_search="disabled"', "-c", "developer_instructions=" + s(RULES)]
    if p.codex_model:
        c += ["-m", p.codex_model]
    env = environment(exe, () if p.use_api_keys else KEYS)
    if new:
        return c + ["-"], env, history if not session_id else ""
    # an old Codex cannot continue a conversation, so the rules and the conversation travel with every message
    return c + ["-"], env, "<instructions>\n%s\n</instructions>\n%s" % (RULES, history)


class Parser:
    def parse(self, line):
        if not line.startswith("{"):
            return
        m = json.loads(line)
        msg = m.get("msg") or {}                             # older format: {"id":..,"msg":{"type":..}}
        kind = msg.get("type") or m.get("type")
        item = m.get("item") or {}
        what = item.get("type") or item.get("item_type")
        if kind == "thread.started" and m.get("thread_id"):
            yield "session", m["thread_id"]
        elif kind == "agent_message":
            yield "text", msg.get("message", "")
        elif kind == "item.completed" and what in {"agent_message", "assistant_message"}:
            yield "text", item.get("text", "")
        elif kind == "error":
            text = msg.get("message") or m.get("message") or "Codex reported a problem"
            yield ("progress", "Starting") if text.startswith("MCP client for") and "`blender`" not in text else ("progress", "Reconnecting") if "econnecting" in text else ("error", plain(text))
        elif kind == "stream_error":
            yield "progress", "Reconnecting"
        elif kind == "turn.failed":
            yield "error", plain((m.get("error") or {}).get("message", "Codex could not finish"))
        elif kind in {"agent_reasoning", "turn.started", "task_started"} or what == "reasoning":
            yield "progress", "Thinking"


def plain(text):
    """Codex wraps some errors in JSON; show the sentence inside."""
    m = re.search(r'"(?:detail|message)"\s*:\s*"((?:[^"\\]|\\.)*)"', text)
    text = m.group(1) if m else text
    return text + " Update Codex, or set another model in the add-on preferences." if "model is not supported" in text or "requires a newer version" in text else text
