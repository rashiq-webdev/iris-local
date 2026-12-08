# "Hey Iris" model: data and tool notices

Status: provenance record for the experimental model `hey_iris.onnx` (v2) built by `scripts/iris_wake`. **The model is not
shipped and not enabled** (see `HEY_IRIS_STATUS.md`). Every licence line below was read from the primary page named in
the "Source" column on 2026-12-07; where only a mirror's card exists, that is said.

## Used by the shipped-candidate model (v2)

| Dataset or tool | Used for | Licence | Source | Attribution text |
|---|---|---|---|---|
| livekit-wakeword 2.1.4 (trainer) and livekit-wakeword-bench 0.1.2 (dataset writer) | training code | Apache-2.0 | github.com/livekit/livekit-wakeword (LICENSE, NOTICE); PyPI metadata of both packages | "Copyright 2025-2026 LiveKit, Inc." |
| livekit-wakeword pretrained encoder `livekit-wakeword-encoder-standard` (v2.0.0 release) | starting weights | Apache-2.0 for the weights | NOTICE in the repository: "The source code and the model weights (*.onnx, *.tflite, encoders.tar.gz) are licensed under the Apache License, Version 2.0" and "trained in part on synthetic speech" | same as above |
| Kokoro-82M v1.0 (via kokoro-onnx 0.6.1, MIT) | speech for positives, confusables and sentences | Apache-2.0 | huggingface.co/hexgrad/Kokoro-82M (card metadata `license: apache-2.0`) | "Kokoro-82M by hexgrad, Apache-2.0" |
| LibriSpeech (train.100, train.500) | real negative speech in training | CC BY 4.0 | openslr.org/12 ("License: CC BY 4.0") | "LibriSpeech, V. Panayotov, G. Chen, D. Povey, S. Khudanpur, ICASSP 2015, CC BY 4.0" |
| FLEURS (train, validation) | real negative speech and calibration | CC BY | huggingface.co/datasets/google/fleurs card: "All datasets are licensed under the Creative Commons license (CC-BY)"; metadata `cc-by-4.0`. Only the card was read | "FLEURS, A. Conneau et al., Google, CC BY 4.0" |
| MUSAN noise folder | training noise | CC BY 4.0 | openslr.org/17 ("License: Attribution 4.0 International (CC BY 4.0)"); copy used is the Hugging Face mirror FluidInference/musan | "MUSAN, D. Snyder, G. Chen, D. Povey, 2015, arXiv:1510.08484, CC BY 4.0" |
| Simulated room impulse responses (the `simulated_rirs` folder of RIRS_NOISES) | reverberation | Apache-2.0 | openslr.org/28 ("License: Apache 2.0") and openslr.org/26, the same simulated set ("License: Apache 2.0"); the zip's `simulated_rirs/README` says the authors generated it | "Room Impulse Response and Noise Database, T. Ko et al., OpenSLR 28, Apache-2.0" |

Evaluation only (not training): LibriSpeech test.clean, test.other, validation.clean, validation.other (CC BY 4.0, as above) and
FLEURS test en_us, hi_in, ta_in (CC BY, as above). Kokoro voices that never appear in training are the held-out positives.

## Looked at and left out on purpose

| Dataset | Why it is excluded |
|---|---|
| The real RIRs inside RIRS_NOISES | The bundle page says Apache 2.0, but its README says the real RIRs come from AIR (openslr.org/20: "License: Not stated in the download") and RWCP (openslr.org/13: "License: Research and development use only"), plus the 2014 REVERB tools (not checked). Only the simulated folder is read; this is enforced in `train.py`. |
| MIT environmental impulse responses | The dataset card says "license: unknown"; the MIT page states none. Used only in the discarded v1. |
| DNS-Challenge noise (AudioSet part) | Microsoft's README gives CC BY 4.0, but that is AudioSet's licence for its labels; the clips are third-party YouTube uploads. Used only in the discarded v1. |
| Common Voice 17 | Mozilla's terms page: "We make Mozilla's Common Voice dataset available under the Creative Commons CC0 public domain dedication." The Mozilla Data Collective datasheet (Scripted Speech 27.0 English) lists CC0-1.0 but also says "It is forbidden to re-host or re-share this dataset" and forbids speaker identification. The only copy reachable was a third-party mirror (fixie-ai) with no licence on its card, so it is not used. Used only in the discarded v1. |
| openWakeWord pre-trained models and feature models | CC BY-NC-SA 4.0 (project README): never in a public build. Not used by this pipeline. |

## Open points (why this is a record, not a clearance)

1. FLEURS: the licence rests on the Hugging Face card; no primary Google page was read.
2. The pretrained encoder's own training data is LiveKit's; its licences are not listed by LiveKit. This is the same basis as the
   already-shipped `livekit_hey_jarvis.onnx`.
3. espeak-ng (GPL) runs inside Kokoro's phonemizer during generation only; it is not part of any shipped artefact.
4. Attribution lines above must be added to `THIRD_PARTY_NOTICES.md` and `NOTICE` before any build carries the model.
5. This file is a provenance record, not legal advice.
