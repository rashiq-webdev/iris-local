import type { Metadata } from "next";
import Link from "next/link";
import NavLinks, { PhoneMenu } from "./components/NavLinks";
import { NAV } from "./components/nav";
import SkipLink from "./components/SkipLink";
import { BRAND, REPO } from "./brand";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL(BRAND.siteUrl),
  title: { default: `${BRAND.product}: private AI assistant for Windows and Android`, template: `%s · ${BRAND.product}` },
  description:
    "Iris is a free, open-source AI assistant that runs on your own Windows PC and connects to your Android phone. No account; cloud AI is off by default.",
  // Every page names its own address on siteUrl, for search engines and link previews ("./" is the current page).
  alternates: { canonical: "./" },
  openGraph: {
    type: "website",
    siteName: BRAND.product,
    url: "./",
    images: [{ url: "/og.png", width: 1200, height: 630, alt: `${BRAND.product} logo` }],
  },
  twitter: { card: "summary_large_image" },
  // Proves to Google Search Console that the owner runs this site. Public by design; keep it, or the proof lapses.
  verification: { google: "26NoFoHw_wXpdYGf_pwWEoT7aoTJVZ1lH-RdoGYwD4I" },
};

const FOOTER = [
  { title: "Product", links: [{ href: "/download/", label: "Download" }, ...NAV.slice(0, 3)] },
  { title: "Get help", links: [...NAV.slice(3), { href: "/changelog/", label: "Changelog" }] },
  { title: "About", links: [{ href: "/privacy/", label: "Privacy" }, { href: "/security/", label: "Security" }, { href: REPO, label: "Source code on GitHub" }, { href: "/licenses/astryx-LICENSE.txt", label: "Design licences" }] },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-bg text-text antialiased">
        <SkipLink />
        <header className="sticky top-0 z-40 border-b border-line backdrop-blur">
          <nav className="mx-auto flex h-16 max-w-6xl items-center gap-3 px-4 lg:gap-8" aria-label="Main">
            <Link href="/" className="flex shrink-0 items-center gap-2.5 font-display text-lg font-semibold text-text no-underline">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src="/iris-mark.svg" alt="" aria-hidden="true" width={32} height={32} className="h-8 w-8" />
              {BRAND.product}
            </Link>
            <NavLinks />
            {/* On the narrowest phones the button makes room; Download is the first link in the menu there. */}
            <div className="ml-auto flex items-center gap-3">
              <Link href="/download/" className="btn btn-primary btn-small max-[24rem]:hidden">Download</Link>
              <PhoneMenu />
            </div>
          </nav>
        </header>
        <main id="main" tabIndex={-1} className="outline-none mx-auto max-w-6xl px-4 py-10 sm:py-14">{children}</main>
        <footer className="mt-10 border-t border-line bg-panel">
          <div className="mx-auto grid max-w-6xl grid-cols-2 gap-8 px-4 py-10 text-sm sm:grid-cols-[minmax(0,1.6fr)_repeat(3,minmax(0,1fr))]">
            <p className="col-span-2 max-w-xs text-muted sm:col-span-1">{BRAND.product} is free and open source (Apache-2.0). The name is a working name and has not been legally cleared.</p>
            {FOOTER.map(({ title, links }) => (
              <nav key={title} aria-label={title}>
                <p className="mb-1 font-semibold">{title}</p>
                <ul>
                  {links.map(({ href, label }) => {
                    const Tag = href.endsWith("/") ? Link : "a"; // a file or another site is not a page of this app
                    return <li key={href}><Tag href={href} className="inline-block py-1.5 text-muted no-underline hover:text-text">{label}</Tag></li>;
                  })}
                </ul>
              </nav>
            ))}
          </div>
        </footer>
      </body>
    </html>
  );
}
