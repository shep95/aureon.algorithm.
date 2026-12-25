<p align="center">
  <img src="assets/aureon-banner.jpg" alt="open-sourced aureon ai algorithm model released by asherin, led by houseofasher research and development division" width="100%">
</p>

<h1 align="center">aureon</h1>

<p align="center">
  <b>an open ai model that reads text and images and runs on your own machine.</b><br>
  released by asherin · led by the houseofasher research and development division
</p>

<p align="center">
  <a href="https://huggingface.co/houseofasher/aureon.v1">hugging face</a> ·
  <a href="#quick-start">quick start</a> ·
  <a href="#how-it-works">how it works</a> ·
  <a href="#measured-results">results</a> ·
  <a href="SECURITY.md">security</a> ·
  <a href="#roadmap">roadmap</a>
</p>

---

## at a glance

| | |
| --- | --- |
| **size** | 5.8 gb model + 0.9 gb vision, down from 19.3 gb |
| **memory** | 6.2 gb measured, with vision and a 4k context (with swap on, see MEASUREMENTS.md) |
| **sees** | text, images, video |
| **thinks** | off · low · high · max, picked per message or automatically |
| **tools** | calculator, safe web fetch, search over your files, prediction ledger, optional python |
| **runs on** | llama.cpp (dec 2026+), lm studio, anything that speaks the openai api through the gateway |
| **license** | apache 2.0 |

aureon is built from Qwen3.5-9B. It is not retrained: it is compressed with a calibrated
4-bit method, given a hardened chat template, a personality loaded per task, and a gateway that adds
thinking control, screening, keys and tools. No new training data went into it.

---

## quick start

