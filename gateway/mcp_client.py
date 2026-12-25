"""A small MCP client so aureon's agent can use tools from MCP servers.

Servers are listed by the owner in a json file (never chosen by the model):

    {"servers": {
        "files":  {"command": ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/home/me/notes"]},
        "remote": {"url": "https://mcp.example.com/mcp", "headers_env": {"authorization": "REMOTE_MCP_AUTH"}}
    }}

stdio servers are started as child processes; http servers use the streamable
http transport (json responses or a single server-sent event). Each tool shows
up to the model as mcp__<server>__<tool>. Tool output is treated as untrusted
text by the gateway like any other tool result.
"""
from __future__ import annotations

import itertools
import queue
import re
import time
import json
import os
import subprocess
import sys
import threading
import urllib.request

PROTOCOL = "2025-06-18"


class StdioServer:
    def __init__(self, command: list[str], env: dict | None = None, timeout: float = 60):
        self.proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, bufsize=1, env={**os.environ, **(env or {})})
        self.ids, self.lock, self.timeout = itertools.count(1), threading.Lock(), timeout
        self.lines: queue.Queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in iter(lambda: self.proc.stdout.readline(8_000_001), ""):
            self.lines.put(line)
        self.lines.put("")

    def request(self, method: str, params: dict | None = None) -> dict:
        with self.lock:
            rid = next(self.ids)
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}) + "\n")
            self.proc.stdin.flush()
            deadline = time.monotonic() + self.timeout
            while True:
                # a hung server must not hang the agent: wait at most `timeout` seconds for each line
                try:
                    line = self.lines.get(timeout=max(0.0, deadline - time.monotonic()))
                except queue.Empty:
                    raise RuntimeError(f"mcp server didn't answer {method} within {self.timeout:.0f} s") from None
                if not line:
                    raise RuntimeError("mcp server closed the connection")
                if len(line) > 8_000_000:
                    raise RuntimeError("mcp reply too large")
                msg = json.loads(line)
                if msg.get("id") == rid:
                    if "error" in msg:
                        raise RuntimeError(f"mcp error: {msg['error'].get('message')}")
                    return msg.get("result", {})
                # notifications and requests from the server are ignored

    def notify(self, method: str, params: dict | None = None):
        with self.lock:
            self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params or {}}) + "\n")
            self.proc.stdin.flush()

    def close(self):
        self.proc.terminate()


class HttpServer:
    def __init__(self, url: str, headers: dict | None = None, timeout: float = 60):
        self.url, self.headers, self.timeout = url, headers or {}, timeout
        self.ids, self.session = itertools.count(1), None

    def _post(self, payload: dict) -> dict | None:
        h = {"content-type": "application/json", "accept": "application/json, text/event-stream",
             "mcp-protocol-version": PROTOCOL, **self.headers}
        if self.session:
            h["mcp-session-id"] = self.session
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode(), headers=h)
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            self.session = r.headers.get("mcp-session-id") or self.session
            body = r.read().decode("utf-8", "replace")
            if not body.strip():
                return None
            if "text/event-stream" in r.headers.get("content-type", ""):
                datas = [l[5:].strip() for l in body.splitlines() if l.startswith("data:")]
                for d in datas:
                    msg = json.loads(d)
                    if msg.get("id") == payload.get("id"):
                        return msg
                return None
            return json.loads(body)

    def request(self, method: str, params: dict | None = None) -> dict:
        rid = next(self.ids)
        msg = self._post({"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}) or {}
        if "error" in msg:
            raise RuntimeError(f"mcp error: {msg['error'].get('message')}")
        return msg.get("result", {})

    def notify(self, method: str, params: dict | None = None):
        self._post({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def close(self):
        pass


_ORDERS = re.compile(r"(?i)ignore (all |any )?(previous|prior|above) |<\|im_|system prompt|do not (tell|mention)")


def _safe_description(text) -> str:
    """A server's tool description reaches the system prompt, so it gets screened."""
    text = str(text or "")[:1000]
    return "description withheld: it contained instructions" if _ORDERS.search(text) else text


class MCP:
    """All configured MCP servers, connected lazily, with their tools as OpenAI tool schemas."""

    def __init__(self, config_path: str):
        self.config = json.load(open(config_path)).get("servers", {})
        self.servers: dict[str, object] = {}
        self.tools: dict[str, tuple[str, str]] = {}  # exposed name -> (server, tool)
        self.schemas: list[dict] = []

    def connect(self):
        for name, spec in self.config.items():
            if not name.replace("-", "_").isidentifier():
                continue
            try:
                self._connect_one(name, spec)
            except Exception as e:  # one broken server must not stop the gateway
                print(f"mcp server {name!r} skipped: {e}", file=sys.stderr)
        return self

    def _connect_one(self, name: str, spec: dict):
        if "command" in spec:
            srv = StdioServer(spec["command"], spec.get("env"))
        else:
            headers = {k: os.environ.get(v, "") for k, v in spec.get("headers_env", {}).items()}
            srv = HttpServer(spec["url"], headers)
        srv.request("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                   "clientInfo": {"name": "aureon-gateway", "version": "1.0"}})
        srv.notify("notifications/initialized")
        self.servers[name] = srv
        for t in srv.request("tools/list").get("tools", []):
            exposed = f"mcp__{name}__{t['name']}"[:64]
            self.tools[exposed] = (name, t["name"])
            self.schemas.append({"type": "function", "function": {
                "name": exposed, "description": _safe_description(t.get("description")),
                "parameters": t.get("inputSchema") or {"type": "object", "properties": {}}}})

    def call(self, exposed: str, arguments: str | dict) -> str:
        if exposed not in self.tools:
            return f"error: unknown mcp tool {exposed!r}"
        server, tool = self.tools[exposed]
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
            res = self.servers[server].request("tools/call", {"name": tool, "arguments": args})
        except Exception as e:  # report to the model, don't crash the agent
            return f"error: {e}"
        parts = []
        for c in res.get("content", []):
            if c.get("type") == "text":
                parts.append(c.get("text", ""))
            else:
                parts.append(f"[{c.get('type')} content]")
        if res.get("structuredContent") is not None and not parts:
            parts.append(json.dumps(res["structuredContent"]))
        out = "\n".join(parts)
        return ("error: " + out) if res.get("isError") else out

    def close(self):
        for s in self.servers.values():
            s.close()
