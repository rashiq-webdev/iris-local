import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Jarvis — your devices, your intelligence, your control", template: "%s · Jarvis" },
  description: "An open-source, local-first AI assistant that connects your Windows PC and Android devices.",
};

const NAV = [
  { href: "/features/", label: "Features" },
  { href: "/download/", label: "Download" },
  { href: "/hardware/", label: "Hardware" },
  { href: "/docs/", label: "Docs" },
  { href: "/faq/", label: "FAQ" },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-bg text-text antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 bg-panel px-3 py-2 rounded">
          Skip to content
        </a>
        <header className="border-b border-line">
          <nav className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-4" aria-label="Main">
            <Link href="/" className="flex items-center gap-2 font-bold tracking-wide text-text no-underline">
              <span aria-hidden="true" className="inline-block h-4 w-4 rounded-full border-2 border-accent shadow-[0_0_10px_rgb(79_216_255/0.6)]" />
              Jarvis
            </Link>
            <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
              {NAV.map((item) => (
                <Link key={item.href} href={item.href} className="text-muted no-underline hover:text-text">
                  {item.label}
                </Link>
              ))}
            </div>
          </nav>
        </header>
        <main id="main" className="mx-auto max-w-6xl px-4 py-10">{children}</main>
        <footer className="border-t border-line">
          <div className="mx-auto flex max-w-6xl flex-wrap gap-x-6 gap-y-2 px-4 py-6 text-sm text-muted">
            <span>Jarvis is free and open source (Apache-2.0). Working name.</span>
            <Link href="/privacy/" className="text-muted">Privacy</Link>
            <Link href="/security/" className="text-muted">Security</Link>
            <Link href="/changelog/" className="text-muted">Changelog</Link>
          </div>
        </footer>
      </body>
    </html>
  );
}
