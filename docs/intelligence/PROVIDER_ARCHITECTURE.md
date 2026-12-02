# Provider architecture (AI Hub)

How the pieces fit, from the hardware to a model answering. Code paths are relative to the repository root.

```
hardware.inventory()        what this PC has (all GPUs, dedicated vs shared memory, RAM, disk, power, engines)
        │
model_catalog.load()        config/model_catalog.json: verified local models and their licences
        │
recommend.classify()        does this model fit this PC, where (GPU / GPU+RAM / CPU), and why
recommend.recommend()       the best few per purpose (lite, voice, balanced, coding, deep)
        │
model_downloads             one confirmed download at a time from the catalog, through Jarvis's own Ollama
model_measure               real memory use read from Ollama after a model has run (replaces estimates)
        │
model_manager (HTTP)        /api/v1/models/choice (everyday model) and /api/v1/ai-hub… (the Hub)
        │
models.engine_for()         the brain that answers: local Ollama, llama.cpp, Colibri (deep brain), or the optional cloud
```

## Engines

| Engine | Role | Where | Status |
|---|---|---|---|
| Ollama | Default local engine for everyone | Jarvis starts its own on `127.0.0.1:11436` | Supported |
| llama.cpp | An existing local server with GGUF models | `127.0.0.1` only (`models.llamacpp_url`) | Supported as a brain; not yet in the catalog |
| Colibri | Very large mixture-of-experts models, experts streamed from disk | `127.0.0.1` only, optional deep brain | Supported as the deep brain; catalog entries later |
| Cloud (Groq, Claude) | Optional, user-enabled with consent | Internet | Separate from local AI; never listed as a free local model |

## Rules

- Local by default: nothing in the Hub contacts anything but `127.0.0.1` and the Ollama library through Ollama itself.
- One permission broker for every model and every action. A model never grants itself permissions.
- Models outside the approved list don't run tools until they pass Jarvis's tool-call tests on that PC.
- Cloud brains are never chosen automatically.