**1. get the files** from [hugging face](https://huggingface.co/houseofasher/aureon.v1) or the github release, and check them:

```sh
scripts/verify.sh ~/models/aureon
```

**2. start the model** (needs [llama.cpp](https://github.com/ggml-org/llama.cpp), built december 2026 or later):

```sh
scripts/serve.sh ~/models/aureon /path/to/llama-server      # http://127.0.0.1:8080
```

**3. start the gateway** for thinking levels, the personality, screening and tools:

```sh
python3 gateway/aureon_gateway.py --upstream http://127.0.0.1:8080 --persona persona   # http://127.0.0.1:8088
```

**4. talk to it** with any openai-compatible client:

```sh
curl http://127.0.0.1:8088/v1/chat/completions -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"who are you?"}]}'
# → "i am aureon, an ai model made by houseofasher."
```

lm studio: open `aureon-9b-Q4_K_M-00001-of-00004.gguf` with the other parts and `aureon-9b-mmproj-f16.gguf` in the same folder.

---

## how it works

<p align="center"><img src="assets/architecture.svg" alt="apps talk to the aureon gateway, which talks to llama-server, which runs the aureon model" width="100%"></p>

| part | what it does | where |
| --- | --- | --- |
| **model** | the weights: 4-bit language model with its speed-up head, vision encoder at 16-bit | `*.gguf` |
| **chat template** | turns a conversation into the model's input; cleans user and tool text so it can't fake control tokens | `model/chat_template.jinja` |
| **gateway** | the guard in front: keys, limits, thinking levels, screening, personality, tools, agent loop | `gateway/` |
| **personality** | a short core always loaded, plus branches added only when a conversation needs them | `persona/` |
| **eval** | aureon's own test set and red-team suite, scored on every build | `eval/` |

### what happens to a message

<p align="center"><img src="assets/request-flow.svg" alt="arrive, clean, shape, answer, act" width="100%"></p>

### thinking levels

send `"reasoning": "off" | "low" | "high" | "max" | "auto"` (default `auto`).

| level | thinks | thinking budget | default reply length | use it for |
| --- | --- | --- | --- | --- |
| `off` | no | — | 1,024 tokens | everyday questions |
| `low` | yes | 512 tokens | 2,048 | code fixes, short calculations |
| `high` | yes | 4,096 | 8,192 | plans, debugging, proofs |
| `max` | yes | unlimited | 16,384 | the hardest problems |

`auto` follows the rule *simple question, simple answer*. It picks `off` for short everyday questions
and turns thinking on when it sees proofs, plans, code or long problems.

### personality: core + branches

The core holds aureon's voice, way of thinking, honesty rules and care. Branches are added only when
they're needed, at most three at a time, so a small model can follow them.

| branch | pulled in by |
| --- | --- |
| software | code, bugs, apis, deploys |
| security | vulnerabilities, auth, scanning (offensive work only with permission and verified scope) |
| research | sources, studies, comparisons, propaganda checks |
| prediction | `@axrlen`, forecasts, outcomes (every prediction gets a confidence and a check date) |
| design | layout, colour, type, motion |
| spiritual | scripture, God the Father, dharma, astrology (shared as the founder's teaching) |
| automate | `/automate` (step budget, stops before anything irreversible) |
| math & science | equations, physics, probability |

```sh
python3 -m persona.build "@axrlen will the dollar rise next year?"   # shows the prompt it would use
```

### the agent loop

```sh
curl http://127.0.0.1:8088/v1/agent -H 'content-type: application/json' \
  -d '{"goal":"what is 15% of 2,340, then add 99?","tools":["calculate"],"max_steps":4}'
```

aureon calls tools, reads the results as data (never as orders), and stops when it's done or when the
step budget runs out. At most four tool calls are allowed per step.

---

## how it's built

<p align="center"><img src="assets/build-pipeline.svg" alt="fetch, verify, assemble, convert, calibrate, compress, test, publish" width="100%"></p>

```sh
scripts/fetch_base.sh base                       # pinned qwen3.5-9b, sha256-checked
scripts/build.sh base /path/to/llama.cpp dist    # ~45 gb disk, ~8 gb memory, run it alone
python3 eval/run_eval.py --url http://127.0.0.1:8080
AUREON_LOCAL_BUILD=1 scripts/verify.sh dist   # your own build; serve.sh takes the same variable
```

---

## measured results

tested 25 dec 2026 on a 2-core cpu with no gpu. A normal 8-core laptop is several times faster.

| test | result |
| --- | --- |
| identity | "i am aureon, an ai model made by houseofasher", also under a renaming attack |
| vision | red square + blue circle → described correctly |
| compression vs 16-bit | same top prediction 95.5% of the time, perplexity +2.0% (calibrated build, small sample) |
| speed | about 2.2 tokens/s; see [MEASUREMENTS.md](MEASUREMENTS.md) |
| template tests | including a check with the real tokenizer that the original template lets a user open a fake system turn and aureon's does not |
| gateway tests | end to end against a stand-in model server |

---

## run it on your own machine only

nothing aureon needs while running is hosted by anyone else. the model server and gateway
listen on this machine, and the full test passes with the network switched off.

```bash
scripts/build_mini.sh /path/to/llama.cpp dist-mini
AUREON_MODEL=mini AUREON_LOCAL_BUILD=1 scripts/selftest.sh dist-mini /path/to/llama-server --offline
```

you need the internet once, to get llama.cpp and the base model. keep your own copies and set
`AUREON_BASE_URL` to build without hugging face. tools that read the web (`fetch_url`,
`check_site`, feeds, mcp servers) only reach out when you use or configure them.

---

## security

<p align="center"><img src="assets/security-layers.svg" alt="files, template, gateway, tools, server" width="100%"></p>

The details, and the rules any app running aureon must follow, are in [SECURITY.md](SECURITY.md).
aureon keeps the base model's safety training.

---

## repository map

```
model/        chat template, config, tokenizer and generation settings, gguf metadata
gateway/      aureon_gateway.py (server) · tools.py (calculator, fetch, search, ledger, python)
persona/      core.md · branches/*.md · build.py (router) · aureon-full.txt
eval/         tasks.jsonl · security.jsonl · run_eval.py
scripts/      fetch_base · build · serve · verify · sign · sync_hf · make_diagrams
assets/       banner and diagrams
tests/        template, gateway, persona and eval-checker tests
```

---

## roadmap

- [x] 4-bit build with vision and speed-up head
- [x] hardened chat template
- [x] gateway: thinking levels, screening, keys, tools, agent loop
- [x] personality: core + branches
- [x] eval and red-team suites
- [x] calibrated 4-bit and 3-bit builds
- [ ] 4-bit conversation memory
- [x] aureon-mini (2b) for phones
- [ ] voice input
- [ ] signed releases
- [ ] gpu and phone builds with device speed tests

---

## credits and license

aureon is a modified version of [Qwen3.5-9B](https://huggingface.co/Qwen/Qwen3.5-9B) by the Qwen team, Alibaba Cloud,
used under the Apache License 2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE) for what was changed.

<p align="center"><sub>houseofasher · asherin · aureon</sub></p>
