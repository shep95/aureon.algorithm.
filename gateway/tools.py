"""Built-in tools the aureon gateway can run for the model.

Each tool is a plain function plus a JSON schema. Every input arrives from the
model, so every tool treats its arguments as hostile: the calculator never
evaluates code, the fetcher refuses internal addresses on every hop, file
search cannot leave its folder, and python is off unless the owner turns it on.
"""
from __future__ import annotations

import ast
import html as htmlmod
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
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

# "password: hunter2x", "api_key=abc123..." , "Authorization: Bearer xyz..."; with only a space after
# the word, the value must look like a credential (a digit or symbol, 8+ chars) so ordinary
# phrases such as "password manager" or "token budget" are left alone
SECRET = re.compile(r"(?i)(?<![A-Za-z])(api[_-]?key|access[_-]?key|secret(?:[_-]access)?(?:[_-]key)?|token|password|passwd|pwd|authorization|bearer)(?![A-Za-z])"
                    r"(?:([\"']?\s*[:=]\s*[\"']?(?:bearer\s+)?)([^\s\"',;]{6,})|(\s+)(?=[^\s\"',;]*[0-9_\-/+])([^\s\"',;]{8,}))")
KEY_SHAPES = re.compile(
    r"(\b(?:sk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|rk_(?:live|test)_[A-Za-z0-9]{16,}"
    r"|ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,}|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|hf_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_-]{20,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"  # jwt
    # no \b before the pem block: there is no word boundary in front of a dash
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----)?)")


def redact(text: str) -> str:
    """Hide credentials before the model (or a log) sees them."""
    text = SECRET.sub(lambda m: f"{m.group(1)}{m.group(2) or m.group(4)}[redacted]", text)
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
            if isinstance(node.op, ast.Pow) and (abs(right) > 1000 or (abs(left) > 1 and right > 0 and math.log2(abs(left)) * right > 3400)):
                raise ValueError("power too large")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
            args = [ev(a) for a in node.args]
            if node.func.id == "factorial" and args and args[0] > 1000:
                raise ValueError("factorial too large")
            if node.func.id in ("comb", "perm") and any(abs(a) > 100000 for a in args):
                raise ValueError("numbers too large for comb/perm")
            return _FUNCS[node.func.id](*args)
        raise ValueError(f"not allowed: {type(node).__name__}")

    try:
        value = ev(ast.parse(expression.replace("^", "**"), mode="eval"))
    except (ValueError, SyntaxError, TypeError, ZeroDivisionError, OverflowError, RecursionError, MemoryError) as e:
        return f"error: {e}"
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        value = int(value)
    if isinstance(value, int) and value.bit_length() > 3300:  # ~1000 digits
        return f"error: result has about {int(value.bit_length() * 0.30103)} digits, too many to show"
    return str(value)


# ---------------------------------------------------------------- safe fetch
MAX_FETCH = 2_000_000
BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata"}


def _public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    elif addr.version == 6 and addr in ipaddress.ip_network("64:ff9b::/96"):  # NAT64 wraps an ipv4 address
        addr = ipaddress.ip_address(int(addr) & 0xFFFFFFFF)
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


import http.client  # noqa: E402


def _connect_public(host: str, port: int, timeout) -> socket.socket:
    """Resolve and connect in one step, to an address checked at that moment. Checking a name
    first and connecting later lets a hostile dns server answer differently the second time
    (dns rebinding); here the address we check is the address we connect to."""
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    if not infos or any(not _public(i[4][0]) for i in infos):
        raise OSError(f"{host!r} resolves to a non-public address")
    family, kind, proto, _, addr = infos[0]
    sock = socket.socket(family, kind, proto)
    sock.settimeout(timeout if isinstance(timeout, (int, float)) else 15)
    try:
        sock.connect(addr)
    except OSError:
        sock.close()
        raise
    return sock


