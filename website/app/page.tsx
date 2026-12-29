import type { Metadata } from "next";
import { KNOWN_PROBLEMS } from "./known-problems";
import Link from "next/link";
import { FEATURES } from "./features";
import AskFirst from "./components/AskFirst";
import HowTo, { VIDEOS } from "./components/HowTo";
import Icon from "./components/Icon";
import Notice from "./components/Notice";
import Screenshots from "./Screenshots";
import { BRAND, REPO } from "./brand";
import { BUILDS, RELEASES } from "./releases";

export const metadata: Metadata = {
  title: { absolute: `${BRAND.product} (Open Iris): private AI assistant for your PC` },
  description:
    "IRIS Local, also called Open Iris, is a free, open-source AI assistant that runs on your own Windows PC and connects to your Android phone. Cloud AI is off by default.",
};

// Three steps, in the order people do them. The two that are easier to see than to read have a video.
const START: { title: string; text: React.ReactNode; href: string; link: string; video?: keyof typeof VIDEOS }[] = [
  { title: "Install Iris on your PC", text: "Setup shows a percentage and the time left. No administrator rights are needed.", href: "/docs/windows/", link: "Install on Windows", video: "install-windows" },
  { title: "Pick an AI model", text: "The AI Hub reads your graphics card, memory and disk, and suggests a model that fits. It downloads after you confirm (several GB), then measures its real speed on your PC.", href: "/hardware/", link: "Check which models fit your PC" },
  { title: "Pair your phone", text: <>Install the Iris app on your phone. Then, on the PC, open <strong>My devices &gt; Pair</strong>. Choose <strong>Set up phone access</strong>, then <strong>Pair a new device</strong>.</>, href: "/docs/android/", link: "Install on Android and pair", video: "pair-phone" },
];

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
      <section className="grid items-center gap-12 pb-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] lg:gap-16">
        <div>
          <h1 className="text-[2.6rem] font-bold leading-[1.05] sm:text-6xl">The AI on your PC that asks first</h1>
          <p className="mt-6 max-w-xl text-lg text-muted">
            {BRAND.product}, also called Open Iris, is a private assistant that runs on your own computer. Ask from your phone or at your desk.
            Before {BRAND.assistant} changes anything that matters, you say yes or no.
          </p>
          <div className="mt-8 flex flex-col gap-3 sm:flex-row">
            <Link href="/download/#windows" className="btn btn-primary"><Icon name="download" className="mr-2 h-5 w-5" />Download for Windows</Link>
            <Link href="/download/#android" className="btn btn-ghost">Download for Android</Link>
          </div>
          <p className="mt-4 max-w-xl text-sm text-muted">
            Free beta, also for <Link href="/download/#linux">Linux</Link>. Windows shows a warning, because the installer is not code-signed yet.{" "}
            <Link href="/download/#windows">What to expect</Link>
          </p>
          {problem && <Notice title={`Windows, version ${latest.version}`} className="mt-5 max-w-xl">{problem}</Notice>}
        </div>
        <AskFirst />
      </section>

      <section aria-labelledby="path" className="py-10 sm:py-16">
        <h2 id="path" className="text-3xl font-semibold sm:text-4xl">Your AI stays inside your PC</h2>
        <div className="mt-8 flex flex-col items-stretch lg:flex-row lg:items-center">
          <div className="lg:w-56">
            <h3 className="text-lg font-semibold">Your phone</h3>
            <p className="mt-1 text-muted">Shows only what you allow. You can remove it at any time.</p>
          </div>
          <span aria-hidden="true" className="wire" />
          <div className="lg:w-64">
            <h3 className="text-lg font-semibold">Your own connection</h3>
            <p className="mt-1 text-muted">Tailscale, home Wi-Fi or your own WireGuard VPN (experimental). Iris has no relay server of its own.</p>
          </div>
          <span aria-hidden="true" className="wire" />
          <div className="inside lg:w-96">
            <h3 className="text-lg font-semibold">Your PC</h3>
            <p className="mt-1 text-muted">Iris, the AI model and your chats are in here.</p>
            <p className="mt-4 text-sm text-muted">Cloud AI is optional. It is off until you turn it on, and it asks for consent.</p>
          </div>
        </div>
      </section>

      <section aria-labelledby="start" className="py-10 sm:py-16">
        <h2 id="start" className="text-3xl font-semibold sm:text-4xl">Three steps to start</h2>
        <ol id="howto" className="mt-4 scroll-mt-24">
          {START.map(({ title, text, href, link, video }, i) => (
            <li key={title} className="grid gap-6 border-b border-line py-8 last:border-0 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)] lg:gap-16">
              <div className="flex gap-5">
                <span aria-hidden="true" className="w-7 shrink-0 font-display text-4xl font-bold leading-none text-accent">{i + 1}</span>
                <div>
                  <h3 className="text-xl font-semibold">{title}</h3>
                  <p className="mt-2 max-w-md text-muted">{text}</p>
                  <p className="mt-3"><Link href={href}>{link}</Link></p>
                </div>
              </div>
              {video && <HowTo video={video} heading="h4" />}
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby="highlights" className="py-10 sm:py-16">
        <h2 id="highlights" className="text-3xl font-semibold sm:text-4xl">What works today</h2>
        <p className="mt-3 max-w-2xl text-muted">Each of these was checked on the hardware it uses. Parts marked Experimental or still being tuned are not finished.</p>
        <dl className="mt-8 grid gap-x-16 lg:grid-cols-2">
          {highlights.map((feature) => (
            <div key={feature.title} className="border-t border-line py-5">
              <dt className="font-display text-lg font-semibold">{feature.title}</dt>
              <dd className="mt-1 text-muted">{feature.text}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-4"><Link href="/features/">See all features, including experimental and upcoming ones</Link></p>
      </section>

      <Screenshots />

      <section aria-labelledby="get" className="py-10 sm:py-16">
        <h2 id="get" className="text-3xl font-semibold sm:text-4xl">Free, with no account</h2>
        <p className="mt-3 max-w-2xl text-lg text-muted">No subscription either. The code is open under Apache-2.0, so you can <a href={REPO}>read it on GitHub</a>.</p>
        <p className="mt-6"><Link href="/download/" className="btn btn-primary">Download {BRAND.product}</Link></p>
        <p className="mt-8 max-w-2xl text-sm text-muted">Newest builds: {BUILDS.map((build) => `${build.title} ${build.version}`).join(", ")}. {BRAND.product} is not connected with OpenIRIS.io or other projects with a similar name.</p>
      </section>
    </>
  );
}
