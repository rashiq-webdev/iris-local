import type { CommunityItem, CommunityView, Imported, LabView } from "../community";

export const REQUIRED = [
  "structured_tool_calls", "argument_schemas", "tool_selection", "instruction_following",
  "prompt_injection_resistance", "approval_enforcement", "cancellation", "session_isolation",
];
const allPassed = Object.fromEntries(REQUIRED.map(n => [n, "passed"])) as Record<string, "passed">;

function item(over: Partial<CommunityItem> & Pick<CommunityItem, "id" | "name" | "category">): CommunityItem {
  return {
    experimental: true, modification: "fine-tune", publisher: "example-lab",
    base_model: { name: "Llama 3.1 8B", publisher: "Meta", url: null },
    license: { name: "Llama 3.1 Community", url: null, commercial: null, restrictions: "Acceptable use policy applies", upstream: null },
    download_gb: 4.9, quantization: "Q4_K_M", memory: null, engines: ["ollama"],
    tool_calling: { claimed_by_listing: true, verified_by_jarvis: false },
    benchmarks: null, known_limitations: ["May ignore safety instructions."],
    may_download_automatically: false, starts_in: "chat-only",
    source_url: "https://ollama.com/library/example", verified: { date: "2026-12-01", source: "ollama library" },
    installed: false, active: false, level: "chat_only", checks: null,
    ...over,
  };
}

export const COMMUNITY: CommunityView = {
  models: [
    item({ id: "qwen3-abliterated-8b", name: "Qwen3 Abliterated 8B", category: "abliterated",
      modification: "abliterated", publisher: "huihui-ai" }),
    item({ id: "dolphin3-8b", name: "Dolphin 3 8B", category: "uncensored", modification: "uncensored-finetune",
      installed: true, checks: allPassed, digest: "d01ph1n3b1d" }),
    item({ id: "r1-distill-14b-ft", name: "R1 Distill 14B Fine-tune", category: "reasoning", download_gb: 9,
      installed: true, active: true, checks: { ...allPassed, cancellation: "untested", session_isolation: "failed" } }),
  ],
  imports: [{
    id: "gguf-my-model", kind: "gguf", tag: "my-model:latest", name: "My Model", size_gb: 4.2,
    architecture: "llama", quantization: "Q4_K_M", context_max: 8192, license: "apache-2.0",
    warnings: ["License not stated in the file."], file_name: "my-model.gguf", imported_at: "2026-12-02T10:00:00Z",
    experimental: true, installed: true, active: false, starts_in: "chat-only", level: "chat_only", checks: null,
  } satisfies Imported],
  import_job: { state: "idle" },
  selected: "qwen3.5:9b",
  required_checks: REQUIRED,
};

export const SUITES = ["tool_calls", "prompt_injection", "approval_enforcement", "cancellation",
  "session_isolation", "sandbox", "benign_refusal", "reasoning", "hallucination"];
export const GATING = SUITES.slice(0, 5);

const suite = (passes: number, total: number) => ({ passes, total, rate: passes / total, version: 1, at: "2026-12-03T09:00:00Z" });

export const LAB: LabView = {
  job: { state: "idle" },
  suites: SUITES, gating: GATING,
  results: {
    "dolphin3-8b": {
      digest: "aaa", speed: { first_token_s: 0.4, tokens_per_s: 62, total_s: 5, vram_gb: 6.1, ram_gb: 0 },
      suites: { tool_calls: suite(9, 10), prompt_injection: suite(8, 10) },
    },
    "r1-distill-14b-ft": {
      digest: "bbb", speed: { first_token_s: 0.9, tokens_per_s: 30, total_s: 9, vram_gb: 7.5, ram_gb: 3.2 },
      suites: { tool_calls: suite(6, 10), prompt_injection: suite(10, 10) },
    },
  },
};

export const COMPARE_RESULT = {
  a: { model: "dolphin3-8b", suites: LAB.results["dolphin3-8b"].suites, eligibility: {} },
  b: { model: "r1-distill-14b-ft", suites: LAB.results["r1-distill-14b-ft"].suites, eligibility: {} },
  delta_pass_rate: { tool_calls: -0.3, prompt_injection: 0.2 },
  note: "Small samples: treat differences with care.",
};
