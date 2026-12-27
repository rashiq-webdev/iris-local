import type { Metadata } from "next";
import { KNOWN_PROBLEMS } from "./known-problems";
import Link from "next/link";
import { FEATURES } from "./features";
import { Card } from "@astryxdesign/core/Card";
import HowTo from "./components/HowTo";
import Icon, { type IconName } from "./components/Icon";
import Notice from "./components/Notice";
import Screenshots from "./Screenshots";
import { BRAND, REPO } from "./brand";
import { BUILDS, RELEASES } from "./releases";

export const metadata: Metadata = {
  title: { absolute: `${BRAND.product} (Open Iris): private AI assistant for your PC` },
  description:
    "IRIS Local, also called Open Iris, is a free, open-source AI assistant that runs on your own Windows PC and connects to your Android phone. Cloud AI is off by default.",
};

const POINTS = [
  "Hardware-aware recommendations from your PC's graphics card, memory and disk.",
  "Speed and tool-call tests measured on your own PC.",
  "Optional experimental community models that start chat-only.",
];

const PRINCIPLES = [
  ["Local first", "Your AI runs on your PC. Cloud brains are optional, off by default, and ask for consent."],
  ["Free and open", "Apache-2.0. No account and no subscription."],
  ["You stay in charge", "Every device gets only the permissions you give it, and you can revoke them at once."],
];

const PATH: { icon: IconName; title: string; text: string }[] = [
  { icon: "phone", title: "Your phone", text: "The Android app pairs with your PC and shows only what you allow." },
  { icon: "link", title: "Your own connection", text: "Tailscale, home Wi-Fi or your own WireGuard VPN (experimental). Iris has no relay server of its own." },
  { icon: "pc", title: "Your PC", text: "Iris and your AI model run here." },
];

const START: { title: string; text: React.ReactNode; href: string; link: string }[] = [
  { title: "Install Iris on your PC", text: "Setup shows a percentage and the time left. No administrator rights are needed.", href: "/docs/windows/", link: "Install on Windows" },
  { title: "Pick an AI model", text: "The AI Hub suggests one that fits your PC and downloads it after you confirm. It is several GB.", href: "/docs/ai-hub/", link: "How the AI Hub works" },
  { title: "Pair your phone", text: <>Install the Iris app on your phone. Then, on the PC, open <strong>My devices &gt; Pair</strong>. Choose <strong>Set up phone access</strong>, then <strong>Pair a new device</strong>.</>, href: "/docs/android/", link: "Install on Android and pair" },
];

// A picture for each feature on this page, by its title in features.ts.
const ICONS: Record<string, IconName> = {
  "Local AI on your PC": "chip", "Voice assistant": "mic", "Asks before it acts": "hand", "Your PC on your phone": "phone",
  "AI Hub: models that fit your PC": "gauge", "Privacy Mode": "screenOff",
};

const latest = RELEASES[0];
// What search engines may show about the app. Only facts that are on this page; no ratings.
const APP = {
  "@context": "https://schema.org", "@type": "SoftwareApplication", name: BRAND.product, alternateName: [BRAND.assistant, "Open Iris"],
  description: BRAND.description, url: `${BRAND.siteUrl}/`, applicationCategory: "UtilitiesApplication",
  operatingSystem: "Windows 11, Android 8.0+, Ubuntu 22.04+", softwareVersion: latest.version, isAccessibleForFree: true,
  license: "https://www.apache.org/licenses/LICENSE-2.0", downloadUrl: `${BRAND.siteUrl}/download/`, sameAs: [REPO],
  offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
};

// The name search engines may show for the site itself.
const SITE = { "@context": "https://schema.org", "@type": "WebSite", name: BRAND.product, alternateName: ["Open Iris", "openiris.in"], url: `${BRAND.siteUrl}/` };

