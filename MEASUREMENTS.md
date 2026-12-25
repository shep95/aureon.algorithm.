# measurements

all on a 2-core cpu without a gpu, 25 dec 2026. llama.cpp 5090ef2 unless noted; 1.2 numbers use 0376b39.

## compression quality

against the full 16-bit model, 4 × 512-token chunks of english technical text that was not
used for calibration. calibration: 32 × 512 tokens of eaddario/imatrix-calibration
(combined_all_micro), measured on a 6-bit copy.

| build | size | same top prediction | perplexity vs 16-bit | mean KL divergence |
| --- | --- | --- | --- | --- |
| 4-bit, uncalibrated (1.0) | 5.8 gb | 93.8% | +4.9% | 0.038 |
| **4-bit, calibrated (1.1)** | 5.8 gb | **95.5%** | **+2.0%** | **0.019** |
| 3-bit, calibrated | 4.8 gb | 89.9% | +3.6% | 0.066 |

the 3-bit build saves only 1 gb because the 248k-word vocabulary tables stay at higher
precision. aureon-mini (2b) is the build for phones.

## conversation memory (kv cache)

three fixed prompts at temperature 0. 16-bit, 8-bit and 4-bit memory gave the same answers to
two of them; on the third, both 8-bit and 4-bit picked a different near-tie word ("other colors"
instead of "longer red wavelengths"), both correct. 8-bit is the default; 4-bit is available
with AUREON_KV=q4_0.

## memory and speed (1.0 build)

6.2 gb resident with vision and a 4k context. 2.2 tokens/s without the speed-up head,
3.1 tokens/s with it on code (87 of 93 drafted tokens accepted).

## aureon-mini (Qwen3.5-2B)

same method; calibration 40 × 512 tokens measured on the 16-bit 2b model.

| build | size | same top prediction | perplexity vs 16-bit | mean KL divergence |
| --- | --- | --- | --- | --- |
| 4-bit, uncalibrated | 1.3 gb | 91.3% | +3.4% | 0.045 |
| **4-bit, calibrated** | 1.3 gb | **94.2%** | **+2.8%** | **0.023** |
| 8-bit, calibrated | 2.1 gb | 98.9% | +0.3% | 0.001 |

vision encoder 0.67 gb. 3.7 gb resident with vision and an 8k context. 11–12.5 tokens/s on the
same 2-core cpu (104 of 132 drafted tokens accepted on code). identity: "i am aureon, an ai model
created by house of asher."

## speed settings (1.2, llama.cpp 0376b39, 9b 4-bit)

| setting | prompt reading | writing |
| --- | --- | --- |
| baseline (repack on, flash attention on) | 21.2 tok/s | 2.48 tok/s |
| repack off (weights stay pageable) | 24.1 tok/s | 2.04 tok/s |
| flash attention off | 20.4–21.5 tok/s | 2.44–2.55 tok/s (no real difference) |

mtp speed-up head, temperature 0, 96 tokens (writing speed, drafted tokens accepted):

| guesses ahead | code | prose |
| --- | --- | --- |
| off | 2.40 | 2.45 |
| 2 | 2.44 (55/79) | 2.24 (51/86) |
| 3 | 2.34 (58/108) | 2.15 (54/119) |
| 4 | 2.28 | 1.97 |
| 6 | 1.93 | 1.58 |

on two cores the head costs more than it saves, so serve.sh turns it on only with 8+ cores or
a gpu. the 1.0 note of "3.1 tok/s with mtp" compared different prompts and is superseded.

prompt cache: the personality (about 524 tokens) is read once (29.6 s here); later messages reuse it
and read only the new words. branches are now kept stable through a conversation so the cached
prompt isn't thrown away when the topic shifts.

memory under a 6.4 gb limit without swap (about what an 8 gb laptop has left after the os; 9b, 4-bit, 8k context):

| repack | vision | result |
| --- | --- | --- |
| on | on | ran out of memory while loading vision |
| off | on | weights didn't stay cached: re-read from disk at ~100 mb/s, 0.22–0.25 tok/s |
| on | off | steady 2.2–2.3 tok/s, 5.9 gb in use, no disk reads |

serve.sh therefore loads the 9b's vision only with 12 gb or more; aureon-mini handles images on
small machines. the 1.0 note of "6.2 gb with vision" was measured with swap on.
