#!/usr/bin/env python3
"""Draw the README diagrams as SVG in aureon's golden-brown, cream palette.

    python3 scripts/make_diagrams.py        # writes assets/*.svg
"""
import pathlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "assets"
# golden-brown creamy modernism: cream paper, warm panels, espresso text, gold and bronze accents
BG, PANEL, EDGE = "#f3ebdd", "#fbf7ef", "#e0d2bc"
EMBER, GOLD, TEAL, SKY = "#b5652e", "#a8812f", "#7c5a3a", "#5a4632"
TEXT, DIM = "#2a1f16", "#7d6b58"
FONT = "Inter, 'Helvetica Neue', Arial, sans-serif"


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Svg:
    def __init__(self, w, h, title):
        self.w, self.h, self.parts = w, h, []
        self.parts.append(f'<rect width="{w}" height="{h}" rx="18" fill="{BG}"/>')
        # the banner's thin golden geometry: a faint circle and a horizon line
        self.parts.append(f'<circle cx="{w - 150}" cy="{h // 2}" r="{h * 0.42:.0f}" fill="none" stroke="{GOLD}" stroke-opacity="0.22"/>')
        self.parts.append(f'<line x1="0" y1="{h - 30}" x2="{w}" y2="{h - 30}" stroke="{GOLD}" stroke-opacity="0.25"/>')
        self.text(36, 48, title.upper(), 15, TEXT, spacing=3.5, weight=600)

    def text(self, x, y, s, size=13, fill=TEXT, anchor="start", spacing=0.3, weight=400):
        self.parts.append(f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
                          f'letter-spacing="{spacing}" fill="{fill}" text-anchor="{anchor}">{esc(s)}</text>')

    def box(self, x, y, w, h, title, lines=(), accent=EMBER):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{PANEL}" stroke="{EDGE}"/>')
        self.parts.append(f'<rect x="{x}" y="{y + 14}" width="3" height="{h - 28}" rx="1.5" fill="{accent}"/>')
        self.text(x + 18, y + 28, title.upper(), 12, accent, spacing=2.2, weight=600)
        for i, line in enumerate(lines):
            self.text(x + 18, y + 50 + i * 19, line, 12.5, TEXT if i == 0 else DIM)

    def arrow(self, x1, y1, x2, y2, color=GOLD, label=None):
        self.parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="1.4" '
                          f'stroke-opacity="0.85" marker-end="url(#a{color[1:]})"/>')
        if label:
            self.text((x1 + x2) / 2, (y1 + y2) / 2 - 7, label, 11, DIM, anchor="middle")

    def save(self, name):
        markers = "".join(
            f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in (GOLD, EMBER, TEAL, SKY))
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
               f'role="img" aria-label="{name}"><defs>{markers}</defs>' + "".join(self.parts) + "</svg>")
        (OUT / f"{name}.svg").write_text(svg)


def architecture():
    s = Svg(1100, 380, "how aureon runs")
    s.box(36, 90, 230, 210, "your apps", ["any openai-compatible app", "noah  ·  shepherd", "aureon.asherin.com", "lm studio  ·  scripts", "", "talk to one address:", "/v1/chat/completions", "/v1/agent"], SKY)
    s.box(318, 90, 290, 210, "aureon gateway", ["the guard in front", "keys  ·  rate limits", "thinking: off · low · high · max", "hidden-text + injection screening", "personality: core + branches", "tools: calculate · fetch · search", "agent loop with a step budget"], EMBER)
    s.box(660, 90, 190, 210, "llama-server", ["the engine", "aureon chat template", "control-token cleaning", "mtp speed-up head", "4-bit kv memory", "prompt cache"], TEAL)
    s.box(900, 90, 166, 210, "aureon model", ["the weights", "9b · 4-bit", "5.8 gb", "vision 0.9 gb", "text · images", "video"], GOLD)
    s.arrow(268, 195, 314, 195, SKY)
    s.arrow(610, 195, 656, 195, EMBER)
    s.arrow(852, 195, 896, 195, TEAL)
    s.text(36, 340, "runs on your own machine. nothing leaves it unless a tool you enabled fetches a public page.", 12, DIM)
    s.save("architecture")


