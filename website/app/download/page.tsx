import type { Metadata } from "next";
import Link from "next/link";
import { Badge } from "@astryxdesign/core/Badge";
import { Card } from "@astryxdesign/core/Card";
import { BRAND } from "../brand";
import Code from "../components/Code";
import CopyButton from "../components/CopyButton";
import Icon from "../components/Icon";
import Notice from "../components/Notice";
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

/** One file: a big button, what it is, and its checksum. */
function File({ asset, release, button, main }: { asset: Asset; release: Release; button: string; main: boolean }) {
  return (
    <>
      <a href={asset.url} className={`btn w-full ${main ? "btn-primary" : "btn-ghost"}`}><Icon name="download" className="mr-2 h-5 w-5" />{button}</a>
      <p className="mt-3 flex items-start gap-2"><Icon name="file" className="mt-0.5 h-5 w-5 text-muted" /><span className="min-w-0 break-words">{asset.platform === "linux" ? "Server tarball" : asset.kind}: <strong>{asset.name}</strong><br />
        <span className="text-sm text-muted">{size(asset.size_bytes)} · {asset.requires}</span></span></p>
      <div className="mt-4 rounded-xl border border-line bg-bg p-3">
        <div className="flex items-center justify-between gap-3">
          <span className="text-sm font-medium">SHA-256 checksum</span>
          <CopyButton text={asset.sha256} label={`Copy the checksum of ${asset.name}`} />
        </div>
        <p className="mt-2 break-all font-mono text-xs text-muted">{asset.sha256}</p>
        <Published asset={asset} release={release} />
      </div>
    </>
  );
}

function Build({ release }: { release: Release }) {
  return <p className="mt-1 text-sm text-muted">Version {release.version} · {release.date} · {release.channel}</p>;
}

const INFO = {
  windows: { role: "PC", requirement: "Windows 11 x64 (Windows 10 22H2 should work but hasn't been tested)", blurb: "The PC side: Iris Desktop, your local AI and the connection to your phone." },
  android: { role: "Phone", requirement: "Android 8 or later (tested on Android 16)", blurb: "The phone companion: pairs with your PC and shows only what you allow." },
};

function Platform({ id, title, release }: { id: "windows" | "android"; title: string; release?: Release }) {
  const assets = release?.assets.filter((asset) => asset.platform === id) ?? [];
  const info = INFO[id];
  const problem = release && KNOWN_PROBLEMS[release.version]?.[id];
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-24">
    <Card padding={6} height="100%" className="overflow-hidden">
      <div className="flex items-center justify-between gap-3">
        <h2 id={`${id}-title`} className="flex items-center gap-3 text-2xl font-semibold"><Icon name={id === "windows" ? "pc" : "phone"} className="h-7 w-7 text-accent" />{title}</h2>
        <Badge label={info.role} className="shrink-0" />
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
          <Build release={release} />
          {problem && <Notice title="Known problem." className="mt-4">{problem}</Notice>}
          <ul className="mt-5 grid gap-6">
            {assets.map((asset) => (
              <li key={asset.name}>
                <File asset={asset} release={release} button={`Download for ${title}`} main />
              </li>
            ))}
          </ul>
          <p className="mt-3 text-sm"><a href={release.notes_url}>Release notes</a> · <Link href={`/docs/${id}/`}>How to install it on {title}</Link></p>
        </>
      )}
    </Card>
    </section>
  );
}

const WINDOWS_FILE = newest("windows")?.assets.find((asset) => asset.platform === "windows")?.name ?? "the-file.exe";

