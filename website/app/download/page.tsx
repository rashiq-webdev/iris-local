import type { Metadata } from "next";
import Link from "next/link";
import data from "../../data/releases.json";

export const metadata: Metadata = { title: "Download" };

interface Asset {
  platform: "windows" | "android";
  kind: string;          // "EXE installer", "MSI", "APK"
  name: string;
  url: string;           // a GitHub Release asset URL
  size_bytes: number;
  sha256: string;
  requires: string;      // "Windows 10 22H2 or 11, x64", "Android 8.0+"
}

interface Release {
  version: string;
  date: string;
  channel: "stable" | "beta" | "nightly";
  notes_url: string;
  assets: Asset[];
}

const releases = (data.releases as Release[]).filter((release) => release.assets?.length);

function size(bytes: number) {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${(bytes / 1e6).toFixed(1)} MB`;
}

const INFO = {
  windows: { role: "PC", requirement: "Windows 11 x64", blurb: "The PC side: Jarvis Desktop, your local AI and the connection to your phone." },
  android: { role: "Phone", requirement: "Android 16 tested", blurb: "The phone companion: pairs with your PC and shows only what you allow." },
};

function Platform({ id, title, release }: { id: "windows" | "android"; title: string; release?: Release }) {
  const assets = release?.assets.filter((asset) => asset.platform === id) ?? [];
  const info = INFO[id];
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="card scroll-mt-6 p-6">
      <div className="flex items-center justify-between border-b border-line pb-4">
        <h2 id={`${id}-title`} className="text-xl font-semibold">{title}</h2>
        <span className="text-xs uppercase tracking-wider text-muted">{info.role}</span>
      </div>
      <p className="mt-4 font-medium">{info.requirement}</p>
      <p className="mt-1 text-muted">{info.blurb}</p>
      {!release || assets.length === 0 ? (
        <>
          <p className="mt-5 rounded-lg border border-line bg-bg px-4 py-3 text-center">No verified build published yet</p>
          <p className="mt-3 text-sm text-muted">
            Jarvis is being prepared for its first public beta; this page will list the real files,
            with their size and SHA-256 checksum, as soon as they are published.
          </p>
          <button type="button" disabled aria-disabled="true" className="btn btn-disabled mt-4 w-full">Download for {title}</button>
        </>
      ) : (
        <>
          <p className="mt-1 text-sm text-muted">Version {release.version} · {release.date} · {release.channel}</p>
          <ul className="mt-4 grid gap-3">
            {assets.map((asset) => (
              <li key={asset.name} className="rounded-lg border border-line p-4">
                <a href={asset.url} className="font-semibold">{asset.kind}: {asset.name}</a>
                <p className="text-sm text-muted">{size(asset.size_bytes)} · {asset.requires}</p>
                <p className="mt-1 break-all font-mono text-xs text-muted">SHA-256 {asset.sha256}</p>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-sm"><a href={release.notes_url}>Release notes</a></p>
        </>
      )}
    </section>
  );
}

export default function Download() {
  const latest = releases[0];
  return (
    <>
      <h1 className="text-4xl font-bold">Download Jarvis</h1>
      <p className="mt-3 max-w-2xl text-lg text-muted">
        There has been no public release yet. This page lists only real, verified builds. Jarvis is free; see{" "}
        <Link href="/hardware/">Hardware</Link> for what your PC needs.
      </p>
      <div className="mt-8 grid gap-6 lg:grid-cols-2">
        <Platform id="windows" title="Windows" release={latest} />
        <Platform id="android" title="Android" release={latest} />
      </div>
      <section aria-labelledby="verify" className="card mt-6 p-6">
        <h2 id="verify" className="border-b border-line pb-4 text-xl font-semibold">How verification works</h2>
        <p className="mt-4 max-w-3xl text-muted">
          Once a release exists, each file will be listed here with its size and a SHA-256 checksum, and builds will carry signatures.
          Check the checksum before installing. In PowerShell:
        </p>
        <pre className="mt-4 overflow-x-auto rounded-lg border border-line bg-bg p-4 font-mono text-sm">
          <code>Get-FileHash .\file.exe -Algorithm SHA256</code>
        </pre>
        <p className="mt-3 text-sm text-muted">Compare the result with the checksum listed for that file.</p>
      </section>
    </>
  );
}
