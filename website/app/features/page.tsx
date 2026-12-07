import type { Metadata } from "next";
import { BRAND } from "../brand";
import FeatureGrid from "./FeatureGrid";
import Screenshots from "../Screenshots";

export const metadata: Metadata = { title: "Features" };

export default function Features() {
  return (
    <>
      <p className="eyebrow">Capability matrix</p>
      <h1 className="mt-4 text-4xl font-bold">What {BRAND.assistant} does ({BRAND.product})</h1>
      <p className="mt-3 max-w-2xl text-lg text-muted">
        “Works today” means verified on the hardware the feature uses. Experimental features are still being checked.
        Nothing here needs an account or a subscription.
      </p>
      <p className="mt-3 max-w-2xl text-muted">
        See the <a className="underline" href="/docs/windows/">Windows guide</a> for Quick ask, shared files,
        update checks, and using your own API keys.
      </p>
      <FeatureGrid />
      <Screenshots />
    </>
  );
}