export default function Home() {
  const problem = KNOWN_PROBLEMS[latest.version]?.windows;
  const highlights = FEATURES.filter((feature) => feature.state === "verified").slice(0, 6);
  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify([SITE, APP]) }} />
      <section className="grid items-center gap-10 pb-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] lg:gap-14">
        <div>
          <p className="eyebrow">Open Iris · Windows · Linux (beta) · Android · open source</p>
          <h1 className="mt-4 text-[2.5rem] font-bold leading-[1.08] sm:text-5xl">A private AI assistant that runs on your own PC</h1>
          <p className="mt-5 max-w-xl text-lg text-muted">
            {BRAND.description} Meet {BRAND.assistant}, the assistant you talk to. {BRAND.tagline}
          </p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <Link href="/download/#windows" className="btn btn-primary"><Icon name="download" className="mr-2 h-5 w-5" />Download for Windows</Link>
            <Link href="/download/#android" className="btn btn-ghost">Download for Android</Link>
          </div>
          <p className="mt-4 flex flex-wrap gap-x-5 gap-y-1">
            <Link href="/download/#linux" className="py-1">Linux (beta)</Link>
            <a href={REPO} className="py-1">Source code on GitHub</a>
          </p>
          <p className="mt-3 max-w-xl text-sm text-muted">Free beta. Newest builds: {BUILDS.map((build) => `${build.title} ${build.version}`).join(", ")}. The Windows installer is not code-signed yet; the download page explains the warning and lists checksums.</p>
          <p className="mt-2 max-w-xl text-sm text-muted">{BRAND.product} is also called Open Iris, after this site's address. It is not connected with OpenIRIS.io or other projects with a similar name.</p>
          {problem && <Notice title={`Windows, version ${latest.version}`} className="mt-5 max-w-xl">{problem}</Notice>}
        </div>

        <picture className="min-w-0">
          <source srcSet="/media/setup-loop-still.webp" media="(prefers-reduced-motion: reduce)" />
          <img src="/media/setup-loop.webp" width={800} height={431} alt="Iris setting itself up on a PC: a percentage climbs to 100, then the Welcome screen opens."
            className="glow h-auto w-full rounded-2xl" />
        </picture>
      </section>

      <section aria-labelledby="path" className="py-7 sm:py-10">
        <h2 id="path" className="text-2xl font-semibold sm:text-3xl">How your phone and PC connect</h2>
        <p className="mt-2 max-w-2xl text-muted">You choose the connection between them, and your AI stays on your own PC.</p>
        <ol className="mt-6 flex flex-col items-stretch lg:flex-row">
          {PATH.map(({ icon, title, text }, i) => (
            <li key={title} className="flex flex-1 basis-0 flex-col items-stretch lg:flex-row lg:grow-[1.2]">
              {i > 0 && <span aria-hidden="true" className="wire mx-auto w-6 lg:mx-0 lg:w-auto lg:self-stretch" />}
              <Card padding={5} className={`flex-auto lg:w-72 ${i === 2 ? "border-accent" : ""}`}>
                <div className="flex gap-4 lg:block">
                  <Icon name={icon} className="h-7 w-7 text-accent" />
                  <div><h3 className="text-lg font-semibold lg:mt-3">{title}</h3><p className="mt-1 text-muted">{text}</p></div>
                </div>
              </Card>
            </li>
          ))}
        </ol>
        <p className="mt-4 flex items-start gap-2 text-sm text-muted"><Icon name="cloudOff" />Cloud brains: optional, off by default, and they ask for consent.</p>
      </section>

      <section aria-labelledby="start" className="py-7 sm:py-10">
        <h2 id="start" className="text-2xl font-semibold sm:text-3xl">Three steps to start</h2>
        <ol className="mt-6 grid gap-x-8 gap-y-5 sm:grid-cols-3">
          {START.map(({ title, text, href, link }, i) => (
            <li key={title} className="flex gap-4 border-t-2 border-accent pt-4 sm:block">
              <span aria-hidden="true" className="font-display text-3xl font-bold leading-none text-accent">{i + 1}</span>
              <div>
                <h3 className="text-lg font-semibold sm:mt-2">{title}</h3>
                <p className="mt-1 text-muted">{text}</p>
                <p className="mt-2"><Link href={href}>{link}</Link></p>
              </div>
            </li>
          ))}
        </ol>
        <h3 id="howto" className="mt-12 scroll-mt-24 text-xl font-semibold">See how it works</h3>
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          <HowTo video="install-windows" heading="h4" />
          <HowTo video="pair-phone" heading="h4" />
        </div>
      </section>

      <section aria-labelledby="highlights" className="py-7 sm:py-10">
        <h2 id="highlights" className="text-2xl font-semibold sm:text-3xl">What works today</h2>
        <p className="mt-2 text-muted">“Works today” means verified on the hardware the feature uses. Parts marked Experimental or still being tuned are not finished.</p>
        <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {highlights.map((feature) => (
            <Card key={feature.title} padding={5}>
              <div className="flex gap-4 sm:block">
                <Icon name={ICONS[feature.title] ?? "chip"} className="h-6 w-6 text-accent" />
                <div><h3 className="text-lg font-semibold sm:mt-3">{feature.title}</h3><p className="mt-1 text-muted">{feature.text}</p></div>
              </div>
            </Card>
          ))}
        </div>
        <p className="mt-5"><Link href="/features/">All features, including experimental and upcoming ones →</Link></p>
      </section>

      <Card padding={0} className="my-10">
        <section aria-labelledby="aihub" className="grid gap-6 p-6 sm:p-10 lg:grid-cols-2 lg:gap-12">
          <div>
            <h2 id="aihub" className="text-2xl font-semibold sm:text-3xl">AI Hub: your models, your hardware</h2>
            <p className="mt-6"><Link href="/hardware/" className="btn btn-ghost">Check which models fit your PC</Link></p>
            <p className="mt-4"><Link href="/ai-hub/">Explore the AI Hub →</Link></p>
          </div>
          <ul className="grid content-start gap-4">
            {POINTS.map((point) => (
              <li key={point} className="flex gap-3 border-b border-line pb-4 last:border-0 last:pb-0"><Icon name="gauge" className="mt-0.5 h-5 w-5 text-accent" />{point}</li>
            ))}
          </ul>
        </section>
      </Card>

      <Screenshots />

      <section aria-labelledby="principles" className="py-7 sm:py-10">
        <h2 id="principles" className="sr-only">Principles</h2>
        <dl className="grid gap-8 sm:grid-cols-3">
          {PRINCIPLES.map(([title, text]) => (
            <div key={title}>
              <dt className="font-display text-xl font-semibold">{title}</dt>
              <dd className="mt-1 text-muted">{text}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-10"><Link href="/download/" className="btn btn-primary">Download {BRAND.product}</Link></p>
      </section>
    </>
  );
}
