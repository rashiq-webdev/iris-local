import type { Metadata } from "next";
import Link from "next/link";
import NavLinks from "./components/NavLinks";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL("https://jarvis-local-ai.duckdns.org"),
  title: { default: "Jarvis — your devices, your intelligence, your control", template: "%s · Jarvis" },
  description: "An open-source, local-first AI assistant that connects your Windows PC and Android devices.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-bg text-text antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 bg-panel px-3 py-2 rounded">
          Skip to content
        </a>
        <header className="border-b border-line bg-bg">
          <nav className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-8 gap-y-2 px-4 py-4" aria-label="Main">
            <Link href="/" className="flex items-center gap-2.5 text-lg font-semibold tracking-wide text-text no-underline">
              <span aria-hidden="true" className="inline-block h-4 w-4 rounded-full border-2 border-accent shadow-[0_0_10px_rgb(79_216_255/0.6)]" />
              Jarvis
            </Link>
            <NavLinks />
          </nav>
        </header>
        <main id="main" className="mx-auto max-w-6xl px-4 py-10 sm:py-14">{children}</main>
        <footer className="border-t border-line">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-6 text-sm text-muted">
            <span>Free and open source (Apache-2.0). Working name.</span>
            <span className="flex gap-x-6">
              <Link href="/privacy/" className="text-muted hover:text-text">Privacy</Link>
              <Link href="/security/" className="text-muted hover:text-text">Security</Link>
              <Link href="/changelog/" className="text-muted hover:text-text">Changelog</Link>
            </span>
          </div>
        </footer>
      </body>
    </html>
  );
}