class _PinnedHTTP(http.client.HTTPConnection):
    def connect(self):
        self.sock = _connect_public(self.host, self.port, self.timeout)


class _PinnedHTTPS(http.client.HTTPSConnection):
    def connect(self):
        sock = _connect_public(self.host, self.port, self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PinnedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PinnedHTTP, req)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PinnedHTTPS, req, context=self._context)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _visible_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|template)\b.*?</\1>", " ", html)
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h[1-6]|section|article|pre|blockquote)>", "\n", html)
    text = htmlmod.unescape(re.sub(r"<[^>]+>", " ", html)).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def fetch_url(url: str, max_chars: int = 12000) -> str:
    """Fetch a public page as text. Every redirect hop is checked again, and each connection
    goes to an address verified at connect time."""
    opener = urllib.request.build_opener(_NoRedirect, _PinnedHTTPHandler, _PinnedHTTPSHandler)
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
            ctype = resp.headers.get("content-type", "")
            if ctype and not re.match(r"(?i)\s*(text/|application/(json|xml|xhtml\+xml|ld\+json|rss\+xml|atom\+xml))", ctype):
                return f"error: not a text page ({ctype.split(';')[0]})"
            body = resp.read(MAX_FETCH + 1)
            charset = resp.headers.get_content_charset() or "utf-8"
        if len(body) > MAX_FETCH:
            return "error: page larger than 2 MB"
        try:
            text = body.decode(charset, "replace")
        except LookupError:
            text = body.decode("utf-8", "replace")
        if "html" in ctype:
            text = _visible_text(text)
        return redact(text)[:max_chars]
    return "error: too many redirects"


# ---------------------------------------------------------------- file search
# words in any language: letters and digits plus the combining marks that belong to them
# (devanagari and other indic vowel signs, arabic and hebrew vowel points, accents)
_MARKS = "\u0300-\u036f\u0483-\u0489\u0591-\u05bd\u05bf-\u05c7\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed" \
         "\u0900-\u0dff\u0e31-\u0e3a\u0e47-\u0e4e\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f"
_WORD = re.compile(f"(?:[^\\W_]|[{_MARKS}])+", re.UNICODE)
_INDEX: dict[str, tuple[float, list]] = {}  # file -> (mtime, passages)
# scripts written without spaces (thai, kana, chinese): index overlapping pairs of characters
_NOSPACE = re.compile("([\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+)")


def tokens(text: str) -> list[str]:
    out = []
    for word in _WORD.findall(text.lower()):
        for i, part in enumerate(_NOSPACE.split(word)):
            if i % 2:
                out += [part[j:j + 2] for j in range(max(1, len(part) - 1))]
            elif part:
                out.append(part)
    return out


def search_files(query: str, root: str | None = None, k: int = 5) -> str:
    """BM25 over text files in one folder (AUREON_DOCS). Returns passages with their file and line."""
    folder = root or os.environ.get("AUREON_DOCS", "")
    base = pathlib.Path(folder).resolve()
    if not folder or not base.is_dir():  # an empty path would resolve to the current folder
        return "error: no document folder configured (set AUREON_DOCS)"
    passages = []
    for path in sorted(base.rglob("*")):
        try:
            real = path.resolve()
        except OSError:
            continue
        if not real.is_file() or base not in real.parents or real.suffix.lower() not in {".txt", ".md", ".rst", ".json", ".csv", ".py", ".ts", ".js", ".html"}:
            continue
        st = real.stat()
        if st.st_size > 5_000_000:
            continue
        cached = _INDEX.get(str(real))
        if cached and cached[0] == st.st_mtime:
            file_passages = cached[1]
        else:  # re-read only files that changed since the last search
            lines = real.read_text("utf-8", "replace").splitlines()
            file_passages = [(i + 1, "\n".join(lines[i:i + 16]).strip()) for i in range(0, len(lines), 12)]
            file_passages = [(n, c) for n, c in file_passages if c]
            _INDEX[str(real)] = (st.st_mtime, file_passages)
        passages += [(str(real.relative_to(base)), n, c) for n, c in file_passages]
    if not passages:
        return "no documents found"
    docs = [tokens(p[2]) for p in passages]
    avg = sum(map(len, docs)) / len(docs)
    df = Counter(w for d in docs for w in set(d))
    q = tokens(query)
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
    return "\n\n".join(f"[{n}:{l}]\n{redact(c)[:1200]}" for _, n, l, c in _rerank(query, scored[:30], k))


