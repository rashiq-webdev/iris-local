import IrisMark from "../ui/IrisMark";
import { getVersion } from "@tauri-apps/api/app";
import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { UpdateCheck } from "../types";
import { changeSetup, getSetupStatus, requestSetup, STEP_IDS, type SetupStatus } from "../onboardingApi";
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

  // Setup status and "Resume setup". Unfinished setup continues where it stopped; finished setup can be run again, which
  // only sets the steps back to "pending": nothing installed or chosen is removed.
  const [setup, setSetup] = useState<SetupStatus | null>(null);
  const [setupNote, setSetupNote] = useState("");
  useEffect(() => {
    let current = true;
    void Promise.resolve().then(() => getSetupStatus(client)).then((found) => { if (current) setSetup(found); }, () => undefined);
    return () => { current = false; };
  }, [client]);

  async function openSetup() {
    setSetupNote("");
    try {
      if (setup && !setup.needs_setup) setSetup(await changeSetup(client, { op: "restart" }));
      requestSetup();
    } catch (error) {
      setSetupNote(error instanceof Error ? error.message : "Couldn't open setup.");
    }
  }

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
      <IrisMark size={72} variant="full" />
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
      {setup && (
        <div className="about-setup">
          <h3>{BRAND.setup}</h3>
          <p className="muted small" role="status">
            {setup.needs_setup
              ? `Setup isn't finished: ${STEP_IDS.filter((id) => setup.steps[id] === "pending").length} of ${STEP_IDS.length} steps left.`
              : "Setup is complete."}{" "}Level: {setup.level}.
          </p>
          <button type="button" onClick={() => void openSetup()}>{setup.needs_setup ? "Resume setup" : "Run setup again"}</button>
          {setup.needs_setup === false && <p className="muted small">Running it again changes nothing you installed or chose.</p>}
          {setupNote && <p className="error" role="alert">{setupNote}</p>}
        </div>
      )}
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
