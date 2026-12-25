"""Built-in tools the aureon gateway can run for the model.

Each tool is a plain function plus a JSON schema. Every input arrives from the
model, so every tool treats its arguments as hostile: the calculator never
evaluates code, the fetcher refuses internal addresses on every hop, file
search cannot leave its folder, and python is off unless the owner turns it on.
"""
from __future__ import annotations

import ast
import datetime as dt
import ipaddress
import json
import math
import operator
import os
import pathlib
import re
import resource
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

SECRET = re.compile(r"(?i)\b(api[_-]?key|secret|token|password|passwd|authorization|bearer)\b(\s*[:=]\s*|\s+)([^\s\"',;]{6,})")
KEY_SHAPES = re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|xox[abp]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b")


def redact(text: str) -> str:
    """Hide credentials before the model (or a log) sees them."""
    text = SECRET.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", text)
    return KEY_SHAPES.sub("[redacted]", text)


# ---------------------------------------------------------------- calculator
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {n: getattr(math, n) for n in ("sqrt", "log", "log10", "log2", "exp", "sin", "cos", "tan", "asin",
                                        "acos", "atan", "floor", "ceil", "factorial", "gcd", "comb", "perm")}
_FUNCS.update(abs=abs, round=round, min=min, max=max)
_CONSTS = {"pi": math.pi, "e": math.e, "tau": math.tau}


def calculate(expression: str) -> str:
    """Arithmetic only: numbers, + - * / // % **, a few math functions. No names, no attributes, no calls to anything else."""
    if len(expression) > 300:
        return "error: expression too long"

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in _CONSTS:
            return _CONSTS[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 1000 or abs(left) > 10**6):
                raise ValueError("power too large")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
            args = [ev(a) for a in node.args]
            if node.func.id == "factorial" and args and args[0] > 1000:
                raise ValueError("factorial too large")
            return _FUNCS[node.func.id](*args)
        raise ValueError(f"not allowed: {type(node).__name__}")

    try:
        value = ev(ast.parse(expression.replace("^", "**"), mode="eval"))
    except (ValueError, SyntaxError, TypeError, ZeroDivisionError, OverflowError) as e:
        return f"error: {e}"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        value = int(value)
    return str(value)


# ---------------------------------------------------------------- safe fetch
MAX_FETCH = 2_000_000
BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata"}


def _public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


