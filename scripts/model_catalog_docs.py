"""Write docs/intelligence/MODEL_CATALOG.md and MODEL_LICENSES.md from config/model_catalog.json.

    python scripts/model_catalog_docs.py

The tables come from the catalog file, so the documentation never disagrees with what Jarvis ships.
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jarvis_core import model_catalog  # noqa: E402

DOCS = ROOT / "docs" / "intelligence"


def _caps(entry):
    caps = entry["capabilities"]
    return ", ".join(name for name in ("tools", "reasoning", "coding", "vision") if caps.get(name)) or "chat"


def catalog_doc(catalog):
    lines = [
        "# Model catalog",
        "",
        f"Catalog version **{catalog['version']}**, verified {catalog['updated']}. Generated from "
        "`config/model_catalog.json` by `scripts/model_catalog_docs.py`; edit the catalog, not this page.",
        "",
        catalog["notes"],
        "",
        "Memory is an **estimate** at Jarvis's default 4,096-token context (weights + context cache + overhead). Jarvis "
        "measures the real figure the first time a model runs fully on the GPU and uses that from then on.",
        "",
        "| Model | Ollama tag | Download | Est. memory (4k) | Params (active) | Context | Capabilities | Purposes | "
        "Status |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for entry in catalog["models"]:
        ollama = entry["engines"]["ollama"]
        params = f"{entry['params_b']:g}B" + (f" ({entry['active_params_b']:g}B)" if entry.get("active_params_b") else "")
        if entry.get("moe") and not entry.get("active_params_b"):
            params += " MoE"
        lines.append(
            f"| {entry['name']} | `{ollama['tag']}` | {ollama['download_gb']:g} GB {ollama['quantization']} | "
            f"~{model_catalog.estimate_gb(entry, 4096):g} GB | {params} | {entry['context']['max_tokens'] // 1024}k | "
            f"{_caps(entry)} | {', '.join(entry['purposes'])} | {entry['status']} |")
    lines += ["", "Status: **supported** = tested with Jarvis (tools included); **candidate** = verified to exist and "
              "fit the catalog, not yet tested with Jarvis's tools; **experimental** = optional, benchmark first.", ""]
    return "\n".join(lines)


def licenses_doc(catalog):
    lines = [
        "# Model licences",
        "",
        "Every model keeps its own licence. Jarvis never ships model weights: each one is downloaded by the user, from "
        "the Ollama library, when they choose it. Generated from `config/model_catalog.json`.",
        "",
        "- **Free local inference**: every model here runs on your PC without a subscription or cloud service.",
        "- **Open-weight** is not the same as open source: the weights are published under the licence shown.",
        "- **Commercial use**: \"no\" means the licence forbids it (research or evaluation only).",
        "",
        "| Model | Licence | Commercial use | Restrictions | Source |",
        "|---|---|---|---|---|",
    ]
    for entry in catalog["models"]:
        lic = entry["license"]
        lines.append(f"| {entry['name']} | [{lic['name']}]({lic['url']}) | {'yes' if lic['commercial'] else '**no**'} | "
                     f"{lic['restrictions'] or '-'} | [{entry['engines']['ollama']['tag']}]({entry['source_url']}) |")
    lines += ["", "## Inference engines", "",
              "| Engine | Licence | Notes |", "|---|---|---|",
              "| Ollama | MIT | Jarvis's default local engine; runs its own copy on 127.0.0.1:11436. |",
              "| llama.cpp | MIT | Optional: an existing local llama.cpp server (127.0.0.1 only). |",
              "| Colibri | Apache-2.0 | Optional deep brain for very large mixture-of-experts models (experts stream "
              "from disk). Each model keeps its own licence. |", ""]
    return "\n".join(lines)


def _hw(ram, vram=None):
    gpus = [{"name": f"{vram} GB GPU", "vendor": "nvidia", "integrated": False, "dedicated_vram_gb": vram,
             "shared_memory_gb": ram / 2, "free_vram_gb": None, "driver": None, "acceleration": ["cuda"]}] if vram else []
    return {"schema": 1, "cpu": {"arch": "x64", "features": {"avx2": True}}, "memory": {"total_gb": ram,
            "available_gb": ram / 2}, "gpus": gpus, "primary_gpu": 0 if vram else None,
            "storage": {"free_gb": 500}, "power": {"on_battery": False}, "engines": {"ollama": {"running": True}},
            "models": [], "loaded": []}


PROFILES = [("4 GB RAM, no GPU", 4, None), ("8 GB RAM, no GPU", 8, None), ("16 GB RAM, no GPU", 16, None),
            ("32 GB RAM, integrated GPU only", 32, None), ("64 GB RAM, no GPU", 64, None),
            ("128 GB RAM, no GPU", 128, None), ("16 GB RAM + 4 GB GPU", 16, 4), ("16 GB RAM + 6 GB GPU", 16, 6),
            ("32 GB RAM + 8 GB GPU", 32, 8), ("32 GB RAM + 12 GB GPU", 32, 12), ("32 GB RAM + 16 GB GPU", 32, 16),
            ("64 GB RAM + 24 GB GPU", 64, 24), ("64 GB RAM + 32 GB GPU", 64, 32), ("128 GB RAM + 48 GB GPU", 128, 48)]


def hardware_doc(catalog):
    from jarvis_core import recommend

    entries = catalog["models"]
    lines = [
        "# Hardware recommendations",
        "",
        "What Jarvis's recommendation engine (`jarvis_core/recommend.py`) picks for common PCs. Generated by "
        "`scripts/model_catalog_docs.py` from the same code and catalog the app uses, on **simulated** hardware: only "
        "an 8 GB RTX 4070 laptop (32 GB RAM) has been tested for real. On your PC, Jarvis Desktop reads the actual "
        "hardware, and measured memory replaces these estimates.",
        "",
        "Reserved before any model: 4 GB of RAM for Windows and Jarvis (6 GB on 32 GB+ PCs); on a dedicated GPU, "
        "0.35 GB headroom plus 1.8 GB for Jarvis's voices (Whisper + Kokoro; +0.8 GB with Tamil speech, +0.4 GB "
        "while streaming the screen). Shared GPU memory never counts as graphics memory.",
        "",
        "| PC | Lite | Voice | Balanced | Coding | Deep |",
        "|---|---|---|---|---|---|",
    ]
    for label, ram, vram in PROFILES:
        hw = _hw(ram, vram)
        if recommend.reflex_only(entries, hw):
            lines.append(f"| {label} | Reflex mode only: no local model runs reliably | - | - | - | - |")
            continue
        cells = []
        for purpose in model_catalog.PURPOSES:
            picks = recommend.recommend(entries, hw, purpose=purpose, limit=1)
            if not picks:
                cells.append("-")
                continue
            pick = picks[0]
            name = model_catalog.by_id(pick["id"])["name"]
            where = {"gpu": "GPU", "cpu": "CPU", "hybrid": "GPU+RAM"}[pick["placement"]]
            ctx = " (2k context)" if pick["context_tokens"] == 2048 else ""
            ctx += " (slow)" if pick.get("fit_class") == "slow" else ""
            cells.append(f"{name}, {where}{ctx}")
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines += ["", "CPU and GPU+RAM placements are slower than GPU; Jarvis says so in each model's card. Advanced users "
              "can choose any model that fits, with a warning; downloads always need confirmation.", ""]
    return "\n".join(lines)


def main():
    catalog = model_catalog.load()
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "MODEL_CATALOG.md").write_text(catalog_doc(catalog), encoding="utf-8")
    (DOCS / "MODEL_LICENSES.md").write_text(licenses_doc(catalog), encoding="utf-8")
    (DOCS / "HARDWARE_RECOMMENDATIONS.md").write_text(hardware_doc(catalog), encoding="utf-8")
    print("wrote", DOCS / "MODEL_CATALOG.md", "and MODEL_LICENSES.md")


if __name__ == "__main__":
    main()
