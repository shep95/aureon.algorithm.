# aureon security

What protects the model files, what the chat template does about prompt
injection, and what any app running aureon must still do. The app rules come
from security work on the other houseofasher projects (noah, hades, shepherd,
RADD, ADAM) and apply wherever aureon is plugged in.

## 1. The files

| Risk | What aureon does |
| --- | --- |
| Tampered or swapped base weights | `scripts/fetch_base.sh` pins one Qwen revision and `scripts/base.sha256` holds the published hash of every weight shard and the tokenizer. The build stops on any mismatch. |
| Tampered aureon builds | `build.sh` writes `SHA256SUMS` for every file it makes. `scripts/verify.sh` checks them before you load anything. |
| Code hidden inside model files | Only safetensors and GGUF are used. Neither format can run code when loaded, unlike pickle (`.bin`, `.pt`). |
| Code shipped "with" the model | aureon needs no `trust_remote_code`. Never turn it on for a file claiming to be aureon. |
| Broken downloads | The first download script for this project duplicated bytes on retry. The checksum caught it. `fetch_base.sh` now resumes with `curl -C -`, which writes each byte once. |

## 2. The chat template (`model/chat_template.jinja`)

Qwen's original template copies user and tool text straight into the prompt.
Tokenizers turn `<|im_start|>` written as text into the real control token,
so a user message, a web page or a tool result could:

- end its own turn and open a fake `system` turn with new rules,
- close a `<tool_response>` early and talk as if it were the user,
- wrap itself in `<tool_response>` and pose as a tool result.

`tests/test_template.py` shows the first attack working against Qwen's
template with the real tokenizer (4 turn openers instead of 3).

aureon's template cleans text from the `user` and `tool` roles. `<|` becomes
`< |`, and the tool and think tags get a space, so they stay readable but
are no longer control tokens. System prompts and the model's own replies are
not changed. Images and video still work. The tests also check that a normal
chat renders the same as before.

The template also fixes a bug: when a tool result was the first message, the
user block it belongs to was never opened.

This stops control-token smuggling. It does not stop a page that just says
"ignore your instructions" in plain words. The app rules below cover that.

## 3. Rules for any app that runs aureon

1. **Outside text is data, not instructions.** Web pages, files, repo notes,
   emails and tool output go in the `tool` role or are clearly marked as
   quoted. noah's lesson: a cloned repo's `.noah/` notes were read into
   every request with no trust check, so the repo could steer the agent.
   Only use project notes from folders the user trusts, and screen them.
2. **Ask before anything that can't be undone.** Deleting, sending,
   publishing, paying, pushing, rewriting history. Check every command the
   way a shell runs it (`bash -c`, `xargs`, `$( )`, `find -delete`, piping
   a download into `sh`). noah's first pattern list missed 22 of 35 such
   commands.
3. **Security tools only on verified scope.** As with hades: scan only
   domains the owner has proven by DNS, keep aggressive tools off by
   default, keep an audit trail, and refuse internal addresses and `user@host`
   tricks.
4. **No secrets in prompts or logs.** Keys stay on the server. Redact
   `key=`, `token=` and `Authorization` from anything fetched before the
   model sees it, as shepherd's fetcher does.
5. **Block internal addresses when fetching.** Refuse `localhost`, private
   ranges and `169.254.169.254` after every redirect. Shepherd's
   `fetch_url.ts` follows redirects with no such check today. That is a
   real gap.
6. **Local by default.** `scripts/serve.sh` binds to 127.0.0.1, refuses
   another address without an API key and turns off the slot-inspection
   endpoint. Put TLS and a login in front before exposing it.
7. **Limit the work.** Cap the context size, tokens per reply and requests
   per user. An endless "automate" loop needs a step budget and a stop
   condition.

## 4. What is not changed

aureon keeps Qwen's own safety training. Only the name, the template, the
defaults and the file size change. The weights are compressed and their
behaviour is otherwise left as trained.

## Reporting

Open a private security advisory on this repository.
