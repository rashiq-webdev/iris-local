import type { Metadata } from "next";
import { FEATURES, STATE_LABEL, type State } from "../features";
import Screenshots from "../Screenshots";

export const metadata: Metadata = { title: "Features" };

const STYLE: Record<State, string> = {
  verified: "text-ok border-ok/40",
  experimental: "text-warn border-warn/40",
  coming: "text-muted border-line",
};

export default function Features() {
  const areas = [...new Set(FEATURES.map((feature) => feature.area))];
  return (
    <>
      <h1 className="text-3xl font-bold">Features</h1>
      <p className="mt-3 max-w-2xl text-muted">
        “Works today” means verified on the hardware the feature uses. Experimental features are still being checked.
        Nothing here needs an account or a subscription.
      </p>
      <p className="mt-3 max-w-2xl text-muted">
        See the <a className="underline" href="/docs/windows/">Windows guide</a> for Quick ask, shared files,
        update checks, and using your own API keys.
      </p>
      {areas.map((area) => (
        <section key={area} aria-labelledby={`area-${area}`} className="mt-10">
          <h2 id={`area-${area}`} className="mb-4 text-xl font-semibold">{area}</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            {FEATURES.filter((feature) => feature.area === area).map((feature) => (
              <article key={feature.title} className="rounded-xl border border-line bg-panel p-5">
                <span className={`mb-2 inline-block rounded-full border px-2 py-0.5 text-xs ${STYLE[feature.state]}`}>
                  {STATE_LABEL[feature.state]}
                </span>
                <h3 className="mb-1 text-lg font-semibold">{feature.title}</h3>
                <p className="text-muted">{feature.text}</p>
              </article>
            ))}
          </div>
        </section>
      ))}

      <Screenshots />
    </>
  );
}
