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

Ask = Callable[[list[dict]], str]


# ---------------------------------------------------------------- structured output
def validate(value, schema: dict, path: str = "$") -> list[str]:
    """Check a value against the common parts of JSON Schema. Returns a list of problems."""
    errs: list[str] = []
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool, "null": type(None)}
    if t:
        allowed = t if isinstance(t, list) else [t]
        ok = any(isinstance(value, types[a]) and not (a in ("integer", "number") and isinstance(value, bool)) for a in allowed if a in types)
        if not ok:
            return [f"{path}: expected {t}, got {type(value).__name__}"]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errs.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errs.append(f"{path}: longer than {schema['maxLength']}")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(f"{path}: doesn't match {schema['pattern']}")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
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
                errs += validate(v, props[k], f"{path}.{k}")
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}: unexpected key {k!r}")
    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errs.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errs.append(f"{path}: more than {schema['maxItems']} items")
        if "items" in schema:
            for i, v in enumerate(value):
                errs += validate(v, schema["items"], f"{path}[{i}]")
    return errs


def schema_of(body: dict) -> dict | None:
    rf = body.get("response_format") or {}
    if rf.get("type") == "json_schema":
        js = rf.get("json_schema") or {}
        return js.get("schema", js) if isinstance(js, dict) else None
    return None


def check_json(text: str, schema: dict) -> tuple[object | None, list[str]]:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        value = json.loads(t)
    except ValueError as e:
        return None, [f"not valid json: {e}"]
    return value, validate(value, schema)


# ---------------------------------------------------------------- long-chat compression
def estimate_tokens(messages: list[dict]) -> int:
    """Rough count (characters / 3.5); good enough to decide when to compress."""
    total = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(p.get("text", "") for p in c if isinstance(p, dict)) + " [image]" * sum(1 for p in c if isinstance(p, dict) and p.get("type") != "text")
        total += len(str(c or "")) / 3.5 + 4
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
        note = f"earlier in this conversation (summary):\n{summary}"
        head = {"role": "system", "content": (system["content"] + "\n\n" if system else "") + note}
        return [head] + recent, True


# ---------------------------------------------------------------- memory vault
_WORD = re.compile(r"[a-z0-9]+")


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
        docs = [_WORD.findall(n["text"].lower()) for n in notes]
        df = Counter(w for d in docs for w in set(d))
        q = set(_WORD.findall(query.lower()))
        scored = []
        for n, d in zip(notes, docs):
            s = sum(math.log(1 + len(docs) / df[w]) for w in q if w in d)
            if s:
                scored.append((s, n["text"]))
        scored.sort(reverse=True)
        return [t for _, t in scored[:k]]
