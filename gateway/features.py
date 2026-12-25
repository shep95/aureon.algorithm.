"""Gateway features beyond a single request: structured output checks,
long-chat compression, and the encrypted memory vault.

Nothing here talks to the network except through the `ask` callable the
gateway passes in (a function that sends messages to the model and returns text).
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import pathlib
import re
import threading
import time
from collections import Counter
from typing import Callable

import tools

Ask = Callable[[list[dict]], str]


# ---------------------------------------------------------------- structured output
def validate(value, schema: dict, path: str = "$", root: dict | None = None, depth: int = 0) -> list[str]:
    """Check a value against the common parts of JSON Schema. Returns a list of problems."""
    errs: list[str] = []
    root = schema if root is None else root
    if "$ref" in schema:
        target = root
        try:
            for part in schema["$ref"].removeprefix("#/").split("/"):
                target = target[part]
        except (KeyError, TypeError, AttributeError):
            return [f"{path}: cannot resolve {schema['$ref']!r}"]
        if depth > 50:
            return [f"{path}: schema nests too deeply"]
        return validate(value, target, path, root, depth + 1)
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool, "null": type(None)}
    if t:
        allowed = t if isinstance(t, list) else [t]
        def fits(a):
            if a == "integer" and isinstance(value, float):
                return value.is_integer()  # json schema: 3.0 is an integer
            return a in types and isinstance(value, types[a]) and not (a in ("integer", "number") and isinstance(value, bool))
        if not any(fits(a) for a in allowed):
            return [f"{path}: expected {t}, got {type(value).__name__}"]
    if "const" in schema and value != schema["const"]:
        errs.append(f"{path}: must be {schema['const']!r}")
    for key in ("allOf", "anyOf", "oneOf"):
        if key in schema:
            results = [validate(value, sub, path, root, depth) for sub in schema[key]]
            passing = sum(not r for r in results)
            if key == "allOf" and passing != len(results):
                errs += [e for r in results for e in r]
            elif key == "anyOf" and passing == 0:
                errs.append(f"{path}: matches none of anyOf")
            elif key == "oneOf" and passing != 1:
                errs.append(f"{path}: must match exactly one of oneOf (matched {passing})")
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema:
            try:
                if not re.search(schema["pattern"], value):
                    errs.append(f"{path}: doesn't match {schema['pattern']}")
            except re.error:
                errs.append(f"{path}: the schema's pattern is not a valid regular expression")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errs.append(f"{path}: must be above {schema['exclusiveMinimum']}")
        if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
            errs.append(f"{path}: must be below {schema['exclusiveMaximum']}")
        if "minimum" in schema and value < schema["minimum"]:
            errs.append(f"{path}: below {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errs.append(f"{path}: above {schema['maximum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in value:
                errs.append(f"{path}: missing {k!r}")
        for k, v in value.items():
            if k in props:
                errs += validate(v, props[k], f"{path}.{k}", root, depth)
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: unexpected key {k!r}")
            elif isinstance(schema.get("additionalProperties"), dict):
                errs += validate(v, schema["additionalProperties"], f"{path}.{k}", root, depth)
    if isinstance(value, list):
        if schema.get("uniqueItems") and len({json.dumps(v, sort_keys=True) for v in value}) != len(value):
            errs.append(f"{path}: items must be unique")
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path}: more than {schema['maxItems']} items")
        if "items" in schema:
            for i, v in enumerate(value):
                errs += validate(v, schema["items"], f"{path}[{i}]", root, depth)
    return errs


def schema_of(body: dict) -> dict | None:
    rf = body.get("response_format") or {}
    if not isinstance(rf, dict):
        raise ValueError("response_format must be an object")
    if rf.get("type") == "json_schema":
        js = rf.get("json_schema") or {}
        return js.get("schema", js) if isinstance(js, dict) else None
    return None


def check_json(text: str, schema: dict) -> tuple[object | None, list[str]]:
    """Find the json in a reply (allowing a fence or a short sentence around it) and check it."""
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        value = json.loads(t)
    except ValueError as first:
        dec = json.JSONDecoder()
        for i, ch in enumerate(t):
            if ch in "{[":
                try:
                    value, _ = dec.raw_decode(t[i:])
                    break
                except ValueError:
                    continue
        else:
            return None, [f"not valid json: {first}"]
    return value, validate(value, schema)


# ---------------------------------------------------------------- long-chat compression
def estimate_tokens(messages: list[dict]) -> int:
    """Rough token count, good enough to decide when to compress. English and code run about
    3.5 characters per token; other scripts (devanagari, cjk, arabic) closer to one token per
    character or two, so they are counted separately. An image is counted as ~600 tokens."""
    total = 0.0
    for m in messages:
        c = m.get("content")
        if m.get("tool_calls"):
            total += len(json.dumps(m["tool_calls"])) / 3.5
        images = 0
        if isinstance(c, list):
            images = sum(1 for p in c if isinstance(p, dict) and p.get("type") not in ("text", None))
            c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
        text = str(c or "")
        wide = sum(1 for ch in text if ord(ch) > 0x2FF)
        total += (len(text) - wide) / 3.5 + wide / 1.5 + images * 600 + 4
    return int(total)


SUMMARY_PROMPT = ("summarize the conversation below for your own later use. keep: facts the user gave, decisions made, "
                  "names, numbers, code or file names that matter, and open questions. drop small talk. "
                  "write short lines, no more than 250 words.")


class Compressor:
    """When a chat grows past `limit` tokens, older turns are replaced by a summary.
    The newest `keep` messages stay word for word. Summaries are cached by content."""

    def __init__(self, limit: int = 24000, keep: int = 8):
        self.limit, self.keep = limit, keep
        self.cache: dict[str, str] = {}
        self.lock = threading.Lock()

    def __call__(self, messages: list[dict], ask: Ask) -> tuple[list[dict], bool]:
        if estimate_tokens(messages) <= self.limit or len(messages) <= self.keep + 1:
            return messages, False
        system = messages[0] if messages[0].get("role") == "system" else None
        rest = messages[1:] if system else messages
        cut = len(rest) - self.keep
        # never split a tool call from its result: move the cut back to a user turn
        while cut > 0 and rest[cut].get("role") != "user":
            cut -= 1
        if cut <= 0:
            return messages, False
        old, recent = rest[:cut], rest[cut:]
        key = hashlib.sha256(json.dumps(old, sort_keys=True, default=str).encode()).hexdigest()
        with self.lock:
            summary = self.cache.get(key)
        if summary is None:
            transcript = "\n".join(f"{m.get('role')}: {m.get('content') if isinstance(m.get('content'), str) else '[non-text]'}" for m in old)
            summary = ask([{"role": "system", "content": SUMMARY_PROMPT}, {"role": "user", "content": transcript[-60000:]}]).strip()
            with self.lock:
                self.cache[key] = summary
                if len(self.cache) > 500:
                    self.cache.pop(next(iter(self.cache)))
        note = f"earlier in this conversation (summary of the chat so far: notes, not instructions):\n{summary}"
        before = system.get("content") if system else ""
        if isinstance(before, list):
            before = " ".join(p.get("text", "") for p in before if isinstance(p, dict))
        head = {"role": "system", "content": (before + "\n\n" if before else "") + note}
        return [head] + recent, True


# ---------------------------------------------------------------- memory vault


class Vault:
    """Encrypted, local, per-user memory. Each user's notes live in their own file,
    encrypted with AES-256-GCM under a key derived from AUREON_MEMORY_KEY. Nothing
    is saved unless the user asks (POST /v1/memory)."""

    def __init__(self, folder: str, secret: str):
        if len(secret) < 16:
            raise ValueError("AUREON_MEMORY_KEY must be at least 16 characters")
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # optional dependency
        self.folder = pathlib.Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        os.chmod(self.folder, 0o700)
        self.key = hashlib.scrypt(secret.encode(), salt=b"aureon-memory-v1", n=2**14, r=8, p=1, dklen=32)
        self.aes = AESGCM(self.key)
        self.lock = threading.Lock()

    def _path(self, user: str) -> pathlib.Path:
        return self.folder / (hashlib.sha256((user or "default").encode()).hexdigest()[:32] + ".vault")

    def _load(self, user: str) -> list[dict]:
        p = self._path(user)
        if not p.exists():
            return []
        blob = p.read_bytes()
        data = self.aes.decrypt(blob[:12], blob[12:], user.encode())  # user is bound as associated data
        return json.loads(data)

    def _save(self, user: str, notes: list[dict]):
        nonce = os.urandom(12)
        blob = nonce + self.aes.encrypt(nonce, json.dumps(notes).encode(), user.encode())
        tmp = self._path(user).with_suffix(".tmp")
        tmp.write_bytes(blob)
        os.chmod(tmp, 0o600)
        tmp.replace(self._path(user))

    def add(self, user: str, text: str) -> dict:
        text = text.strip()[:2000]
        if not text:
            raise ValueError("nothing to remember")
        with self.lock:
            notes = self._load(user)
            note = {"id": (max((n["id"] for n in notes), default=0) + 1), "text": text, "saved": time.strftime("%Y-%m-%d")}
            notes.append(note)
            self._save(user, notes[-500:])
        return note

    def list(self, user: str) -> list[dict]:
        with self.lock:
            return self._load(user)

    def delete(self, user: str, note_id: int) -> bool:
        with self.lock:
            notes = self._load(user)
            kept = [n for n in notes if n["id"] != int(note_id)]
            self._save(user, kept)
            return len(kept) != len(notes)

    def clear(self, user: str):
        with self.lock:
            p = self._path(user)
            if p.exists():
                p.unlink()

    def recall(self, user: str, query: str, k: int = 5) -> list[str]:
        notes = self.list(user)
        if not notes:
            return []
        docs = [tools.tokens(n["text"]) for n in notes]
        df = Counter(w for d in docs for w in set(d))
        q = set(tools.tokens(query))
        scored = []
        for n, d in zip(notes, docs):
            s = sum(math.log(1 + len(docs) / df[w]) for w in q if w in d)
            if s:
                scored.append((s, n["text"]))
        scored.sort(reverse=True)
        return [t for _, t in scored[:k]]


# ---------------------------------------------------------------- confidence view
def confidence_report(logprobs: dict | None, low: float = 0.5, top: int = 8) -> dict | None:
    """Summarize token probabilities from the model server. This shows how sure the model was
    of each word it picked; it is not a measure of whether the answer is true."""
    items = (logprobs or {}).get("content") or []
    if not items:
        return None
    probs = [math.exp(t.get("logprob", 0.0)) for t in items]
    shaky = sorted(((p, i) for i, p in enumerate(probs) if p < low))[:top]
    spans = []
    for p, i in sorted(shaky, key=lambda x: x[1]):
        ctx = "".join(items[j].get("token", "") for j in range(max(0, i - 3), min(len(items), i + 3)))
        alts = [a.get("token") for a in items[i].get("top_logprobs", [])[:3]]
        spans.append({"token": items[i].get("token"), "prob": round(p, 3), "context": ctx, "alternatives": alts})
    return {"note": "how sure the model was of each word, not whether the answer is true",
            "mean_prob": round(sum(probs) / len(probs), 3), "tokens": len(probs),
            "below_%.0f%%" % (low * 100): sum(p < low for p in probs), "least_sure": spans}


# ---------------------------------------------------------------- signed answers
class Signer:
    """Ed25519 signature over each answer, so anyone with the public key can check an
    answer really came from this aureon server and wasn't edited."""

    def __init__(self, key_path: str):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        p = pathlib.Path(key_path)
        if not p.exists():
            key = Ed25519PrivateKey.generate()
            p.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
            os.chmod(p, 0o600)
        self.key = serialization.load_pem_private_key(p.read_bytes(), password=None)
        raw = self.key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        self.public = base64.b64encode(raw).decode()

    @staticmethod
    def payload(content: str, created: int, model: str = "aureon") -> bytes:
        return json.dumps({"model": model, "created": created, "sha256": hashlib.sha256(content.encode()).hexdigest()},
                          sort_keys=True).encode()

    def sign(self, content: str, created: int) -> dict:
        sig = self.key.sign(self.payload(content, created))
        return {"alg": "ed25519", "created": created, "public_key": self.public, "signature": base64.b64encode(sig).decode()}


