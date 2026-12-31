"""Claude Code through its documented non-interactive mode (claude -p). It uses the sign-in already stored by Claude Code; this add-on never reads it."""
import json
import os
import subprocess

from . import RULES, environment, find
from .server import NAMES

name, label, program = "claude", "Claude Code", "claude"
KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
HELP = {"authentication_failed": "Claude Code is not signed in. Run `claude` in a terminal and sign in.", "rate_limit": "Your Claude usage limit is reached for now.", "overloaded": "Claude is overloaded right now. Try again in a moment.",
        "billing_error": "Claude reported a billing problem with your account."}


def status(p):
    exe = find(program, p.claude_path)
    if not exe:
        return "error", "Not installed"
    r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=30, env=environment(exe, () if p.use_api_keys else KEYS), stdin=subprocess.DEVNULL)
    try:
        ok = json.loads(r.stdout).get("loggedIn")
    except ValueError:
        ok = r.returncode == 0
    return ("ok", "Connected") if ok else ("error", "Not signed in")


def command(p, python, server, bridge, folder, session_id, history):
    exe = find(program, p.claude_path)
    if not exe:
        return [None], {}, ""
    config = os.path.join(folder, "claude-mcp-%d.json" % os.getpid())
    with open(config, "w", encoding="utf-8") as f:           # holds a path to the bridge key, not the key
        json.dump({"mcpServers": {"blender": {"command": python, "args": ["-I", server, "--bridge", bridge]}}}, f)
    c = [exe, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages", "--mcp-config", config, "--strict-mcp-config", "--setting-sources", "",
         "--tools", "", "--allowedTools", ",".join("mcp__blender__" + n for n in NAMES), "--permission-mode", "dontAsk", "--system-prompt", RULES]
    if p.claude_model:
        c += ["--model", p.claude_model]
    if session_id:
        c += ["--resume", session_id]
    env = environment(exe, () if p.use_api_keys else KEYS)
    env.update(MCP_TOOL_TIMEOUT="3600000", MCP_TIMEOUT="30000", ENABLE_TOOL_SEARCH="false", MAX_MCP_OUTPUT_TOKENS="60000")
    return c, env, history if not session_id else ""


class Parser:
    def __init__(self):
        self.failed = False

    def parse(self, line):
        m = json.loads(line)
        kind = m.get("type")
        if m.get("session_id"):
            yield "session", m["session_id"]
        if kind == "system" and m.get("subtype") == "init":
            bad = [s for s in m.get("mcp_servers", []) if s.get("status") not in ("connected", "pending")]
            if bad:
                yield "error", "Claude Code could not connect to Blender."
            yield "model", m.get("model", "")
        elif kind == "stream_event":
            e = m["event"]
            if e.get("type") == "content_block_start" and e["content_block"].get("type") == "text":
                yield "begin", ""
            elif e.get("type") == "content_block_delta" and e["delta"].get("type") == "text_delta":
                yield "delta", e["delta"]["text"]
            elif e.get("type") == "content_block_start" and e["content_block"].get("type") == "tool_use":
                yield "progress", "Preparing a change" if e["content_block"].get("name", "").endswith("run_python") else "Working"
        elif kind == "assistant" and m.get("error"):
            self.failed = True
            said = "".join(c.get("text", "") for c in m.get("message", {}).get("content", []))
            yield "error", HELP.get(m["error"], said or m["error"])
        elif kind == "result" and m.get("is_error") and not self.failed:
            yield "error", str(m.get("result") or "; ".join(m.get("errors", [])) or m.get("subtype"))
