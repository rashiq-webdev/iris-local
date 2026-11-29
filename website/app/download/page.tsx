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

function Platform({ id, title, release }: { id: "windows" | "android"; title: string; release?: Release }) {
  const assets = release?.assets.filter((asset) => asset.platform === id) ?? [];
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="rounded-xl border border-line bg-panel p-6">
      <h2 id={`${id}-title`} className="text-xl font-semibold">{title}</h2>
      {!release || assets.length === 0 ? (
        <p className="mt-3 text-muted">
          No public build yet. Jarvis is being prepared for its first public beta; this page will list the real files,
          with their size and SHA-256 checksum, as soon as they are published.
        </p>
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
      <h1 className="text-3xl font-bold">Download</h1>
      <p className="mt-3 max-w-2xl text-muted">
        Jarvis is free. Builds come only from the project&apos;s GitHub Releases; check the SHA-256 checksum before
        installing. See <Link href="/hardware/">Hardware</Link> for what your PC needs.
      </p>
      <div className="mt-8 grid gap-6 lg:grid-cols-2">
        <Platform id="windows" title="Windows" release={latest} />
        <Platform id="android" title="Android" release={latest} />
      </div>
      <section className="mt-10 max-w-3xl text-muted">
        <h2 className="mb-2 text-xl font-semibold text-text">Verify a download</h2>
        <p>In PowerShell: <code className="rounded border border-line bg-panel-2 px-1">Get-FileHash .\file.exe -Algorithm SHA256</code>, then compare with the checksum above.</p>
      </section>
    </>
  );
}