export default function Download() {
  const found = newest("linux");
  const linux = found ? { release: found, asset: found.assets.find((asset) => asset.platform === "linux") as Asset } : null;
  return (
    <>
      <h1 className="text-4xl font-bold sm:text-5xl">Download {BRAND.product}</h1>
      <p className="mt-3 max-w-2xl text-lg text-muted">
        {BUILDS.length ? "Iris is in beta." : "There has been no public release yet."} This page lists only real, published builds. Iris is free; see{" "}
        <Link href="/hardware/">Hardware</Link> for what your PC needs.
      </p>
      {BUILDS.length > 0 && (
        <section aria-labelledby="versions" className="mt-6">
          <h2 id="versions" className="sr-only">Which version is each build?</h2>
          <ul className="grid gap-3 sm:grid-cols-3">
            {BUILDS.map((build) => (
              <li key={build.id}>
                <a href={`#${build.id}`} className="card card-link block py-3 no-underline">
                  <span className="font-semibold">{build.title}</span>
                  <span className="block text-sm text-muted">{build.version} ({build.date})</span>
                </a>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-sm text-muted">Not every beta has a build for every platform, so the newest versions can differ.</p>
        </section>
      )}
      <Notice title="Windows may warn you" className="mt-6">
        The installer is not code-signed yet. <a href="#verify">Check the file</a> first, then see <a href="#smartscreen">what to do about the warning</a>.
      </Notice>
      <div className="mt-8 grid gap-6 lg:grid-cols-2">
        <Platform id="windows" title="Windows" release={newest("windows")} />
        <Platform id="android" title="Android" release={newest("android")} />
      </div>
      <section id="linux" aria-labelledby="linux-title" className="mt-6 scroll-mt-24">
      <Card padding={6}>
        <div className="flex items-center justify-between gap-3">
          <h2 id="linux-title" className="flex items-center gap-3 text-2xl font-semibold"><Icon name="pc" className="h-7 w-7 text-accent" />Linux (Ubuntu) · beta</h2>
          <Badge label="PC" className="shrink-0" />
        </div>
        <p className="mt-4 font-medium">Ubuntu 22.04+, x86_64</p>
        <p className="mt-1 text-muted">The PC side of Iris, tested in WSL Ubuntu only. Some features are off on Linux.</p>
        {linux ? (
          <>
            <Build release={linux.release} />
            <div className="mt-5 grid gap-6 lg:grid-cols-2">
            <div className="min-w-0"><File asset={linux.asset} release={linux.release} button="Download for Linux" main={false} /></div>
            <div className="min-w-0">
            <p className="text-muted">
              In a terminal, in the folder you saved it to, work out the file's checksum. Compare the result with the SHA-256 on this page:
            </p>
            <Code text={`sha256sum ${linux.asset.name}`} label="Copy the checksum command" />
            <p className="text-muted">If it matches:</p>
            <Code label="Copy the install commands" text={[
                `tar xzf ${linux.asset.name}`,
                `cd ${linux.asset.name.replace(/-linux\.tar\.gz$/, "")}`,
                "bash scripts/linux/install.sh --install-ollama",
              ].join("\n")} />
            <p className="mt-3 text-sm text-muted">Then you need an AI model: <Link href="/docs/linux/">Install on Linux</Link> shows the next steps.</p>
            </div>
            </div>
            <p className="mt-3 text-sm"><a href={linux.release.notes_url}>Release notes</a> · <Link href="/docs/linux/">Install on Linux</Link></p>
          </>
        ) : (
          <>
            <p className="mt-5 rounded-lg border border-line bg-bg px-4 py-3 text-center">No download yet. Install from source with scripts/linux/install.sh; a release tarball is coming.</p>
            <p className="mt-3 text-sm"><Link href="/docs/linux/">Install on Linux</Link></p>
          </>
        )}
      </Card>
      </section>
      <section aria-labelledby="verify" className="mt-14 max-w-3xl">
        <h2 id="verify" className="scroll-mt-24 text-2xl font-semibold">How verification works</h2>
        <p className="mt-3 text-muted">
          Each file is listed here with its size and a SHA-256 checksum, so you can check it. The Windows installer is not code-signed, and Windows may warn about an unknown publisher; an APK is signed with the project's own key, not a store key. There is no Microsoft Store or Google Play listing. Check the checksum before installing. Press Start, type PowerShell, press Enter, and paste this line. It expects the installer in your Downloads folder:
        </p>
        <Code text={`Get-FileHash "$HOME\\Downloads\\${WINDOWS_FILE}" -Algorithm SHA256`} label="Copy the command" />
        <p className="mt-3 text-sm text-muted">Compare the result with the checksum listed for that file, here and on GitHub. The link to the GitHub copy is under each checksum.</p>
      </section>
      <section aria-labelledby="smartscreen" className="mt-14 max-w-3xl">
        <h2 id="smartscreen" className="scroll-mt-24 text-2xl font-semibold">If Windows shows "Windows protected your PC"</h2>
        <p className="mt-3 text-muted">
          The beta installer is not code-signed yet, so Windows SmartScreen may warn that the publisher is unknown. That warning is expected for an unsigned app; it does not mean Windows found a problem. Only continue if the SHA-256 above matches the file you downloaded.
        </p>
        <ol className="mt-4 max-w-3xl list-decimal space-y-3 pl-6 text-muted marker:text-accent">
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
