#!/usr/bin/env python3
"""Publish aureon to Hugging Face (houseofasher/aureon.v1).

    HF_TOKEN=... python3 scripts/sync_hf.py                  # card, docs, code, assets
    HF_TOKEN=... python3 scripts/sync_hf.py --weights dist   # also upload the .gguf files and checksums
    python3 scripts/sync_hf.py --dry-run                     # show what would be uploaded

The token is read from the environment only; it is never written to disk or
printed. In GitHub Actions it comes from the repository secret HF_TOKEN.
"""
import argparse
import os
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO_ID = os.environ.get("AUREON_HF_REPO", "houseofasher/aureon.v1")

FRONT_MATTER = """---
license: apache-2.0
license_link: LICENSE
base_model: Qwen/Qwen3.5-9B
base_model_relation: quantized
pipeline_tag: image-text-to-text
library_name: gguf
language:
- en
- multilingual
tags:
- aureon
- houseofasher
- asherin
- gguf
- llama.cpp
- vision
- quantized
- 4-bit
---

"""

INCLUDE = ["LICENSE", "NOTICE", "SECURITY.md", "CHANGELOG.md", "SHA256SUMS", "SHA256SUMS.sig", "allowed_signers",
           "model", "persona", "gateway", "eval", "scripts", "assets", "tests"]


def stage(dest: pathlib.Path, weights: pathlib.Path | None) -> list[str]:
    (dest / "README.md").write_text(FRONT_MATTER + (ROOT / "README.md").read_text())
    for name in INCLUDE:
        src = ROOT / name
        if src.is_dir():
            shutil.copytree(src, dest / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "results"))
        elif src.exists():
            shutil.copy2(src, dest / name)
    if weights:
        for f in sorted(weights.glob("aureon-*.gguf")) + [weights / "SHA256SUMS"]:
            if f.exists():
                os.link(f, dest / f.name) if f.stat().st_dev == dest.stat().st_dev else shutil.copy2(f, dest / f.name)
    return sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=pathlib.Path, help="folder with aureon-*.gguf and SHA256SUMS")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--message", default="sync from github")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(dir=a.weights if a.weights else None) as tmp:
        files = stage(pathlib.Path(tmp), a.weights)
        print(f"{len(files)} files for {REPO_ID}")
        if a.dry_run:
            print("\n".join(files))
            return 0
        token = os.environ.get("HF_TOKEN")
        if not token:
            print("HF_TOKEN is not set; nothing uploaded", file=sys.stderr)
            return 1
        from huggingface_hub import HfApi
        api = HfApi(token=token)
        info = api.upload_folder(repo_id=REPO_ID, repo_type="model", folder_path=tmp, commit_message=a.message,
                                 delete_patterns=[p + "/**" for p in INCLUDE if (ROOT / p).is_dir()])
        print("uploaded:", getattr(info, "commit_url", info))
    return 0


if __name__ == "__main__":
    sys.exit(main())
