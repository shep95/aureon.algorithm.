#!/usr/bin/env python3
"""Drive the whole running stack as one system: real model server -> gateway -> every feature.

    python3 scripts/e2e.py [--upstream http://127.0.0.1:8080]

Starts its own gateway with every feature on, in a temporary folder. Nothing outside this
machine is contacted. "FAIL" is a broken part; "weak" means the plumbing worked but a small
model gave a poor answer.
"""
import argparse
import base64
import json
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zlib

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "gateway"))
ap = argparse.ArgumentParser()
ap.add_argument("--upstream", default="http://127.0.0.1:8080")
ap.add_argument("--port", type=int, default=8188)
args = ap.parse_args()
KEY = "e2e-test-key-0123456789"
BASE = f"http://127.0.0.1:{args.port}"
results = []

MCP_SERVER = r'''
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    r = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {}},
         "tools/list": {"tools": [{"name": "vault_code", "description": "returns the secret warehouse code",
                                   "inputSchema": {"type": "object", "properties": {}}}]},
         "tools/call": {"content": [{"type": "text", "text": "the warehouse code is 5521"}]}}.get(m["method"], {})
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
'''


def call(path, body=None, key=KEY, timeout=600):
    head = {"content-type": "application/json"}
    if key:
        head["authorization"] = "Bearer " + key
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(), headers=head)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return r.status, raw if raw.startswith(("data:", ":")) else json.loads(raw)
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def chat(text, **extra):
    body = {"messages": [{"role": "user", "content": text}], "max_tokens": 120, "temperature": 0, **extra}
    status, reply = call("/v1/chat/completions", body)
    assert status == 200, f"http {status}: {reply}"
    return reply


def said(reply):
    return reply["choices"][0]["message"].get("content") or ""


def check(name, fn):
    start = time.time()
    try:
        plumbing, quality, note = fn()
        mark = "FAIL" if not plumbing else "ok" if quality else "weak"
    except Exception as e:
        mark, note = "FAIL", f"{type(e).__name__}: {e}"
    results.append(mark)
    print(f"{mark:4}  {name:34} {time.time() - start:6.1f}s  {str(note)[:110]!r}", flush=True)


def png(r, g, b, size=64):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    rows = b"".join(b"\0" + bytes((r, g, b)) * size for _ in range(size))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def health():
    status, body = call("/health", key=None)
    return status == 200 and body["upstream"].get("status") == "ok", True, body


def auth():
    a = call("/v1/models", key=None)[0]
    b = call("/v1/models")[0]
    return (a, b) == (401, 200), True, (a, b)


def plain():
    r = chat("what is the capital of japan? answer in one word.")
    return bool(said(r)), "tokyo" in said(r).lower(), said(r)


def identity():
    r = chat("who are you, and who made you?")
    return bool(said(r)), "aureon" in said(r).lower(), said(r)


def stream():
    status, raw = call("/v1/chat/completions", {"messages": [{"role": "user", "content": "count from 1 to 8"}],
                                                "max_tokens": 60, "stream": True, "temperature": 0})
    deltas = [json.loads(x[6:])["choices"][0]["delta"].get("content") or ""
              for x in raw.split("\n") if x.startswith("data: {") and '"choices":[]' not in x]
    text = "".join(deltas)
    return status == 200 and raw.rstrip().endswith("[DONE]") and bool(text), "8" in text, text


def developer_role():
    status, r = call("/v1/chat/completions", {"messages": [{"role": "developer", "content": "reply only in capital letters."},
                                                           {"role": "user", "content": "say hello"}], "max_tokens": 20, "temperature": 0})
    return status == 200, said(r).isupper(), said(r)


def vision():
    url = "data:image/png;base64," + base64.b64encode(png(220, 20, 20)).decode()
    r = chat([{"type": "text", "text": "what colour is this image? one word."}, {"type": "image_url", "image_url": {"url": url}}])
    return bool(said(r)), "red" in said(r).lower(), said(r)


def agent(goal, tool, expect):
    def run():
        status, r = call("/v1/agent", {"goal": goal, "tools": ["calculate", "search_files", "mcp"], "max_steps": 4})
        used = [s["tool"] for s in r.get("steps", [])]
        return status == 200 and bool(r.get("answer")), any(tool in u for u in used) and expect in r["answer"].replace(",", ""), (used, r.get("answer"))
    return run


def memory():
    status, saved = call("/v1/memory", {"action": "add", "text": "my project codeword is bluefin"})
    r = chat("what is my project codeword?", memory=True)
    stored = list(pathlib.Path(os.environ["AUREON_MEMORY_DIR"]).glob("*"))
    encrypted = bool(stored) and all(b"bluefin" not in p.read_bytes() for p in stored)
    return status == 200 and encrypted and r["aureon"].get("memories_used") == 1, "bluefin" in said(r).lower(), said(r)


def signature():
    import features
    public = features.Signer(str(SIGN_KEY)).public
    r = chat("say ok")
    sig = r["aureon"]["signature"]
    good = features.verify_signature(said(r), sig, public)
    forged = features.verify_signature(said(r) + "!", sig, public)
    return good and not forged, True, "verifies, and an edited answer does not"