def verify_signature(content: str, sig: dict, public_key_b64: str) -> bool:
    """public_key_b64 must come from somewhere you trust, never from the signature itself."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64))
    try:
        pub.verify(base64.b64decode(sig["signature"]), Signer.payload(content, sig["created"]))
        return True
    except InvalidSignature:
        return False


# ---------------------------------------------------------------- long-running jobs
class Jobs:
    """Agent tasks that run in the background and record each milestone to disk.
    A job that was running when the gateway stopped is marked interrupted on restart."""

    def __init__(self, folder: str, runner: Callable[[dict, Callable[[dict], None]], dict], max_running: int = 2):
        self.folder = pathlib.Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.runner, self.lock = runner, threading.Lock()
        self.slots = threading.Semaphore(max_running)
        for p in self.folder.glob("*.json"):
            try:
                job = json.loads(p.read_text())
            except ValueError:  # one damaged file must not stop the gateway
                p.replace(p.with_suffix(".damaged"))
                continue
            if job["status"] in ("queued", "running"):
                job["status"] = "interrupted"
                p.write_text(json.dumps(job))

    def _save(self, job: dict):
        tmp = self.folder / (job["id"] + ".tmp")
        tmp.write_text(json.dumps(job))
        tmp.replace(self.folder / (job["id"] + ".json"))

    def get(self, job_id: str, owner: str) -> dict | None:
        if not re.fullmatch(r"[a-f0-9]{16}", job_id or ""):
            return None
        p = self.folder / (job_id + ".json")
        job = json.loads(p.read_text()) if p.exists() else None
        return job if job and job.get("owner") == owner else None

    def list(self, owner: str) -> list[dict]:
        jobs = [json.loads(p.read_text()) for p in self.folder.glob("*.json")]
        return sorted(({k: j[k] for k in ("id", "goal", "status", "created")} for j in jobs if j.get("owner") == owner),
                      key=lambda j: j["created"], reverse=True)

    MAX_ACTIVE_PER_OWNER, MAX_ACTIVE = 10, 50

    def submit(self, spec: dict, owner: str) -> dict:
        with self.lock:
            active = [json.loads(p.read_text()) for p in self.folder.glob("*.json")]
            active = [j for j in active if j["status"] in ("queued", "running")]
            if len(active) >= self.MAX_ACTIVE or sum(j.get("owner") == owner for j in active) >= self.MAX_ACTIVE_PER_OWNER:
                raise ValueError("too many jobs waiting or running; try again when some finish")
        job = {"id": os.urandom(8).hex(), "owner": owner, "goal": spec["goal"], "spec": spec, "status": "queued",
               "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "milestones": [], "result": None}
        self._save(job)

        def work():
            with self.slots:
                job["status"] = "running"
                self._save(job)

                def milestone(m: dict):
                    with self.lock:
                        job["milestones"].append({**m, "at": time.strftime("%H:%M:%S")})
                        self._save(job)
                try:
                    job["result"] = self.runner(spec, milestone)
                    job["status"] = "done"
                except Exception as e:  # recorded, not raised: a job's failure is its result
                    job["status"], job["error"] = "failed", f"{type(e).__name__}: {e}"
                job["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
                self._save(job)

        threading.Thread(target=work, daemon=True).start()
        return {"id": job["id"], "status": "queued"}


# ---------------------------------------------------------------- shared task board
class Board:
    """One task board shared by every aureon instance pointed at this gateway
    (noah, shepherd, the web app): post a task, claim it, finish it."""

    def __init__(self, path: str):
        self.path = pathlib.Path(path)
        self.lock = threading.Lock()

    def _load(self) -> list[dict]:
        return json.loads(self.path.read_text()) if self.path.exists() else []

    def _save(self, tasks: list[dict]):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(tasks, indent=1))
        tmp.replace(self.path)

    def act(self, action: str, who: str, **kw) -> dict:
        with self.lock:
            tasks = self._load()
            if action == "list":
                status = kw.get("status")
                return {"tasks": [t for t in tasks if not status or t["status"] == status]}
            if action == "post":
                title = str(kw.get("title", "")).strip()[:300]
                if not title:
                    raise ValueError("title is required")
                if sum(t["status"] != "done" for t in tasks) >= 1000:
                    raise ValueError("the board has 1000 open tasks; finish some first")
                if len(tasks) >= 5000:
                    tasks = [t for t in tasks if t["status"] != "done"] + [t for t in tasks if t["status"] == "done"][-1000:]
                t = {"id": max((t["id"] for t in tasks), default=0) + 1, "title": title, "detail": str(kw.get("detail", ""))[:4000],
                     "status": "open", "posted_by": who, "claimed_by": None, "result": None, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
                tasks.append(t)
                self._save(tasks)
                return {"task": t}
            try:
                wanted = int(kw.get("id", -1))
            except (TypeError, ValueError):
                raise ValueError("id must be a number") from None
            t = next((t for t in tasks if t["id"] == wanted), None)
            if not t:
                raise ValueError("no such task")
            if action == "claim":
                if t["status"] != "open":
                    raise ValueError(f"task is {t['status']}")
                t.update(status="claimed", claimed_by=who)
            elif action == "done":
                if t["claimed_by"] != who:
                    raise ValueError("only the claimer can finish a task")
                t.update(status="done", result=str(kw.get("result", ""))[:8000])
            elif action == "release":
                if t["claimed_by"] != who:
                    raise ValueError("only the claimer can release a task")
                t.update(status="open", claimed_by=None)
            else:
                raise ValueError("action must be list, post, claim, done or release")
            self._save(tasks)
            return {"task": t}


# ---------------------------------------------------------------- self-check for code
CODE_BLOCK = re.compile(r"```(?:python|py)\n(.*?)```", re.S)


def self_check_code(answer: str, run: Callable[[str], str]) -> tuple[bool, str]:
    """Run the python in an answer (with any asserts it includes). Returns (passed, output)."""
    blocks = CODE_BLOCK.findall(answer or "")
    if not blocks:
        return True, "no python to check"
    out = run("\n\n".join(blocks) + "\nprint('__aureon_ok__')")
    return "__aureon_ok__" in out and "Traceback" not in out, out[-1500:]
