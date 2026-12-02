# Model compatibility

How Jarvis decides whether a model fits a PC (`jarvis_core/recommend.py`). The same rules drive Jarvis Desktop, the
generated `HARDWARE_RECOMMENDATIONS.md` and (later) the website advisor.

## Memory needed

`need = weights + context cache × (context ÷ 8k) + overhead` at Jarvis's default 4,096-token context. These are
**estimates** from the catalog. After a model has run fully on the GPU, Jarvis records what Ollama actually used
(`model_measure`) and uses that measurement instead.

## Budgets

- **GPU**: the main *dedicated* GPU's memory, minus 0.35 GB headroom, 1.8 GB for Jarvis's voices (Whisper + Kokoro),
  0.8 GB more with Tamil speech, 0.4 GB while streaming the screen, and any other model kept loaded. Integrated GPUs
  and shared memory never count as graphics memory.
- **RAM**: total RAM minus 4 GB for Windows and Jarvis (6 GB on 32 GB+ PCs), minus the voices when they run on the CPU.

## Classes

| Class | Meaning |
|---|---|
| Recommended | Among the best few that fit, for that purpose |
| Compatible | Fits fully on the GPU at the normal context |
| Compatible with reduced context | Fits on the GPU at 2,048 tokens |
| CPU fallback | Small enough (≤ 4.5B active parameters) to answer at a usable speed from RAM |
| Slow but potentially usable | Fits in memory, but larger: noticeably slow answers |
| Experimental | Optional model; benchmark it first |
| Insufficient memory / storage | Doesn't fit in memory, or not enough disk for the download |
| Incompatible | No supported engine, or a 32-bit processor |

Warnings never change the class: low available RAM right now, no AVX2 (slow on the CPU), on battery with a large
model, or Ollama not running yet.

## Choosing

Recommendations rank models that fit by placement (GPU first), then quality for the purpose: more parameters for
balanced, coding and deep; fewer active parameters for lite. Voice keeps the model proven in Jarvis Live calls first.
Voice and Lite need tool calling. Non-commercial licences are left out unless the user allows them. When no model with
tools can run, Jarvis uses Reflex mode (deterministic commands only).
