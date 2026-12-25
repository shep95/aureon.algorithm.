# measurements

all on a 2-core cpu without a gpu, 25 dec 2026, llama.cpp 5090ef2.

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
