import type { Benchmark, HubModel, HubView, Purpose } from "../aiHub";

const modelDir = "C:\\Users\\you\\.ollama\\models";
const hardware: HubView["hardware"] = {
  schema: 1,
  os: { name: "Windows", version: "10.0.26100", build: 26100, release: "11", arch: "AMD64" },
  cpu: {
    name: "Intel(R) Core(TM) i9-14900HX", vendor: "intel", arch: "x64",
    cores_physical: 24, cores_logical: 32,
    features: { sse4_2: true, avx: true, avx2: true, avx512f: false },
  },
  memory: { total_gb: 31.7, available_gb: 1.7 },
  gpus: [
    {
      name: "Intel(R) UHD Graphics", vendor_id: 32902, vendor: "intel", integrated: true,
      dedicated_vram_gb: 0.1, shared_memory_gb: 15.9, acceleration: ["vulkan"],
      driver: null, free_vram_gb: null,
    },
    {
      name: "NVIDIA GeForce RTX 4070 Laptop GPU", vendor_id: 4318, vendor: "nvidia", integrated: false,
      dedicated_vram_gb: 7.8, shared_memory_gb: 15.9, acceleration: ["cuda", "vulkan"],
      driver: "616.56", free_vram_gb: 0,
    },
  ],
  primary_gpu: 1,
  storage: { model_dir: modelDir, free_gb: 292.4, total_gb: 951.6 },
  power: { on_battery: false, battery_percent: 100 },
  engines: {
    llamacpp: { configured: false, endpoint: null },
    colibri: { configured: true, endpoint: "http://127.0.0.1:11437" },
    ollama: { endpoint: "http://127.0.0.1:11436", version: "0.40.16", running: true },
  },
  models: [
    {
      name: "qwen3.5:2b", size_gb: 2.5,
      digest: "0689d44085e06d165161a8a9a1731344278cfb5aade63a3c3dbdb48ab54b130a",
      parameter_size: "1.9B", quantization: "Q8_0", family: "qwen35",
    },
    {
      name: "qwen3.5:9b", size_gb: 6.1,
      digest: "56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90",
      parameter_size: "9.0B", quantization: "Q4_K_M", family: "qwen35",
    },
  ],
  loaded: ["qwen3.5:9b"], errors: [],
};

const measuredAt = "2026-12-02T13:10:07+00:00";
const oldTestAt = "2026-12-01T14:00:00+00:00";
const benchmarks: Record<string, Benchmark> = {
  "qwen3.5-9b": {
    tag: "qwen3.5:9b", digest: hardware.models.find(m => m.name === "qwen3.5:9b")!.digest, at: measuredAt,
    bench: {
      first_token_s: 0.092, tokens_per_s: 81.25, total_s: 3.638, cold_load_s: 10.108,
      vram_gb: 2.18, ram_gb: 0, num_ctx: 4096, was_loaded: false, at: measuredAt,
      prompts: [{
        prompt: "english", first_token_s: 0.088, tokens_per_s: 80.87, total_s: 0.88,
        reply_preview: "Hello! How can I help?",
      }],
    },
    tool_test: {
      passes: 4, total: 4, score: 1, passed: true, at: measuredAt, version: 2,
      by_category: { routing: [2, 2], language: [1, 1], arguments: [1, 1] },
      cases: [
        { case: "time", passed: true, category: "routing" },
        { case: "weather", passed: true, category: "routing" },
        { case: "language", passed: true, category: "language" },
        { case: "volume", passed: true, category: "arguments" },
      ],
    },
  },
  "qwen3.5-2b": {
    tag: "qwen3.5:2b", digest: hardware.models.find(m => m.name === "qwen3.5:2b")!.digest, at: oldTestAt,
    tool_test: { passes: 4, total: 4, score: 1, passed: true, at: oldTestAt },
  },
};

const apache = {
  name: "Apache-2.0", url: "https://www.apache.org/licenses/LICENSE-2.0",
  commercial: true, restrictions: "",
};
const lowRam = "Only 1.7 GB of RAM is currently available.";
const gpuReason = (need: string) =>
  `Fits on the NVIDIA GeForce RTX 4070 Laptop GPU: needs ${need} GB of the 5.7 GB available for AI next to Jarvis's voices.`;

interface Sample {
  tag: string; name: string; params: number; download: number; need: number;
  purposes: Purpose[]; recommended: Purpose[]; reason: string;
  placement?: HubModel["fit"]["placement"]; fitClass?: HubModel["fit"]["class"];
  notes?: string; quant?: string; active?: number; license?: HubModel["license"];
  toolsVerified?: boolean;
}

function sample(s: Sample): HubModel {
  const family = s.tag.split(":")[0];
  const coder = family === "qwen2.5-coder";
  const installed = hardware.models.some(m => m.name === s.tag);
  const loaded = hardware.loaded.includes(s.tag);
  const id = s.tag.replace(":", "-");
  return {
    id, name: s.name, family,
    publisher: family === "gemma4" ? "Google DeepMind" : family === "gpt-oss" ? "OpenAI" : "Qwen (Alibaba)",
    params_b: s.params, active_params_b: s.active ?? null, moe: s.active != null,
    engines: { ollama: { tag: s.tag, quantization: s.quant ?? "Q4_K_M", download_gb: s.download } },
    source_url: `https://ollama.com/library/${s.tag}`,
    context: { max_tokens: coder ? 32768 : family === "gpt-oss" ? 131072 : 262144, recommended_tokens: 4096 },
    capabilities: { tools: true, reasoning: !coder, vision: !coder && family !== "gpt-oss", coding: coder },
    license: s.license ?? apache, purposes: s.purposes, recommended_for: s.recommended,
    notes: s.notes ?? "", installed, loaded,
    benchmark: benchmarks[id] ?? null, tools_verified: s.toolsVerified ?? false,
    fit: {
      class: s.fitClass ?? "compatible", placement: s.placement === undefined ? "gpu" : s.placement,
      context_tokens: 4096, need_gb: s.need, estimate: !loaded, measured: loaded,
      gpu_budget_gb: 5.65, ram_budget_gb: 27.7, reasons: [s.reason],
      warnings: s.tag === "qwen3.5:0.8b" ? [] : [lowRam],
    },
  };
}

