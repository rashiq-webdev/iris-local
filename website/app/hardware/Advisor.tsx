"use client";

import { useState } from "react";

type Gpu = "nvidia" | "amd" | "intel" | "none";

interface Advice {
  brain: string;
  note: string;
  measured: boolean | null;  // null: not a recommendation, so no label
}

/**
 * Guidance from what was measured (docs/product/BENCHMARKS.md, dev PC: RTX 4070 Laptop 8 GB, 32 GB RAM) and from model
 * sizes. Anything not measured says so.
 */
export function advise(gpu: Gpu, vramGb: number, ramGb: number, diskGb: number): { fast: Advice; deep: Advice; disk: string } {
  let fast: Advice;
  if (gpu === "nvidia" && vramGb >= 8 && ramGb >= 16) {
    fast = { brain: "qwen3.5:9b on the GPU (Ollama)", measured: true,
             note: "Measured on an RTX 4070 Laptop GPU (8 GB): first words in about 0.4 s, about 40 words per second." };
  } else if (gpu !== "none" && vramGb >= 4) {
    fast = { brain: "qwen3.5:4b (Ollama)", measured: false,
             note: "Should run well on this GPU; not measured yet. The 9b model may not fit in its memory." };
  } else {
    fast = { brain: "qwen3.5:4b on the processor (Ollama)", measured: false,
             note: "Works without a graphics card, but answers are much slower; not measured yet. A cloud brain is an optional alternative." };
  }
  const deep: Advice = ramGb >= 32 && diskGb >= 40
    ? { brain: "Optional: Colibri with Qwen3.6-35B-A3B", measured: true,
        note: "Measured on the dev PC: 5–7 s to the first words on a warm prompt, about 7 words per second, 1–6 minutes on a new one. Needs most of the PC while it runs." }
    : { brain: "Not recommended on this PC", measured: null,
        note: "The deep brain needs at least 32 GB of RAM and about 40 GB of free space on a fast SSD." };
  const disk = diskGb < 15 ? "Free up space: the everyday model and the speech models need roughly 10–15 GB." : "Enough space for the everyday model and speech.";
  return { fast, deep, disk };
}

export default function Advisor() {
  const [gpu, setGpu] = useState<Gpu>("nvidia");
  const [vram, setVram] = useState(8);
  const [ram, setRam] = useState(16);
  const [disk, setDisk] = useState(100);
  const result = advise(gpu, gpu === "none" ? 0 : vram, ram, disk);
  const field = "mt-1 w-full rounded-lg border border-line bg-panel-2 px-3 py-2 text-text";
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <form className="grid gap-4 rounded-xl border border-line bg-panel p-5" onSubmit={(event) => event.preventDefault()}>
        <label className="text-sm">Graphics card
          <select className={field} value={gpu} onChange={(event) => setGpu(event.target.value as Gpu)}>
            <option value="nvidia">NVIDIA</option>
            <option value="amd">AMD</option>
            <option value="intel">Intel (Arc or integrated)</option>
            <option value="none">None / not sure</option>
          </select>
        </label>
        {gpu !== "none" && (
          <label className="text-sm">Graphics memory (GB)
            <input className={field} type="number" min={0} max={48} value={vram} onChange={(event) => setVram(Number(event.target.value))} />
          </label>
        )}
        <label className="text-sm">RAM (GB)
          <input className={field} type="number" min={4} max={256} value={ram} onChange={(event) => setRam(Number(event.target.value))} />
        </label>
        <label className="text-sm">Free disk space (GB)
          <input className={field} type="number" min={0} max={8000} value={disk} onChange={(event) => setDisk(Number(event.target.value))} />
        </label>
      </form>
      <div className="grid gap-4" aria-live="polite">
        {[["Everyday brain", result.fast], ["Deep brain", result.deep]].map(([title, item]) => {
          const advice = item as Advice;
          return (
            <section key={title as string} className="rounded-xl border border-line bg-panel p-5">
              <h3 className="text-sm uppercase tracking-wider text-muted">{title as string}</h3>
              <p className="mt-1 text-lg font-semibold">{advice.brain}</p>
              <p className="mt-1 text-muted">{advice.note}</p>
              {advice.measured !== null && (
                <p className={`mt-2 text-xs ${advice.measured ? "text-ok" : "text-warn"}`}>{advice.measured ? "Measured" : "Not measured yet"}</p>
              )}
            </section>
          );
        })}
        <p className="text-muted">{result.disk}</p>
      </div>
    </div>
  );
}
