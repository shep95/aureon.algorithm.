"""Assemble aureon's system prompt: the core, plus the branches this conversation needs.

    from persona.build import system_prompt
    prompt = system_prompt(messages)

    python3 -m persona.build "help me debug this flask route"     # print the prompt it would use
    python3 -m persona.build --all > persona/aureon-full.txt       # every branch, for apps without routing

The core is always included. Branches are picked from the last user message
(and the one before it, for follow-ups); at most three are added so the prompt
stays short enough for a small model to follow.
"""
from __future__ import annotations

import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
MAX_BRANCHES = 3

# branch -> pattern that pulls it in. commands (@axrlen, /automate) always win.
ROUTES = {
    "prediction": r"@axrlen|\b(predict|prediction|forecast|outcome|will .* (win|happen|rise|fall)|future of|odds)\b",
    "automate": r"(^|\s)/automate\b|\b(automate|run (it|this) end to end|do all (the )?tasks)\b",
    "security": r"\b(secur|vulnerab|exploit|pentest|red[- ]?team|hack(?!athon)|attack|malware|phish|xss|sql injection|csrf|cve|threat|auth(entication|orization)?|encrypt|firewall|scan)\w*",
    "software": r"\b(code|coding|bug|debug|function|api|backend|frontend|deploy|refactor|repo|python|javascript|typescript|rust|react|sql|server|database|compile|test(s|ing)?)\b|```",
    "design": r"\b(design|ui|ux|layout|colou?r|font|typograph|animation|motion|logo|aesthetic|theme|landing page|mockup|figma)\w*",
    "research": r"\b(research|sources?|study|studies|paper|evidence|history of|compare|investigate|look up|news|propaganda)\b",
    "spiritual": r"\b(god|scripture|bible|quran|gita|veda|vedic|spiritual|soul|karma|dharma|religio\w*|prayer|vishnu|shiva|brahma|allah|jesus|krishna|buddha|astrolog\w*)\b",
    "math-science": r"\b(math|equation|calculate|physics|chemistry|biology|probability|statistics|integral|derivative|quantum|gravity|energy)\b",
}
_TRIGGER = re.compile(r"^<!--\s*triggers:\s*(.+?)\s*-->\s*\n", re.S)


_ROUTE_CACHE: dict = {"key": None, "routes": None}


def _routes() -> dict[str, re.Pattern]:
    """Cached until a branch file is added, removed or edited (checked by name and mtime)."""
    files = sorted((HERE / "branches").glob("*.md"))
    key = (str(HERE), tuple((f.name, f.stat().st_mtime) for f in files))
    if _ROUTE_CACHE["key"] != key:
        _ROUTE_CACHE.update(key=key, routes=_build_routes())
    return _ROUTE_CACHE["routes"]


def _build_routes() -> dict[str, re.Pattern]:
    """Built-in routes, plus any branch file that declares its own on its first line:
    <!-- triggers: regex -->. Drop a new .md file into branches/ and it's live (a plugin)."""
    routes = {k: re.compile(v, re.I) for k, v in ROUTES.items()}
    for path in sorted((HERE / "branches").glob("*.md")):
        m = _TRIGGER.match(path.read_text())
        if m and path.stem not in routes:
            try:
                routes[path.stem] = re.compile(m.group(1), re.I)
            except re.error:
                pass  # a broken trigger in a plugin never breaks the router
    return routes


def _text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


def _pick_for(text: str, routes: dict) -> list[str]:
    hits = []
    for name, rx in routes.items():
        n = len(rx.findall(text))
        if n:
            command = name in ("prediction", "automate") and ("@axrlen" in text or "/automate" in text)
            hits.append((command, n, name))
    hits.sort(key=lambda h: (h[0], h[1]), reverse=True)
    return [name for _, _, name in hits]


def pick_branches(messages: list[dict]) -> list[str]:
    """Branches are added as the conversation reaches new topics and then kept, in the order they
    were first needed. The system prompt then stays identical from turn to turn (so the model
    server reuses its cache instead of re-reading the whole chat) and changes at most three times."""
    routes = _routes()
    chosen: list[str] = []
    for m in messages:
        if m.get("role") != "user":
            continue
        for name in _pick_for(_text(m.get("content")), routes):
            if len(chosen) >= MAX_BRANCHES:
                break
            if name not in chosen:
                chosen.append(name)
    return chosen


def load(name: str) -> str:
    if name != "core" and not re.fullmatch(r"[a-z0-9_-]+", name):
        raise ValueError(f"bad branch name {name!r}")
    path = HERE / ("core.md" if name == "core" else f"branches/{name}.md")
    return _TRIGGER.sub("", path.read_text(), count=1).strip()


LITE = False  # small models (aureon-mini): short core, at most one branch


def system_prompt(messages: list[dict] | None = None, branches: list[str] | None = None, lite: bool | None = None) -> str:
    lite = LITE if lite is None else lite
    chosen = branches if branches is not None else pick_branches(messages or [])
    if lite:
        return "\n\n".join([(HERE / "core-lite.md").read_text().strip()] + [load(b) for b in chosen[:1]])
    return "\n\n".join([load("core")] + [load(b) for b in chosen])


def all_branches() -> list[str]:
    return sorted(p.stem for p in (HERE / "branches").glob("*.md"))


if __name__ == "__main__":
    if sys.argv[1:] == ["--all"]:
        print(system_prompt(branches=all_branches()))
    else:
        msg = " ".join(sys.argv[1:])
        print("branches:", pick_branches([{"role": "user", "content": msg}]), file=sys.stderr)
        print(system_prompt([{"role": "user", "content": msg}]))
