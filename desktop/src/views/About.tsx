import { getVersion } from "@tauri-apps/api/app";
import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { UpdateCheck } from "../types";
import { BRAND } from "../branding";

export default function About({ client }: { client: JarvisClient }) {
  const [version, setVersion] = useState("unknown");
  const [build, setBuild] = useState("unknown");
  const [checking, setChecking] = useState(false);
  const [update, setUpdate] = useState<UpdateCheck | null>(null);
  const [updateError, setUpdateError] = useState("");

  useEffect(() => {
    let current = true;
    void getVersion().catch(() => "unknown").then((version) => {
      if (current) setVersion(version);
    });
    return () => { current = false; };
  }, []);

  useEffect(() => {
    let current = true;
    void client.health().then(({ build }) => build ?? "unknown", () => "unknown").then((build) => {
      if (current) setBuild(build);
    });
    return () => { current = false; };
  }, [client]);

  async function checkUpdates() {
    setChecking(true);
    setUpdate(null);
    setUpdateError("");
    try {
      setUpdate(await client.checkUpdates());
    } catch (error) {
      setUpdateError(error instanceof Error ? error.message : "Couldn't check for updates.");
    } finally {
      setChecking(false);
    }
  }

  return (
    <section className="card">
      <h2>About {BRAND.product}</h2>
      <dl>
        <dt>{BRAND.desktopApp}</dt>
        <dd className="mono">{version}</dd>
        <dt>{BRAND.assistant} on this PC</dt>
        <dd className="mono">{build}</dd>
        <dt>Licence</dt>
        <dd className="muted small">Free and open source under the Apache License 2.0. Third-party components and their licences are listed in THIRD_PARTY_NOTICES.md and NOTICE in the installation folder.</dd>
        <dt>Your data</dt>
        <dd className="muted small">Stored on this PC in <span className="mono">%LOCALAPPDATA%\OpenJarvisLocal</span>. Nothing is sent to the {BRAND.product} project.</dd>
      </dl>
      <button type="button" onClick={checkUpdates} disabled={checking} aria-describedby="update-privacy">
        Check for updates
      </button>
      <p id="update-privacy" className="muted small">Asks GitHub for the latest {BRAND.product} release; nothing else is sent.</p>
      <div role="status">
        {checking && <p>Checking for updates…</p>}
        {updateError && <p>{updateError}</p>}
        {update && !update.newer && <p>You have the latest version ({update.current}).</p>}
        {update?.newer && (
          <>
            <p>{BRAND.product} {update.latest} is available</p>
            {update.url && <a href={update.url} target="_blank" rel="noreferrer">View release on GitHub</a>}
            {update.assets.length > 0 && (
              <ul>
                {update.assets.map((asset) => (
                  <li key={asset.url}>
                    {asset.name} ({asset.size.toLocaleString()} bytes)<br />
                    SHA-256 <code style={{ overflowWrap: "anywhere" }}>{asset.sha256}</code>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </section>
  );
}
