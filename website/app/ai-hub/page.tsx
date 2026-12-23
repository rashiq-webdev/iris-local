import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "AI Hub: find a local AI model that fits your PC",
  description: "See which local AI models fit your graphics card, memory and disk, download one with Ollama after you confirm, and measure its real speed on your own PC.",
};

const STEPS = ["Recommend", "Download (you confirm)", "Measure and test"];

export default function AiHub() {
  return (
    <>
      <p className="eyebrow">AI Hub</p>
      <h1 className="mt-4 max-w-4xl text-4xl font-bold leading-tight">
        Local model discovery, hardware-aware sizing, and your own tests.
      </h1>
      <p className="mt-4 max-w-2xl text-lg text-muted">
        Iris helps you choose a local model that fits your PC, downloads it only after you confirm, and then measures it on your own machine.
      </p>

      <ol aria-label="How the AI Hub works" className="mt-8 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl border border-line bg-panel px-4 py-3 sm:inline-flex">
        {STEPS.map((step, i) => (
          <li key={step} className="flex items-center gap-3">
            <span className="font-mono text-sm text-accent">0{i + 1}</span>
            <span>{step}</span>
            {i < STEPS.length - 1 && <span aria-hidden="true" className="text-muted">→</span>}
          </li>
        ))}
      </ol>

      <div className="mt-10 grid gap-4 lg:grid-cols-3">
        <section className="card" aria-labelledby="recommend">
          <p className="font-mono text-sm text-accent">01</p>
          <h2 id="recommend" className="mt-1 text-xl font-semibold">Recommend</h2>
          <p className="mt-2 text-muted">
            Iris reads your PC&apos;s graphics card, memory and free disk space, then estimates which models in its catalog fit,
            and where each would run: on the graphics card, split with RAM, or on the processor.
          </p>
          <p className="mt-2 text-muted">These are estimates, not measurements. They are worked out from model sizes and rules, before anything is installed.</p>
        </section>
        <section className="card" aria-labelledby="download">
          <p className="font-mono text-sm text-accent">02</p>
          <h2 id="download" className="mt-1 text-xl font-semibold">Download</h2>
          <p className="mt-2 text-muted">
            A model downloads only after you confirm, from the Ollama library. Each model keeps its own licence, and Iris never ships model weights.
          </p>
        </section>
        <section className="card" aria-labelledby="measure">
          <p className="font-mono text-sm text-accent">03</p>
          <h2 id="measure" className="mt-1 text-xl font-semibold">Measure and test</h2>
          <p className="mt-2 text-muted">
            Iris measures speed and memory on your PC and runs a tool-call test. Tools are marked verified only for the exact installed build that passed.
          </p>
        </section>
      </div>

      <section aria-labelledby="community" className="mt-10 rounded-xl border border-warn/50 bg-panel p-6 sm:p-8">
        <span className="chip chip-experimental">Experimental</span>
        <h2 id="community" className="mt-3 text-2xl font-semibold">Experimental community models</h2>
        <div className="mt-3 grid max-w-3xl gap-3 text-muted">
          <p>
            Community models are modified by people outside the original lab (for example abliterated or uncensored fine-tunes). You can also import your own.
            They are optional and off by default. Iris never downloads or switches one on automatically, and never recommends or ranks them.
          </p>
          <p>
            Each one starts chat-only. It gets Iris&apos;s tools only after Iris&apos;s own tests pass and you allow it on your PC. The permission checks stay in Iris, outside the model.
          </p>
          <p>
            The AI Security Lab tries a model against attack prompts using synthetic data and mock tools, so nothing real is touched. The lab results are kept on your PC.
          </p>
          <p>Honest note: so far one community model was tested on one PC.</p>
        </div>
      </section>

      <section aria-labelledby="advisor" className="mt-10 flex flex-wrap items-center justify-between gap-4 rounded-xl border border-accent/40 bg-panel p-6 sm:p-8">
        <div className="max-w-2xl">
          <h2 id="advisor" className="text-2xl font-semibold">Try the Hardware advisor</h2>
          <p className="mt-2 text-muted">Enter your RAM, graphics card and free disk space to see estimated fits. It runs in your browser; nothing is sent anywhere.</p>
        </div>
        <Link href="/hardware/" className="btn btn-primary">Open the Hardware advisor</Link>
      </section>
    </>
  );
}
