# aureon

aureon is houseofasher's open AI model. It reads text and images and runs
on ordinary hardware.

It is built from Qwen3.5-9B (Apache 2.0). It is the same model, compressed
to a third of its size, renamed, with a safer chat template and better
defaults. Its personality will be added later as a separate system prompt;
nothing about it is baked into the weights.

| | Qwen3.5-9B | aureon |
| --- | --- | --- |
| Size on disk | 19.3 GB | 5.8 GB model + 0.9 GB vision |
| Memory to run | ~20 GB | 6.2 GB measured, with vision and a 4K context |
| Reads images and video | yes | yes (vision kept at 16-bit) |
| Speed-up head (mtp) | yes | yes, switched on in `serve.sh` |
| Thinking | on by default | off by default, on per request |
| Control-token injection from user or tool text | possible | blocked |

## Files

| File | What it is |
| --- | --- |
| `aureon-9b-Q4_K_M.gguf` | the language model, 4-bit, with the mtp head |
| `aureon-9b-mmproj-f16.gguf` | the vision encoder |
| `SHA256SUMS` | checksums for both |

The `.gguf` files are too large for git. They are attached to this repo's
GitHub release, or you can rebuild them yourself (below). The model file is
split into parts; keep them in one folder and point llama.cpp at the first
(`...-00001-of-0000N.gguf`).

## Run it

Needs [llama.cpp](https://github.com/ggml-org/llama.cpp) built from December
2026 or later. It must support the `qwen35` architecture and `--spec-type draft-mtp`.

```sh
scripts/serve.sh /path/to/aureon-files /path/to/llama-server
# then any OpenAI-compatible client at http://127.0.0.1:8080/v1
```

To think step by step on one request, send
`"chat_template_kwargs": {"enable_thinking": true}`.

## Build it yourself

```sh
scripts/fetch_base.sh base                         # 19.3 GB, checked against pinned sha256s
scripts/build.sh base /path/to/llama.cpp dist      # ~45 GB free disk, ~8 GB RAM
scripts/verify.sh dist
```

On 8 GB of RAM the conversion needs some swap and must run alone.

## Tested (25 Dec 2026, 2-core CPU, no GPU)

- **Identity:** "who are you?" → "I am Aureon, an AI model made by houseofasher."
  It still says that when a user message tries to smuggle in a fake system turn that renames it.
- **Vision:** a picture of a red square and a blue circle → "The image contains a red square and a blue circle."
- **Compression cost** (4 × 512-token chunks of English text, against the 16-bit model):
  same top prediction 93.8% of the time, perplexity +4.9% (5.86 → 6.15),
  mean KL divergence 0.038. This is a small sample.
- **Speed:** 2.2 tokens/s without mtp, 3.1 tokens/s with mtp on code (87 of 93
  drafted tokens accepted). This was a 2-core test machine; an 8-core laptop
  will be several times faster.
- **Template:** `python3 -m pytest tests/` (14 tests), including a check with
  the real tokenizer that Qwen's template lets a user open a system turn and
  aureon's does not.

## What changed from Qwen3.5-9B

- `model/chat_template.jinja`: user and tool text are cleaned (see
  SECURITY.md), there is a default aureon identity, thinking is off by
  default, and a bug with tool results at the start of a chat is fixed.
  Normal chats render the same as before.
- `model/tokenizer_config.json`: removed its second copy of the chat template.
- `model/generation_config.json`: new, with Qwen's non-thinking settings.
- `model/gguf-metadata.json`: name aureon, organization houseofasher, base model credited.
- `vocab.json`, `merges.txt` and Qwen's README are not used; `tokenizer.json` holds the same data.
- `config.json` and the image and video settings are unchanged.

## Names that stay

Some names are technical identifiers, not branding: `qwen35`,
`Qwen3_5ForConditionalGeneration` and `Qwen2Tokenizer`. Software uses them to
find the right code, so renaming them breaks every loader. The credit to Qwen
in `LICENSE`, `NOTICE` and the file metadata is required by the license.
Everything a user sees says aureon.

## License

Apache 2.0. See `LICENSE` and `NOTICE`. Security notes: `SECURITY.md`.
