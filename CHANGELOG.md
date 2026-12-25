# changelog

## unreleased
- gateway: thinking levels, injection screening, keys, rate limits, tools, agent loop
- personality: core plus eight branches with a router
- eval: own test set and red-team suite
- calibrated (imatrix) 4-bit and a 3-bit build, 4-bit conversation memory, prompt cache
- readme with banner and diagrams; automatic hugging face sync; release signing

## 1.0 (25 dec 2026)
- Qwen3.5-9B compressed to 4-bit (5.8 gb) with the mtp speed-up head; vision kept at 16-bit
- chat template: user and tool text can't inject control tokens or fake tool turns; thinking off by
  default; a tool-result-first rendering bug fixed
- pinned, checksum-verified base download; build, serve and verify scripts
