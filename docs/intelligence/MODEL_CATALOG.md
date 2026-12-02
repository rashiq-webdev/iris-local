# Model catalog

Catalog version **2026.12.02**, verified 2026-12-02. Generated from `config/model_catalog.json` by `scripts/model_catalog_docs.py`; edit the catalog, not this page.

Verified against the Ollama library on the date shown. Memory figures are ESTIMATES (weights + context cache + overhead; Qwen3.5/3.6 calibrated on one measured load); Jarvis measures real use on each PC and prefers that. Cloud-only tags are excluded. listing_digest is the short hash on the library page (it can differ from the installed digest for tags that ship two builds); Ollama verifies each layer's sha256 when it downloads.

Memory is an **estimate** at Jarvis's default 4,096-token context (weights + context cache + overhead). Jarvis measures the real figure the first time a model runs fully on the GPU and uses that from then on.

| Model | Ollama tag | Download | Est. memory (4k) | Params (active) | Context | Capabilities | Purposes | Status |
|---|---|---|---|---|---|---|---|---|
| Qwen3.5 0.8B | `qwen3.5:0.8b` | 1.3 GB Q8_0 | ~1.5 GB | 0.75B | 256k | tools, reasoning, vision | lite | candidate |
| Qwen3.5 2B | `qwen3.5:2b` | 2.7 GB Q8_0 | ~2.6 GB | 1.88B | 256k | tools, reasoning, vision | lite, voice | candidate |
| Qwen3.5 4B | `qwen3.5:4b` | 3.3 GB Q4_K_M | ~3.1 GB | 4.21B | 256k | tools, reasoning, vision | lite, voice, balanced | supported |
| Qwen3.5 9B | `qwen3.5:9b` | 6.6 GB Q4_K_M | ~5.6 GB | 8.95B | 256k | tools, reasoning, vision | voice, balanced | supported |
| Qwen3.5 27B | `qwen3.5:27b` | 17 GB Q4_K_M | ~13.6 GB | 26.9B | 256k | tools, reasoning, vision | deep | candidate |
| Qwen3.5 35B (MoE) | `qwen3.5:35b` | 22 GB Q4_K_M | ~17.5 GB | 34.7B MoE | 256k | tools, reasoning, vision | deep | candidate |
| Gemma 3 270M | `gemma3:270m` | 0.292 GB Q8_0 | ~0.7 GB | 0.27B | 32k | chat | lite | candidate |
| Gemma 3 1B | `gemma3:1b` | 0.806 GB Q4_K_M | ~1.2 GB | 1B | 32k | chat | lite | candidate |
| Gemma 3 4B | `gemma3:4b` | 3.4 GB Q4_K_M | ~3.8 GB | 3.88B | 128k | vision | lite, balanced | candidate |
| Gemma 3 12B | `gemma3:12b` | 8.2 GB Q4_K_M | ~8.2 GB | 11.8B | 128k | vision | balanced | candidate |
| Gemma 3 27B | `gemma3:27b` | 17 GB Q4_K_M | ~16.3 GB | 27B | 128k | vision | deep | candidate |
| Gemma 4 E2B | `gemma4:e2b` | 4.6 GB Q4_K_M | ~4.8 GB | 4.65B | 128k | tools, reasoning, vision | lite, voice | candidate |
| Gemma 4 E4B | `gemma4:e4b` | 6.6 GB Q4_K_M | ~6.6 GB | 7.52B | 128k | tools, reasoning, vision | voice, balanced | candidate |
| Gemma 4 12B | `gemma4:12b` | 8 GB Q4_K_M | ~8.1 GB | 11.9B | 256k | tools, reasoning, vision | balanced | candidate |
| Gemma 4 26B (MoE) | `gemma4:26b` | 19 GB Q4_K_M | ~18.1 GB | 25.2B (3.8B) | 256k | tools, reasoning, vision | deep | candidate |
| Gemma 4 31B | `gemma4:31b` | 20 GB Q4_K_M | ~19.1 GB | 30.7B | 256k | tools, reasoning, vision | deep | candidate |
| Qwen2.5 Coder 1.5B | `qwen2.5-coder:1.5b` | 0.986 GB Q4_K_M | ~1.4 GB | 1.54B | 32k | tools, coding | coding, lite | candidate |
| Qwen2.5 Coder 3B | `qwen2.5-coder:3b` | 1.9 GB Q4_K_M | ~2.3 GB | 3.09B | 32k | tools, coding | coding | candidate |
| Qwen2.5 Coder 7B | `qwen2.5-coder:7b` | 4.7 GB Q4_K_M | ~5.3 GB | 7.62B | 32k | tools, coding | coding | candidate |
| Qwen2.5 Coder 14B | `qwen2.5-coder:14b` | 9 GB Q4_K_M | ~9.2 GB | 14.8B | 32k | tools, coding | coding | candidate |
| Qwen2.5 Coder 32B | `qwen2.5-coder:32b` | 20 GB Q4_K_M | ~19.8 GB | 32.8B | 32k | tools, coding | coding | candidate |
| Qwen3-Coder 30B A3B (MoE) | `qwen3-coder:30b` | 19 GB Q4_K_M | ~18.3 GB | 30.5B (3.3B) | 256k | tools, coding | coding | candidate |
| Qwen3.6 27B | `qwen3.6:27b` | 18 GB Q4_K_M | ~14.4 GB | 27.3B | 256k | tools, reasoning, coding, vision | coding, deep | candidate |
| Qwen3.6 35B A3B (MoE) | `qwen3.6:35b` | 23 GB Q4_K_M | ~18.3 GB | 35.5B MoE | 256k | tools, reasoning, coding, vision | coding, deep | candidate |
| GPT-OSS 20B (MoE) | `gpt-oss:20b` | 14 GB MXFP4 | ~13.4 GB | 20.9B | 128k | tools, reasoning | deep | candidate |
| GPT-OSS 120B (MoE) | `gpt-oss:120b` | 65 GB MXFP4 | ~60.3 GB | 117B | 128k | tools, reasoning | deep | candidate |

Status: **supported** = tested with Jarvis (tools included); **candidate** = verified to exist and fit the catalog, not yet tested with Jarvis's tools; **experimental** = optional, benchmark first.
