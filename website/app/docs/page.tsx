import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Documentation: install and set up Iris",
  description: "Step-by-step guides to install Iris on Windows, Ubuntu Linux and Android, pair your phone with your PC, and choose a local AI model.",
};

const DOCS = [
  { href: "/docs/windows/", title: "Install on Windows", text: "Download the beta installer and set it up, step by step." },
  { href: "/docs/linux/", title: "Install on Linux (beta)", text: "Ubuntu 22.04+: install from the release tarball or from source." },
  { href: "/docs/android/", title: "Install on Android and pair", text: "Get the app, pair it with your PC, and choose what it may do." },
  { href: "/docs/ai-hub/", title: "AI Hub", text: "Choose, install and test local models; community models and the AI Security Lab." },
  { href: "/docs/privacy-mode/", title: "Privacy Mode", text: "Hide your PC's screens while you work on it from your phone." },
  { href: "/docs/upgrade/", title: "Upgrade", text: "From an older version or name: what changes and what stays." },
  { href: "/docs/building/", title: "Build from source and contribute", text: "Tests, checks and how to send a change." },
];

export default function Docs() {
  return (
    <>
      <h1 className="text-3xl font-bold">Documentation</h1>
      <div className="mt-8 grid gap-4 sm:grid-cols-2">
        {DOCS.map((doc) => (
          <Link key={doc.href} href={doc.href} className="rounded-xl border border-line bg-panel p-5 no-underline hover:border-accent">
            <h2 className="text-lg font-semibold text-text">{doc.title}</h2>
            <p className="mt-1 text-muted">{doc.text}</p>
          </Link>
        ))}
      </div>
    </>
  );
}