def build_pipeline():
    s = Svg(1100, 360, "how aureon is built")
    steps = [("fetch", "pinned qwen3.5-9b", SKY), ("verify", "sha256 of every shard", TEAL), ("assemble", "aureon template + config", EMBER),
             ("convert", "gguf, full quality", GOLD), ("calibrate", "importance matrix", EMBER), ("compress", "4-bit · 3-bit", GOLD),
             ("test", "eval + red-team suite", TEAL), ("publish", "checksums · release · hf", SKY)]
    w, gap, y = 118, 15, 110
    for i, (t, sub, c) in enumerate(steps):
        x = 36 + i * (w + gap)
        s.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="120" rx="12" fill="{PANEL}" stroke="{EDGE}"/>')
        s.parts.append(f'<circle cx="{x + 22}" cy="{y + 26}" r="11" fill="none" stroke="{c}"/>')
        s.text(x + 22, y + 30, str(i + 1), 11, c, anchor="middle", weight=600)
        s.text(x + 14, y + 66, t.upper(), 12, c, spacing=2, weight=600)
        words, line, lines = sub.split(), "", []
        for wd in words:
            if len(line + " " + wd) > 16:
                lines.append(line); line = wd
            else:
                line = (line + " " + wd).strip()
        lines.append(line)
        for j, l in enumerate(lines):
            s.text(x + 14, y + 88 + j * 16, l, 11.5, DIM)
        if i < len(steps) - 1:
            s.arrow(x + w + 1, y + 60, x + w + gap - 1, y + 60)
    s.text(36, 290, "scripts/fetch_base.sh  →  scripts/build.sh  →  eval/run_eval.py  →  scripts/verify.sh", 12.5, TEXT)
    s.text(36, 312, "any mismatch in a checksum stops the build. the same steps run on any machine with ~45 gb of disk and 8 gb of memory.", 12, DIM)
    s.save("build-pipeline")


def request_flow():
    s = Svg(1100, 400, "what happens to a message")
    row = [("1  arrive", ["key checked", "rate limit", "size limit"], SKY),
           ("2  clean", ["hidden unicode out", "old thinking out", "tool text fenced"], EMBER),
           ("3  shape", ["personality branches", "thinking level", "length cap"], GOLD),
           ("4  answer", ["template cleans", "control tokens", "model replies"], TEAL),
           ("5  act", ["tool calls run", "results checked", "budget enforced"], EMBER)]
    w, gap = 190, 22
    for i, (t, lines, c) in enumerate(row):
        x = 36 + i * (w + gap)
        s.box(x, 100, w, 150, t, lines, c)
        if i < len(row) - 1:
            s.arrow(x + w + 2, 175, x + w + gap - 2, 175)
    s.parts.append(f'<path d="M {36 + 4 * (w + gap) + w / 2} 252 C {36 + 4 * (w + gap) + w / 2} 320, {36 + 3 * (w + gap) + w / 2} 320, {36 + 3 * (w + gap) + w / 2} 254" fill="none" stroke="{EMBER}" stroke-opacity="0.7" marker-end="url(#a{EMBER[1:]})"/>')
    s.text(36 + 3.5 * (w + gap) + w / 2, 338, "agent loop: until done or out of steps", 11.5, DIM, anchor="middle")
    s.text(36, 372, "simple question, simple answer: the gateway turns thinking off for short everyday questions and on for proofs, plans and debugging.", 12, DIM)
    s.save("request-flow")


def security_layers():
    s = Svg(1100, 420, "layers of protection")
    layers = [("files", "pinned base · sha256 checksums · safetensors and gguf only · no remote code", SKY),
              ("template", "user and tool text cannot become control tokens or fake tool turns", TEAL),
              ("gateway", "keys · rate limits · hidden-text removal · injection fencing · secret redaction", EMBER),
              ("tools", "no code in the calculator · fetch refuses internal addresses on every hop · search can't leave its folder", GOLD),
              ("server", "local by default · refuses a public address without a key · no slot inspection", SKY)]
    for i, (name, desc, c) in enumerate(layers):
        y = 84 + i * 62
        inset = i * 16
        s.parts.append(f'<rect x="{36 + inset}" y="{y}" width="{1028 - 2 * inset}" height="50" rx="10" fill="{PANEL}" stroke="{c}" stroke-opacity="0.55"/>')
        s.text(58 + inset, y + 31, name.upper(), 12, c, spacing=2.2, weight=600)
        s.text(170 + inset, y + 31, desc, 12.5, TEXT)
    s.save("security-layers")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    architecture(); build_pipeline(); request_flow(); security_layers()
    print("wrote", sorted(p.name for p in OUT.glob("*.svg")))