export const HUB: HubView = {
  catalog: {
    version: "2026.12.02", updated: "2026-12-02",
    notes: "Verified against the Ollama library on the date shown. Memory figures are ESTIMATES " +
      "(weights + context cache + overhead; Qwen3.5/3.6 calibrated on one measured load); Jarvis measures " +
      "real use on each PC and prefers that. Cloud-only tags are excluded. listing_digest is the short hash " +
      "on the library page (it can differ from the installed digest for tags that ship two builds); " +
      "Ollama verifies each layer's sha256 when it downloads.",
  },
  hardware, reflex_only: false,
  benchmarks,
  models: [
    sample({
      tag: "qwen3.5:0.8b", name: "Qwen3.5 0.8B", params: 0.75, download: 1.3,
      quant: "Q8_0", need: 1.5, purposes: ["lite"], recommended: ["lite"], reason: gpuReason("about 1.5"),
    }),
    sample({
      tag: "qwen3.5:2b", name: "Qwen3.5 2B", params: 1.88, download: 2.7, quant: "Q8_0",
      need: 2.6, purposes: ["lite", "voice"], recommended: ["lite", "voice"], reason: gpuReason("about 2.6"),
    }),
    sample({
      tag: "qwen3.5:4b", name: "Qwen3.5 4B", params: 4.21, download: 3.3, need: 3.1,
      purposes: ["lite", "voice", "balanced"], recommended: ["voice", "balanced"],
      reason: gpuReason("about 3.1"), notes: "Jarvis's approved small everyday model.",
    }),
    sample({
      tag: "qwen3.5:9b", name: "Qwen3.5 9B", params: 8.95, download: 6.6, need: 5.16,
      purposes: ["voice", "balanced"], recommended: ["voice", "balanced"], reason: gpuReason("5.2"),
      notes: "Jarvis's default everyday and Jarvis Live model (tested with tools on an 8 GB RTX 4070).",
      toolsVerified: true,
    }),
    sample({
      tag: "gemma4:26b", name: "Gemma 4 26B (MoE)", params: 25.2, active: 3.8, download: 19, need: 18.1,
      purposes: ["deep"], recommended: ["deep"], fitClass: "cpu_fallback", placement: "hybrid",
      reason: "Fits the HYBRID memory budget of 33.4 GB (needs about 18.1 GB, 3.8B active parameters).",
      notes: "Mixture of experts (26b-a4b).",
    }),
    sample({
      tag: "qwen2.5-coder:3b", name: "Qwen2.5 Coder 3B", params: 3.09, download: 1.9, need: 2.3,
      purposes: ["coding"], recommended: [], reason: gpuReason("about 2.3"),
      license: {
        name: "Qwen Research License", url: "https://ollama.com/library/qwen2.5-coder:3b/blobs/45fc3ea7579a",
        commercial: false,
        restrictions: "Non-commercial: research or evaluation purposes only; commercial use needs a separate licence from Alibaba Cloud.",
      },
      notes: "Non-commercial licence, unlike the other Qwen2.5 Coder sizes.",
    }),
    sample({
      tag: "qwen2.5-coder:7b", name: "Qwen2.5 Coder 7B", params: 7.62, download: 4.7, need: 5.3,
      purposes: ["coding"], recommended: ["coding"], reason: gpuReason("about 5.3"),
    }),
    sample({
      tag: "gpt-oss:120b", name: "GPT-OSS 120B (MoE)", params: 117, download: 65, need: 60.3,
      purposes: ["deep"], recommended: [], fitClass: "insufficient_memory", placement: null, quant: "MXFP4",
      reason: "Needs about 60.3 GB, exceeding the 33.4 GB combined memory budget.",
      notes: "Mixture of experts; the page says it fits a single 80 GB GPU.",
    }),
  ],
  recommendations: {
    lite: ["qwen3.5-0.8b", "qwen2.5-coder-1.5b", "qwen3.5-2b"],
    voice: ["qwen3.5-9b", "qwen3.5-2b", "qwen3.5-4b"],
    balanced: ["qwen3.5-9b", "qwen3.5-4b", "gemma3-4b"],
    coding: ["qwen2.5-coder-7b", "qwen2.5-coder-1.5b", "qwen3-coder-30b"],
    deep: ["gemma4-26b"],
  },
  other_installed: [], selected: "qwen3.5:9b",
  download: {
    model: null, id: null, name: null, running: false, state: "idle", status: "idle",
    completed: 0, total: 0, percent: null, speed_bps: null, eta_s: null,
    error: null, already_installed: false, started: null,
  },
  storage: { model_dir: modelDir, free_gb: 313.928994816, used_by_models_gb: 9.234222362 },
};
