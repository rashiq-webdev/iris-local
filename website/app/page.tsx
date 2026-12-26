import { KNOWN_PROBLEMS } from "./known-problems";
import Link from "next/link";
import { FEATURES } from "./features";
import Chip from "./components/Chip";
import Screenshots from "./Screenshots";
import { BRAND, REPO } from "./brand";
import { BUILDS, RELEASES } from "./releases";

const POINTS = [
  "Hardware-aware recommendations from your PC's graphics card, memory and disk.",
  "Speed and tool-call tests measured on your own PC.",
  "Optional experimental community models that start chat-only.",
];

const latest = RELEASES[0];
// What search engines may show about the app. Only facts that are on this page; no ratings.
const APP = {
  "@context": "https://schema.org", "@type": "SoftwareApplication", name: BRAND.product, alternateName: BRAND.assistant,
  description: BRAND.description, url: `${BRAND.siteUrl}/`, applicationCategory: "UtilitiesApplication",
  operatingSystem: "Windows 11, Android 8.0+, Ubuntu 22.04+", softwareVersion: latest.version, isAccessibleForFree: true,
  license: "https://www.apache.org/licenses/LICENSE-2.0", downloadUrl: `${BRAND.siteUrl}/download/`, sameAs: [REPO],
  offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
};

export default function Home() {
  const problem = KNOWN_PROBLEMS[latest.version]?.windows;
  const highlights = FEATURES.filter((feature) => feature.state === "verified").slice(0, 6);
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(APP) }} />
      <section className="grid items-center gap-10 py-6 sm:py-10 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <div>
          <p className="eyebrow">{BRAND.product} · Windows · Linux (beta) · Android · open source</p>
          <h1 className="mt-5 max-w-3xl text-4xl font-bold leading-tight sm:text-6xl">A private AI assistant that runs on your own PC</h1>
          <p className="mt-5 max-w-2xl text-lg text-muted">
            {BRAND.description} Meet {BRAND.assistant}, the assistant you talk to. {BRAND.tagline}
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link href="/download/#windows" className="btn btn-primary">Download for Windows</Link>
            <Link href="/download/#linux" className="btn btn-ghost">Linux (beta)</Link>
            <Link href="/download/#android" className="btn btn-ghost">Download for Android</Link>
            <a href={REPO} className="btn btn-ghost">Source code on GitHub</a>
          </div>
          {problem && (
            <p role="note" className="mt-5 max-w-2xl rounded-lg border border-accent px-4 py-3"><strong>Windows, version {latest.version}:</strong> {problem}</p>
          )}
          <p className="mt-3 text-sm text-muted">Free beta. Newest builds: {BUILDS.map((build) => `${build.title} ${build.version}`).join(", ")}. The Windows installer is not code-signed yet; the download page explains the warning and lists checksums.</p>
        </div>

        <div aria-hidden="true" className="flex items-end justify-center gap-4">
          <div className="w-full max-w-sm rounded-xl border border-line bg-panel">
            <div className="flex gap-1.5 border-b border-line px-3 py-2">
              <span className="h-2 w-2 rounded-full border border-line" />
              <span className="h-2 w-2 rounded-full border border-line" />
              <span className="h-2 w-2 rounded-full border border-accent" />
            </div>
            <div className="grid gap-2 p-4">
              <div className="h-3 w-1/3 rounded bg-panel-2" />
              <div className="h-16 rounded border border-line" />
              <div className="flex gap-2">
                <div className="h-8 flex-1 rounded border border-line" />
                <div className="h-8 w-1/3 rounded border border-accent/60" />
              </div>
            </div>
          </div>
          <div className="w-24 shrink-0 rounded-2xl border border-line bg-panel p-2">
            <div className="mx-auto mb-2 h-1 w-8 rounded bg-panel-2" />
            <div className="grid gap-2">
              <div className="h-3 w-2/3 rounded bg-panel-2" />
              <div className="h-14 rounded border border-line" />
              <div className="h-5 rounded border border-accent/60" />
            </div>
          </div>
        </div>
      </section>

      <section aria-labelledby="highlights" className="py-8">
        <h2 id="highlights" className="mb-5 text-2xl font-semibold">What works today</h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {highlights.map((feature) => (
            <article key={feature.title} className="card">
              <div className="mb-3"><Chip state={feature.state} /></div>
              <h3 className="mb-2 text-lg font-semibold">{feature.title}</h3>
              <p className="text-muted">{feature.text}</p>
            </article>
          ))}
        </div>
        <p className="mt-5"><Link href="/features/">All features, including experimental and upcoming ones →</Link></p>
      </section>

      <section aria-labelledby="aihub" className="my-8 rounded-xl border border-line bg-panel p-6 sm:p-8">
        <p className="eyebrow">AI Hub</p>
        <h2 id="aihub" className="mt-4 text-2xl font-semibold">AI Hub: your models, your hardware</h2>
        <ul className="mt-5 grid gap-3 sm:grid-cols-3">
          {POINTS.map((point, i) => (
            <li key={point} className="rounded-lg border border-line bg-bg p-4 text-muted">
              <span className="mb-1 block font-mono text-sm text-accent">0{i + 1}</span>
              {point}
            </li>
          ))}
        </ul>
        <p className="mt-5"><Link href="/ai-hub/">Explore the AI Hub →</Link></p>
      </section>

      <Screenshots />

      <section aria-labelledby="principles" className="grid gap-4 py-10 sm:grid-cols-3">
        <h2 id="principles" className="sr-only">Principles</h2>
        {[
          ["Local first", "Your AI runs on your PC. Cloud brains are optional, off by default, and ask for consent."],
          ["Free and open", "Apache-2.0. No account and no subscription."],
          ["You stay in charge", "Every device gets only the permissions you give it, and you can revoke them at once."],
        ].map(([title, text]) => (
          <div key={title} className="card">
            <h3 className="mb-1 font-semibold">{title}</h3>
            <p className="text-muted">{text}</p>
          </div>
        ))}
      </section>
    </>
  );
}