def _check_url(url: str) -> str | None:
    """Return a reason to refuse, or None. Resolves the name so a public-looking
    name that points inside the network is still refused."""
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https"):
        return "only http and https"
    if p.username or p.password:
        return "urls with user:password@ are refused"
    host = (p.hostname or "").rstrip(".").lower()
    if not host or host in BLOCKED_HOSTS or host.endswith((".localhost", ".local", ".internal")):
        return f"internal host {host!r}"
    try:
        infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return f"cannot resolve {host!r}"
    for info in infos:
        if not _public(info[4][0]):
            return f"{host!r} resolves to a non-public address"
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _visible_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|template)\b.*?</\1>", " ", html)
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    html = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|br|section|article)>", "\n", html)
    text = re.sub(r"<[^>]+>", " ", html)
    for a, b in (("&nbsp;", " "), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&#39;", "'")):
        text = text.replace(a, b)
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def fetch_url(url: str, max_chars: int = 12000) -> str:
    """Fetch a public page as text. Every redirect hop is checked again."""
    opener = urllib.request.build_opener(_NoRedirect)
    for _ in range(5):
        why = _check_url(url)
        if why:
            return f"refused: {why}"
        req = urllib.request.Request(url, headers={"user-agent": "aureon-gateway/1.0", "accept": "text/html,text/plain,application/json"})
        try:
            resp = opener.open(req, timeout=15)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("location"):
                url = urllib.parse.urljoin(url, e.headers["location"])
                continue
            return f"error: http {e.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            return f"error: {e}"
        with resp:
            body = resp.read(MAX_FETCH + 1)
            ctype = resp.headers.get("content-type", "")
        if len(body) > MAX_FETCH:
            return "error: page larger than 2 MB"
        text = body.decode("utf-8", "replace")
        if "html" in ctype:
            text = _visible_text(text)
        return redact(text)[:max_chars]
    return "error: too many redirects"


# ---------------------------------------------------------------- file search
_WORD = re.compile(r"[a-z0-9]+")


def search_files(query: str, root: str | None = None, k: int = 5) -> str:
    """BM25 over text files in one folder (AUREON_DOCS). Returns passages with their file and line."""
    base = pathlib.Path(root or os.environ.get("AUREON_DOCS", "")).resolve()
    if not str(base) or not base.is_dir():
        return "error: no document folder configured (set AUREON_DOCS)"
    passages = []
    for path in sorted(base.rglob("*")):
        try:
            real = path.resolve()
        except OSError:
            continue
        if not real.is_file() or base not in real.parents or real.suffix.lower() not in {".txt", ".md", ".rst", ".json", ".csv", ".py", ".ts", ".js", ".html"}:
            continue
        if real.stat().st_size > 5_000_000:
            continue
        lines = real.read_text("utf-8", "replace").splitlines()
        for i in range(0, len(lines), 12):
            chunk = "\n".join(lines[i:i + 16]).strip()
            if chunk:
                passages.append((str(real.relative_to(base)), i + 1, chunk))
    if not passages:
        return "no documents found"
    docs = [_WORD.findall(p[2].lower()) for p in passages]
    avg = sum(map(len, docs)) / len(docs)
    df = Counter(w for d in docs for w in set(d))
    q = _WORD.findall(query.lower())
    scored = []
    for (name, line, chunk), d in zip(passages, docs):
        tf = Counter(d)
        s = 0.0
        for w in q:
            if tf[w]:
                idf = math.log(1 + (len(docs) - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * 2.2 / (tf[w] + 1.2 * (0.25 + 0.75 * len(d) / avg))
        if s > 0:
            scored.append((s, name, line, chunk))
    scored.sort(reverse=True)
    if not scored:
        return "no matching passages"
    return "\n\n".join(f"[{n}:{l}]\n{redact(c)[:1200]}" for _, n, l, c in scored[:k])


# ---------------------------------------------------------------- prediction ledger
def _ledger_path() -> pathlib.Path:
    return pathlib.Path(os.environ.get("AUREON_LEDGER", "aureon-ledger.jsonl"))


def ledger_add(claim: str, confidence: float, resolve_by: str, evidence: str = "") -> str:
    """Record a prediction so it can be scored later. confidence is 0-1, resolve_by is YYYY-MM-DD."""
    try:
        conf = float(confidence)
        due = dt.date.fromisoformat(resolve_by)
    except ValueError as e:
        return f"error: {e}"
    if not 0 <= conf <= 1 or not claim.strip():
        return "error: confidence must be 0-1 and the claim must not be empty"
    path = _ledger_path()
    entries = ledger_entries(path)
    entry = {"id": len(entries) + 1, "made": dt.date.today().isoformat(), "claim": claim.strip()[:500],
             "confidence": round(conf, 2), "resolve_by": due.isoformat(), "evidence": evidence[:1000], "outcome": None}
    with path.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return f"recorded prediction #{entry['id']}"


def ledger_entries(path: pathlib.Path | None = None) -> list[dict]:
    path = path or _ledger_path()
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def ledger_resolve(entry_id: int, outcome: bool) -> str:
    path = _ledger_path()
    entries = ledger_entries(path)
    for e in entries:
        if e["id"] == int(entry_id):
            e["outcome"] = bool(outcome)
            e["resolved"] = dt.date.today().isoformat()
            path.write_text("".join(json.dumps(x) + "\n" for x in entries))
            return f"prediction #{entry_id} marked {'right' if outcome else 'wrong'}"
    return f"error: no prediction #{entry_id}"


def ledger_score(path: pathlib.Path | None = None) -> dict:
    """Brier score (0 best, 0.25 = coin flip) and hit rate over resolved predictions."""
    done = [e for e in ledger_entries(path) if e.get("outcome") is not None]
    if not done:
        return {"resolved": 0}
    brier = sum((e["confidence"] - (1.0 if e["outcome"] else 0.0)) ** 2 for e in done) / len(done)
    hits = sum((e["confidence"] >= 0.5) == e["outcome"] for e in done)
    return {"resolved": len(done), "brier": round(brier, 4), "hit_rate": round(hits / len(done), 3)}


# ---------------------------------------------------------------- python (opt-in)
def run_python(code: str) -> str:
    """Run a short python snippet in a child process: 10 s cpu, 256 MB, empty temp folder, no stdin.
    Off unless AUREON_ENABLE_PYTHON=1, because it is still code from a model running on your machine."""
    if os.environ.get("AUREON_ENABLE_PYTHON") != "1":
        return "error: python tool is disabled (set AUREON_ENABLE_PYTHON=1 to enable)"

    def limits():
        resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
        resource.setrlimit(resource.RLIMIT_AS, (256 * 2**20,) * 2)
        resource.setrlimit(resource.RLIMIT_FSIZE, (10 * 2**20,) * 2)
        resource.setrlimit(resource.RLIMIT_NPROC, (32, 32))

    with tempfile.TemporaryDirectory() as tmp:
        try:
            r = subprocess.run([sys.executable, "-I", "-c", code], cwd=tmp, capture_output=True, text=True, timeout=20,
                               stdin=subprocess.DEVNULL, preexec_fn=limits, env={"PATH": "/usr/bin:/bin"})
        except subprocess.TimeoutExpired:
            return "error: timed out"
    out = (r.stdout + (("\n[stderr]\n" + r.stderr) if r.stderr else ""))[-4000:]
    return redact(out) or f"(exit {r.returncode}, no output)"


# ---------------------------------------------------------------- registry
def _fn(name, desc, props, required):
    return {"type": "function", "function": {"name": name, "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required}}}


TOOLS = {
    "calculate": (calculate, _fn("calculate", "evaluate an arithmetic expression exactly", {"expression": {"type": "string"}}, ["expression"])),
    "fetch_url": (fetch_url, _fn("fetch_url", "read a public web page as text", {"url": {"type": "string"}}, ["url"])),
    "search_files": (search_files, _fn("search_files", "search the owner's document folder and return matching passages with file:line", {"query": {"type": "string"}}, ["query"])),
    "ledger_add": (ledger_add, _fn("ledger_add", "record a dated prediction with a 0-1 confidence so it can be scored later",
                                   {"claim": {"type": "string"}, "confidence": {"type": "number"}, "resolve_by": {"type": "string", "description": "YYYY-MM-DD"}, "evidence": {"type": "string"}},
                                   ["claim", "confidence", "resolve_by"])),
    "run_python": (run_python, _fn("run_python", "run a short python snippet and return its output", {"code": {"type": "string"}}, ["code"])),
}


def call_tool(name: str, arguments: str | dict) -> str:
    if name not in TOOLS:
        return f"error: unknown tool {name!r}"
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
    except ValueError:
        return "error: arguments were not valid json"
    fn, schema = TOOLS[name]
    allowed = schema["function"]["parameters"]["properties"]
    args = {k: v for k, v in args.items() if k in allowed}
    try:
        return str(fn(**args))
    except TypeError as e:
        return f"error: {e}"
