import Link from "next/link";
import { FEATURES, STATE_LABEL } from "./features";
import Screenshots from "./Screenshots";

export default function Home() {
  const highlights = FEATURES.filter((feature) => feature.state === "verified").slice(0, 6);
  return (
    <>
      <section className="py-10 sm:py-16">
        <p className="mb-3 text-sm uppercase tracking-widest text-accent">Windows · Android · open source</p>
        <h1 className="max-w-3xl text-4xl font-bold leading-tight sm:text-5xl">Your devices. Your intelligence. Your control.</h1>
        <p className="mt-5 max-w-2xl text-lg text-muted">
          An open-source, local-first AI assistant that connects your Windows PC and Android devices.
        </p>
        <div className="mt-8 flex flex-wrap gap-3">
          <Link href="/download/#windows" className="rounded-lg bg-accent px-5 py-3 font-semibold text-accent-ink no-underline">
            Download for Windows
          </Link>
          <Link href="/download/#android" className="rounded-lg border border-line bg-panel-2 px-5 py-3 font-semibold text-text no-underline">
            Download for Android
          </Link>
          <span className="rounded-lg border border-line px-5 py-3 text-muted" title="The repository opens with the public beta">
            Source code: with the public beta
          </span>
        </div>
        <p className="mt-3 text-sm text-muted">Jarvis hasn&apos;t had a public release yet. The download page will list real, verified builds only.</p>
      </section>

      <section aria-labelledby="highlights" className="py-6">
        <h2 id="highlights" className="mb-5 text-2xl font-semibold">What works today</h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {highlights.map((feature) => (
            <article key={feature.title} className="rounded-xl border border-line bg-panel p-5">
              <p className="mb-1 text-xs uppercase tracking-wider text-ok">{STATE_LABEL[feature.state]}</p>
              <h3 className="mb-2 text-lg font-semibold">{feature.title}</h3>
              <p className="text-muted">{feature.text}</p>
            </article>
          ))}
        </div>
        <p className="mt-5"><Link href="/features/">All features, including experimental and upcoming ones →</Link></p>
      </section>

      <Screenshots />

      <section aria-labelledby="principles" className="grid gap-4 py-10 sm:grid-cols-3">
        <h2 id="principles" className="sr-only">Principles</h2>
        {[
          ["Local first", "Your AI runs on your PC. Cloud brains are optional, off by default, and ask for consent."],
          ["Free and open", "Apache-2.0. No account, no subscription, no telemetry."],
          ["You stay in charge", "Every device gets only the permissions you give it, and you can revoke them at once."],
        ].map(([title, text]) => (
          <div key={title} className="rounded-xl border border-line p-5">
            <h3 className="mb-1 font-semibold">{title}</h3>
            <p className="text-muted">{text}</p>
          </div>
        ))}
      </section>
    </>
  );
}
