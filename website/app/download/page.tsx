import type { Metadata } from "next";
import Link from "next/link";
import { BRAND } from "../brand";
import { KNOWN_PROBLEMS } from "../known-problems";
import { BUILDS, newest, type Asset, type Release } from "../releases";

export const metadata: Metadata = {
  title: "Download for Windows, Android and Linux",
  description: "Download the free IRIS Local beta for Windows 11, Android and Ubuntu. Every file is listed with its size and SHA-256 checksum. No account needed.",
};

function size(bytes: number) {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${(bytes / 1e6).toFixed(1)} MB`;
}

/** Where the same checksum is published on GitHub. Not every release's SHA256SUMS.txt lists every file. */
function Published({ asset, release }: { asset: Asset; release: Release }) {
  return (
    <p className="mt-1 text-xs text-muted">
      {release.checksums_url && asset.in_checksums_file ? (
        <>Also published on GitHub: <a href={release.checksums_url}>SHA256SUMS.txt for {release.version}</a></>
      ) : (
        <>Also shown next to the file on the <a href={release.notes_url}>GitHub release page for {release.version}</a> (this file is not in a SHA256SUMS.txt).</>
      )}
    </p>
  );
}

const INFO = {
  windows: { role: "PC", requirement: "Windows 11 x64", blurb: "The PC side: Iris Desktop, your local AI and the connection to your phone." },
  android: { role: "Phone", requirement: "Android 8 or later (tested on Android 16)", blurb: "The phone companion: pairs with your PC and shows only what you allow." },
};

function Platform({ id, title, release }: { id: "windows" | "android"; title: string; release?: Release }) {
  const assets = release?.assets.filter((asset) => asset.platform === id) ?? [];
  const info = INFO[id];
  const problem = release && KNOWN_PROBLEMS[release.version]?.[id];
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
            Iris is being prepared for its first public beta; this page will list the real files,
            with their size and SHA-256 checksum, as soon as they are published.
          </p>
          <button type="button" disabled aria-disabled="true" className="btn btn-disabled mt-4 w-full">Download for {title}</button>
        </>
      ) : (
        <>
          <p className="mt-1 text-sm text-muted">Version {release.version} · {release.date} · {release.channel}</p>
          {problem && (
            <p role="note" className="mt-4 rounded-lg border border-accent bg-bg px-4 py-3"><strong>Known problem.</strong> {problem}</p>
          )}
          <ul className="mt-4 grid gap-3">
            {assets.map((asset) => (
              <li key={asset.name} className="rounded-lg border border-line p-4">
                <a href={asset.url} className="font-semibold">{asset.kind}: {asset.name}</a>
                <p className="text-sm text-muted">{size(asset.size_bytes)} · {asset.requires}</p>
                <p className="mt-1 break-all font-mono text-xs text-muted">SHA-256 {asset.sha256}</p>
                <Published asset={asset} release={release} />
              </li>
            ))}
          </ul>
          <p className="mt-3 text-sm"><a href={release.notes_url}>Release notes</a> · <Link href={`/docs/${id}/`}>How to install it on {title}</Link></p>
        </>
      )}
    </section>
  );
}

const WINDOWS_FILE = newest("windows")?.assets.find((asset) => asset.platform === "windows")?.name ?? "the-file.exe";

export default function Download() {
  const found = newest("linux");
  const linux = found ? { release: found, asset: found.assets.find((asset) => asset.platform === "linux") as Asset } : null;
  return (
    <>
      <h1 className="text-4xl font-bold">Download {BRAND.product}</h1>
      <p className="mt-3 max-w-2xl text-lg text-muted">
        {BUILDS.length ? "Iris is in beta." : "There has been no public release yet."} This page lists only real, published builds. Iris is free; see{" "}
        <Link href="/hardware/">Hardware</Link> for what your PC needs.
      </p>
      {BUILDS.length > 0 && (
        <section aria-labelledby="versions" className="card mt-6 p-6">
          <h2 id="versions" className="text-xl font-semibold">Which version is each build?</h2>
          <p className="mt-2 text-muted">Not every beta has a build for every platform, so the newest versions can differ.</p>
          <ul className="mt-3 grid gap-2 sm:grid-cols-3">
            {BUILDS.map((build) => (
              <li key={build.id}><a href={`#${build.id}`} className="font-semibold">{build.title}</a>: {build.version} ({build.date})</li>
            ))}
          </ul>
        </section>
      )}
      <div className="mt-8 grid gap-6 lg:grid-cols-2">
        <Platform id="windows" title="Windows" release={newest("windows")} />
        <Platform id="android" title="Android" release={newest("android")} />
      </div>
      <section id="linux" aria-labelledby="linux-title" className="card mt-6 scroll-mt-6 p-6">
        <div className="flex items-center justify-between border-b border-line pb-4">
          <h2 id="linux-title" className="text-xl font-semibold">Linux (Ubuntu) · beta</h2>
          <span className="text-xs uppercase tracking-wider text-muted">PC</span>
        </div>
        <p className="mt-4 font-medium">Ubuntu 22.04+, x86_64</p>
        <p className="mt-1 text-muted">The PC side of Iris, tested in WSL Ubuntu only. Some features are off on Linux.</p>
        {linux ? (
          <>
            <p className="mt-1 text-sm text-muted">Version {linux.release.version} · {linux.release.date} · {linux.release.channel}</p>
            <div className="mt-4 rounded-lg border border-line p-4">
              <a href={linux.asset.url} className="font-semibold">Server tarball: {linux.asset.name}</a>
              <p className="text-sm text-muted">{size(linux.asset.size_bytes)} · {linux.asset.requires}</p>
              <p className="mt-1 break-all font-mono text-xs text-muted">SHA-256 {linux.asset.sha256}</p>
              <Published asset={linux.asset} release={linux.release} />
            </div>
            <p className="mt-3 text-sm text-muted">
              In a terminal, in the folder you saved it to. Compare the first line's result with the SHA-256 above before you go on:
            </p>
            <pre className="mt-3 overflow-x-auto rounded-lg border border-line bg-bg p-4 font-mono text-sm">
              <code>{[
                `sha256sum ${linux.asset.name}`,
                `tar xzf ${linux.asset.name}`,
                `cd ${linux.asset.name.replace(/-linux\.tar\.gz$/, "")}`,
                "bash scripts/linux/install.sh --install-ollama",
              ].join("\n")}</code>
            </pre>
            <p className="mt-3 text-sm text-muted">Then you need an AI model: <Link href="/docs/linux/">Install on Linux</Link> shows the next steps.</p>
            <p className="mt-3 text-sm"><a href={linux.release.notes_url}>Release notes</a> · <Link href="/docs/linux/">Install on Linux</Link></p>
          </>
        ) : (
          <>
            <p className="mt-5 rounded-lg border border-line bg-bg px-4 py-3 text-center">No download yet. Install from source with scripts/linux/install.sh; a release tarball is coming.</p>
            <p className="mt-3 text-sm"><Link href="/docs/linux/">Install on Linux</Link></p>
          </>
        )}
      </section>
      <section aria-labelledby="verify" className="card mt-6 p-6">
        <h2 id="verify" className="border-b border-line pb-4 text-xl font-semibold">How verification works</h2>
        <p className="mt-4 max-w-3xl text-muted">
          Each file is listed here with its size and a SHA-256 checksum, so you can check it. The Windows installer is not code-signed, and Windows may warn about an unknown publisher; an APK is signed with the project's own key, not a store key. There is no Microsoft Store or Google Play listing. Check the checksum before installing. Press Start, type PowerShell, press Enter, and paste this line. It expects the installer in your Downloads folder:
        </p>
        <pre className="mt-4 overflow-x-auto rounded-lg border border-line bg-bg p-4 font-mono text-sm">
          <code>{`Get-FileHash "$HOME\\Downloads\\${WINDOWS_FILE}" -Algorithm SHA256`}</code>
        </pre>
        <p className="mt-3 text-sm text-muted">Compare the result with the checksum listed for that file, here and on GitHub. The link to the GitHub copy is under each checksum.</p>
      </section>
      <section aria-labelledby="smartscreen" className="card mt-6 p-6">
        <h2 id="smartscreen" className="border-b border-line pb-4 text-xl font-semibold">If Windows shows "Windows protected your PC"</h2>
        <p className="mt-4 max-w-3xl text-muted">
          The beta installer is not code-signed yet, so Windows SmartScreen may warn that the publisher is unknown. That warning is expected for an unsigned app; it does not mean Windows found a problem. Only continue if the SHA-256 above matches the file you downloaded.
        </p>
        <ol className="mt-4 max-w-3xl list-decimal space-y-2 pl-6 text-muted">
          <li>Check the file's SHA-256 with the command above.</li>
          <li>Open the installer. When the blue "Windows protected your PC" window appears, click <strong>More info</strong>.</li>
          <li>Click <strong>Run anyway</strong>.</li>
          <li>If there is no "Run anyway" button, close the window, right-click the installer, choose <strong>Properties</strong>, tick <strong>Unblock</strong> at the bottom of the General tab, click <strong>OK</strong>, and open it again.</li>
        </ol>
        <p className="mt-3 text-sm text-muted">If you are unsure, do not run it. Signing is planned once the project qualifies for a signing certificate.</p>
      </section>
    </>
  );
}