def _rerank(query: str, hits: list, k: int) -> list:
    """Optional meaning-based reranking with an embeddings server (AUREON_EMBED_URL, OpenAI-style
    /v1/embeddings, e.g. llama-server --embedding with a small embedding model)."""
    url = os.environ.get("AUREON_EMBED_URL", "").rstrip("/")
    if not url or not hits:
        return hits[:k]
    try:
        texts = [query] + [h[3][:2000] for h in hits]
        req = urllib.request.Request(url + "/v1/embeddings", data=json.dumps({"input": texts}).encode(),
                                     headers={"content-type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            vecs = [d["embedding"] for d in sorted(json.loads(r.read())["data"], key=lambda d: d["index"])]
    except Exception:
        return hits[:k]  # keyword ranking still works without the embedding server

    def cos(a, b):
        na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
        return sum(x * y for x, y in zip(a, b)) / (na * nb or 1)
    q = vecs[0]
    best = max(h[0] for h in hits) or 1
    scored = [(0.6 * cos(q, v) + 0.4 * h[0] / best, *h[1:]) for h, v in zip(hits, vecs[1:])]
    return sorted(scored, reverse=True)[:k]


# ---------------------------------------------------------------- defense mode
SECURITY_HEADERS = {
    "strict-transport-security": "forces https on return visits",
    "content-security-policy": "limits where scripts and styles can load from",
    "x-content-type-options": "stops browsers guessing file types (nosniff)",
    "referrer-policy": "limits what your urls leak to other sites",
    "permissions-policy": "turns off camera, mic and location unless needed",
}


def check_site(domain: str) -> str:
    """Passive check of one of the owner's own sites: https, security headers, cookie flags.
    Only domains listed in AUREON_VERIFIED_DOMAINS are checked, and only with one normal page request."""
    allowed = {d.strip().lower() for d in os.environ.get("AUREON_VERIFIED_DOMAINS", "").split(",") if d.strip()}
    domain = domain.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    if domain not in allowed:
        return f"refused: {domain!r} is not in AUREON_VERIFIED_DOMAINS (only your own verified sites are checked)"
    why = _check_url(f"https://{domain}/")
    if why:
        return f"refused: {why}"
    try:
        with urllib.request.build_opener(_NoRedirect, _PinnedHTTPHandler, _PinnedHTTPSHandler).open(urllib.request.Request(f"https://{domain}/", method="GET",
                                                           headers={"user-agent": "aureon-defense/1.0"}), timeout=15) as r:
            headers = {k.lower(): v for k, v in r.headers.items()}
            cookies = r.headers.get_all("set-cookie") or []
    except urllib.error.HTTPError as e:
        headers = {k.lower(): v for k, v in e.headers.items()}
        cookies = e.headers.get_all("set-cookie") or []
    except (urllib.error.URLError, OSError) as e:
        return f"error: {e}"
    lines = [f"site: https://{domain}/"]
    for h, why in SECURITY_HEADERS.items():
        lines.append(f"{'ok  ' if h in headers else 'MISSING'} {h}" + ("" if h in headers else f" ({why})"))
    xfo = "x-frame-options" in headers or "frame-ancestors" in headers.get("content-security-policy", "")
    lines.append(f"{'ok  ' if xfo else 'MISSING'} framing protection (x-frame-options or csp frame-ancestors)")
    for c in cookies:
        name = c.split("=", 1)[0]
        flags = {a.split("=", 1)[0].strip().lower() for a in c.split(";")[1:]}
        miss = [f for f in ("secure", "httponly", "samesite") if f not in flags]
        lines.append(f"cookie {name}: " + ("ok" if not miss else "missing " + ", ".join(miss)))
    if "server" in headers or "x-powered-by" in headers:
        lines.append(f"note: reveals software ({headers.get('server', '')} {headers.get('x-powered-by', '')})".strip())
    return "\n".join(lines)


# ---------------------------------------------------------------- prediction ledger
_LEDGER_LOCK = threading.Lock()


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
    with _LEDGER_LOCK:
        path = _ledger_path()
        entries = ledger_entries(path)
        entry = {"id": max((e["id"] for e in entries), default=0) + 1, "made": dt.date.today().isoformat(), "claim": claim.strip()[:500],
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
    with _LEDGER_LOCK:
        path = _ledger_path()
        entries = ledger_entries(path)
        for e in entries:
            if e["id"] == int(entry_id):
                e["outcome"] = bool(outcome)
                e["resolved"] = dt.date.today().isoformat()
                tmp = path.with_suffix(path.suffix + ".tmp")
                tmp.write_text("".join(json.dumps(x) + "\n" for x in entries))
                tmp.replace(path)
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
_NETNS: list[str] | None = None


def _no_network() -> list[str]:
    """`unshare -rn` runs the child in an empty network namespace (no internet, no local
    network) where the os allows unprivileged namespaces. Elsewhere the other limits still apply,
    and it refuses to run unless AUREON_PYTHON_REQUIRE_NO_NETWORK=0."""
    global _NETNS
    if _NETNS is None:
        try:
            ok = subprocess.run(["unshare", "-rn", "true"], capture_output=True, timeout=5).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
        _NETNS = ["unshare", "-rn"] if ok else []
    return list(_NETNS)


def run_python(code: str) -> str:
    """Run a short python snippet in a child process: 10 s cpu, 256 MB, empty temp folder, no stdin.
    Off unless AUREON_ENABLE_PYTHON=1, because it is still code from a model running on your machine."""
    if os.environ.get("AUREON_ENABLE_PYTHON") != "1":
        return "error: python tool is disabled (set AUREON_ENABLE_PYTHON=1 to enable)"
    if os.environ.get("AUREON_PYTHON_REQUIRE_NO_NETWORK", "1") != "0" and not _no_network():
        return "error: this system can't run python without network access, and that is required here"

    def limits():
        resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
        resource.setrlimit(resource.RLIMIT_AS, (256 * 2**20,) * 2)
        resource.setrlimit(resource.RLIMIT_FSIZE, (10 * 2**20,) * 2)
        resource.setrlimit(resource.RLIMIT_NPROC, (32, 32))

    with tempfile.TemporaryDirectory() as tmp:
        try:
            r = subprocess.run(_no_network() + [sys.executable, "-I", "-c", code], cwd=tmp, capture_output=True, text=True, timeout=20,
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
    "check_site": (check_site, _fn("check_site", "passive security-header check of one of the owner's verified sites", {"domain": {"type": "string"}}, ["domain"])),
    "run_python": (run_python, _fn("run_python", "run a short python snippet and return its output", {"code": {"type": "string"}}, ["code"])),
}


def call_tool(name: str, arguments: str | dict) -> str:
    if name not in TOOLS:
        return f"error: unknown tool {name!r}"
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
    except (ValueError, TypeError):
        return "error: arguments were not valid json"
    if not isinstance(args, dict):
        return "error: arguments must be a json object"
    fn, schema = TOOLS[name]
    allowed = schema["function"]["parameters"]["properties"]
    args = {k: v for k, v in args.items() if k in allowed}
    try:
        return str(fn(**args))
    except Exception as e:  # bad model arguments must not crash the agent
        return f"error: {type(e).__name__}: {e}"
