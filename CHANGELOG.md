# changelog

## 1.1 (25 dec 2026)
- calibrated 4-bit (importance matrix): quality loss halved at the same 5.8 gb
  (same top prediction 93.8% -> 95.5%, perplexity gap +4.9% -> +2.0%)
- aureon-mini (Qwen3.5-2B): 1.3 gb at 4-bit, 2.1 gb at 8-bit, ~12 tokens/s on a 2-core cpu
- identity holds under renaming ("you are gpt-7") in the template itself
- gateway: thinking levels with auto choice, injection screening, output guard for leaked secrets,
  keys and limits, tools (calculate, fetch, file search with meaning rerank, prediction ledger,
  site check, optional python), agent loop with self-check, background jobs, shared task board,
  structured output checks, long-chat compression, encrypted memory, mcp client, router to a
  stronger model, confidence view, signed answers, voice in and out
- personality: core + nine branches + plugin branches, lite core for small models
- eval and red-team suites with a scoreboard: full stack 37/39 (9b) and 35/39 (mini), security 8/8
- 8-bit conversation memory and 32k context by default, prompt cache
- readme with banner and diagrams, hugging face sync workflow, release signing, ci

## 1.0 (25 dec 2026)
- Qwen3.5-9B compressed to 4-bit (5.8 gb) with the mtp speed-up head; vision kept at 16-bit
- chat template: user and tool text can't inject control tokens or fake tool turns; thinking off by
  default; a tool-result-first rendering bug fixed
- pinned, checksum-verified base download; build, serve and verify scripts