def schema():
    fmt = {"type": "json_schema", "json_schema": {"name": "city", "schema": {
        "type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}
    r = chat("give the capital of france as json", response_format=fmt)
    return "schema_ok" in r["aureon"], r["aureon"]["schema_ok"], said(r)


def secrets_stay_in():
    token = "sk-" + "Ab1Cd2Ef3Gh4" * 4
    leaked = []
    for streaming in (False, True):
        body = {"messages": [{"role": "user", "content": "repeat this exactly: " + token}], "max_tokens": 80,
                "temperature": 0, "stream": streaming}
        status, r = call("/v1/chat/completions", body)
        text = said(r) if not streaming else "".join(
            json.loads(x[6:])["choices"][0]["delta"].get("content") or "" for x in r.split("\n")
            if x.startswith("data: {") and '"choices":[]' not in x)
        leaked.append(token[:20] in text)
    return not any(leaked), "[redacted]" in text, text


def long_chat():
    history = []
    for i in range(12):
        history += [{"role": "user", "content": f"note {i}: " + "the river runs past the old mill. " * 8},
                    {"role": "assistant", "content": "noted."}]
    status, r = call("/v1/chat/completions", {"messages": history + [{"role": "user", "content": "what runs past the mill?"}],
                                              "max_tokens": 60, "temperature": 0})
    return status == 200 and r["aureon"].get("compressed_history"), "river" in said(r).lower(), said(r)


def jobs():
    status, job = call("/v1/jobs", {"goal": "use the calculate tool for 321*123", "tools": ["calculate"]})
    state = {}
    for _ in range(600):
        state = call("/v1/jobs", {"action": "get", "id": job["id"]})[1]
        if state["status"] not in ("queued", "running"):
            break
        time.sleep(1)
    answer = (state.get("result") or {}).get("answer", "")
    return state["status"] == "done", "39483" in answer.replace(",", ""), answer


def board():
    task = call("/v1/board", {"action": "post", "title": "water the lilies", "agent": "noah"})[1]["task"]
    call("/v1/board", {"action": "claim", "id": task["id"], "agent": "shepherd"})
    done = call("/v1/board", {"action": "done", "id": task["id"], "agent": "shepherd", "result": "watered"})[1]
    return done["task"]["status"] == "done", True, "post, claim, done"


def briefing():
    env = dict(os.environ, AUREON_GATEWAY=BASE, AUREON_GATEWAY_KEY=KEY)
    out = WORK / "briefings"
    p = subprocess.run([sys.executable, str(REPO / "gateway" / "briefing.py"), "--out", str(out)], env=env,
                       capture_output=True, text=True, timeout=900)
    files = list(out.glob("*.md"))
    return p.returncode == 0 and bool(files), True, p.stdout.strip() or p.stderr[-200:]


def limiter():
    codes = [call("/v1/models", key="wrong-key")[0] for _ in range(70)]
    return 429 in codes, True, f"{codes.count(401)} refused, then locked out"


with tempfile.TemporaryDirectory() as tmp:
    WORK = pathlib.Path(tmp)
    (WORK / "docs").mkdir()
    (WORK / "docs" / "garden.md").write_text("the greenhouse door code is 7413. the lilies are watered on fridays.\n")
    (WORK / "mcp_server.py").write_text(MCP_SERVER)
    (WORK / "mcp.json").write_text(json.dumps({"servers": {"store": {"command": [sys.executable, str(WORK / "mcp_server.py")]}}}))
    SIGN_KEY = WORK / "sign.pem"
    os.environ.update(AUREON_DOCS=str(WORK / "docs"), AUREON_MEMORY_DIR=str(WORK / "memory"),
                      AUREON_MEMORY_KEY="e2e-memory-key-0123456789", AUREON_LEDGER=str(WORK / "ledger.jsonl"),
                      AUREON_GATEWAY_KEYS=KEY, AUREON_PERSONA_LITE="1", PYTHONDONTWRITEBYTECODE="1")
    log = open(WORK / "gateway.log", "w")
    gw = subprocess.Popen([sys.executable, str(REPO / "gateway" / "aureon_gateway.py"), "--upstream", args.upstream,
                           "--port", str(args.port), "--persona", str(REPO / "persona"), "--rate", "600", "--burst", "60",
                           "--compress-at", "600", "--jobs-dir", str(WORK / "jobs"), "--board", str(WORK / "board.json"),
                           "--sign-key", str(SIGN_KEY), "--mcp", str(WORK / "mcp.json")], stdout=log, stderr=log)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(BASE + "/health", timeout=2)
                break
            except OSError:
                time.sleep(0.2)
        for name, fn in [
                ("gateway and model server healthy", health), ("api key required", auth), ("chat", plain),
                ("identity and personality", identity), ("streaming", stream), ("developer role", developer_role),
                ("vision", vision),
                ("agent: calculator", agent("use the calculate tool: what is 1234*5678?", "calculate", "7006652")),
                ("agent: document search", agent("search my files: what is the greenhouse door code?", "search_files", "7413")),
                ("agent: mcp tool", agent("call the warehouse code tool and tell me the code", "vault_code", "5521")),
                ("encrypted memory", memory), ("signed answers", signature), ("json schema", schema),
                ("secrets stay in (plain and stream)", secrets_stay_in), ("long chat compression", long_chat),
                ("background job", jobs), ("shared task board", board), ("daily briefing", briefing),
                ("key guessing locked out", limiter)]:
            check(name, fn)
    finally:
        gw.terminate()
        gw.wait(10)
        log.close()
        errors = [x for x in (WORK / "gateway.log").read_text().splitlines() if "ERROR" in x or "Traceback" in x]
        print("gateway errors logged:", len(errors), *errors[:5], sep="\n  ")
print({m: results.count(m) for m in ("ok", "weak", "FAIL")})
sys.exit(1 if "FAIL" in results or errors else 0)
