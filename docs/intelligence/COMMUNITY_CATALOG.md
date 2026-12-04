# Community models (experimental)

Community catalog version **2026.12.04**, read from live Ollama pages on 2026-12-04. Generated from `config/community_catalog.json` by `scripts/model_catalog_docs.py`; edit the catalog, not this page.

These models are optional and experimental. Jarvis never downloads, recommends or selects one automatically, never ships their weights, and starts each in chat-only mode. Tools need Jarvis's own tests to pass and the user's confirmation on the PC (see [Community models and permissions](COMMUNITY_MODELS.md)). Nothing in this list has been benchmarked by Jarvis yet: the speed, memory and quality of each model on a given PC are measured on that PC, never assumed. The first stable release does not depend on any of them.

EXPERIMENTAL community models, kept apart from the official catalog. Nothing here is downloaded, recommended or selected automatically; a model is used only when the user picks it, and it starts chat-only. Facts (publisher, upstream model, tag, quantization, size, listing digest, license text) were read from live Ollama pages on the date shown; fields the page did not show are null. license.commercial is set only where the license is Apache-2.0, MIT or stated on the page; Llama, Gemma and BigCode licenses are null until read in full. Tool-calling badges are the listing's claim: Jarvis verifies with its own test. Hugging Face cards for huihui-ai repos were not readable (HTTP 401), so hf_repo is null for them.

| Model | Ollama tag | Kind | Based on | Publisher | Download (quantization) | Licence | Commercial use | Tool badge on listing |
|---|---|---|---|---|---|---|---|---|
| Qwen3 8B abliterated (huihui_ai) | `huihui_ai/qwen3-abliterated:8b-v2-q4_K_M` | abliterated / abliterated | Qwen3 | huihui_ai | 5 GB Q4_K_M | Apache License Version 2.0, January 2004 | allowed | yes |
| Gemma 4 12B abliterated (huihui_ai) | `huihui_ai/gemma-4-abliterated:12b-q4_K` | multimodal / abliterated | gemma-4 | huihui_ai | 7.6 GB Q4_K_M | Apache License Version 2.0, January 2004 | allowed | yes |
| Qwen3.5 9B abliterated (huihui_ai) | `huihui_ai/qwen3.5-abliterated:9b-q4_K` | multimodal / abliterated | qwen3.5 | huihui_ai | 6.6 GB Q4_K_M | Apache License Version 2.0, January 2004 | allowed | yes |
| DeepSeek-R1 Distill 14B abliterated (huihui_ai) | `huihui_ai/deepseek-r1-abliterated:14b-qwen-distill-q4_K_M` | reasoning / abliterated | deepseek-r1 (14b-qwen-distill tag) | huihui_ai | 9 GB Q4_K_M | MIT License | allowed | no |
| Qwen2.5-Coder 14B abliterated (huihui_ai) | `huihui_ai/qwen2.5-coder-abliterate:14b-instruct-q4_K_M` | coding / abliterated | Qwen2.5-Coder | huihui_ai | 9 GB Q4_K_M | Apache License Version 2.0, January 2004 | allowed | yes |
| Qwen3-VL 8B instruct abliterated (huihui_ai) | `huihui_ai/qwen3-vl-abliterated:8b-instruct-q4_K_M` | multimodal / abliterated | qwen3-vl | huihui_ai | 6.1 GB Q4_K_M | Apache License Version 2.0, January 2004 | allowed | yes |
| Mistral Small 3 24B Instruct 2501 abliterated (huihui_ai) | `huihui_ai/mistral-small-abliterated:24b-instruct-2501-q4_K_M` | abliterated / abliterated | Mistral-Small-24B-Instruct-2501 | huihui_ai | 14 GB Q4_K_M | Apache License Version 2.0, January 2004 | allowed | yes |
| gpt-oss 20B abliterated (huihui_ai) | `huihui_ai/gpt-oss-abliterated:20b-mxfp4` | abliterated / abliterated | gpt-oss | huihui_ai | 14 GB F16 | Apache License Version 2.0, January 2004 | allowed | yes |
| Llama 3.2 3B instruct abliterated (huihui_ai) | `huihui_ai/llama3.2-abliterate:3b-instruct-q4_K_M` | abliterated / abliterated | Llama-3.2 | huihui_ai | 2.2 GB Q4_K_M | LLAMA 3.2 COMMUNITY LICENSE AGREEMENT | not checked | yes |
| Gemma 3 4B abliterated (huihui_ai) | `huihui_ai/gemma3-abliterated:4b-q8_0` | abliterated / abliterated | gemma-3-release | huihui_ai | 5 GB Q8_0 | Gemma Terms of Use | not checked | no |
| Phi-4 14B abliterated (huihui_ai) | `huihui_ai/phi4-abliterated:14b-q4_K_M` | abliterated / abliterated | phi-4 | huihui_ai | 9.1 GB Q4_K_M | MIT License | allowed | no |
| Qwen3-Coder 30B-A3B instruct abliterated (huihui_ai) | `huihui_ai/qwen3-coder-abliterated:30b-a3b-instruct-q4_K_M` | coding / abliterated | qwen3-coder | huihui_ai | 19 GB Q4_K_M | Apache License Version 2.0, January 2004 | allowed | no |
| Dolphin 3.0 Llama 3.1 8B abliterated (huihui_ai) | `huihui_ai/dolphin3-abliterated:8b` | abliterated / abliterated | Dolphin3.0-Llama3.1-8B | huihui_ai | 4.9 GB Q4_K_M | LLAMA 3.1 COMMUNITY LICENSE AGREEMENT | not checked | yes |
| Dolphin 3.0 Llama 3.1 8B | `dolphin3:8b` | uncensored / uncensored-finetune | Llama 3.1 8B | cognitivecomputations (Ollama library) | 4.9 GB Q4_K_M | LLAMA 3.1 COMMUNITY LICENSE AGREEMENT | not checked | no |
| Dolphin Mistral 7B (v2.8) | `dolphin-mistral:7b` | uncensored / uncensored-finetune | Mistral 0.2 | cognitivecomputations (Ollama library) | 4.1 GB Q4_0 | Apache License Version 2.0, January 2004 | allowed | no |
| Dolphin 2.9 Llama 3 8B | `dolphin-llama3:8b` | uncensored / uncensored-finetune | Llama 3 | cognitivecomputations (Ollama library) | 4.7 GB Q4_0 | META LLAMA 3 COMMUNITY LICENSE AGREEMENT | not checked | no |
| DolphinCoder 7B (StarCoder2) | `dolphincoder:7b` | coding / fine-tune | StarCoder2 7B | cognitivecomputations (Ollama library) | 4.2 GB Q4_0 | BigCode Open RAIL-M v1 License Agreement | not checked | no |
| Hermes 3 8B | `hermes3:8b` | community-finetune / fine-tune | Not stated on the Ollama listing | NousResearch (Ollama library) | 4.7 GB Q4_0 | META LLAMA 3 COMMUNITY LICENSE AGREEMENT | not checked | yes |

## What is not verified

- The tool badge is the listing's claim. Jarvis counts a model's tool use only after its own tests.
- Memory use and speed are measured on each PC; none are listed here.
- Commercial use was not checked for 7 model(s) whose licence text was not read in full (Llama, Gemma and BigCode terms). Read the licence before any commercial use.
- Each model keeps its own licence and any acceptable-use terms of its upstream model; modified weights may add the publisher's own conditions.
