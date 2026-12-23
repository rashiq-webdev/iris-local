import type { Metadata } from "next";
import Link from "next/link";
import NavLinks from "./components/NavLinks";
import { BRAND } from "./brand";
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

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-bg text-text antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 bg-panel px-3 py-2 rounded">
          Skip to content
        </a>
        <header className="sticky top-0 z-40 border-b border-line backdrop-blur">
          <nav className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-4" aria-label="Main">
            <Link href="/" className="flex items-center gap-2.5 font-display text-lg font-semibold text-text no-underline">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src="/iris-mark.svg" alt="" aria-hidden="true" width={32} height={32} className="h-8 w-8" />
              {BRAND.product}
            </Link>
            <NavLinks />
          </nav>
        </header>
        <main id="main" className="mx-auto max-w-6xl px-4 py-10 sm:py-14">{children}</main>
        <footer className="border-t border-line bg-panel">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-6 text-sm text-muted">
            <span>{BRAND.product} · free and open source (Apache-2.0). The name is a working name and has not been legally cleared.</span>
            <span className="flex gap-x-6">
              <Link href="/privacy/" className="text-muted hover:text-text">Privacy</Link>
              <Link href="/security/" className="text-muted hover:text-text">Security</Link>
              <Link href="/help/" className="text-muted hover:text-text">Help</Link>
              <Link href="/changelog/" className="text-muted hover:text-text">Changelog</Link>
            </span>
          </div>
        </footer>
      </body>
    </html>
  );
}
