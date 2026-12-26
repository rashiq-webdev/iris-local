import IrisMark from "../ui/IrisMark";
import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { UpdateCheck } from "../types";
import { changeSetup, getSetupStatus, requestSetup, STEP_IDS, type SetupStatus } from "../onboardingApi";
import { BRAND } from "../branding";
import { VERSION } from "../version";
import { PartsButtons } from "./SetupPanel";

/** Where every version is published. */
const RELEASES = "https://github.com/rashiq-webdev/iris-local/releases";

export default function About({ client }: { client: JarvisClient }) {
  const [build, setBuild] = useState("unknown");
  const [checking, setChecking] = useState(false);
  const [update, setUpdate] = useState<UpdateCheck | null>(null);
  const [updateError, setUpdateError] = useState("");

  useEffect(() => {
    let current = true;
    void client.health().then(({ version, build }) => version ? `${version} (build ${build ?? "unknown"})` : build ?? "unknown", () => "unknown").then((build) => {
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
        <dd className="mono">{VERSION}</dd>
        <dt>{BRAND.assistant} on this PC</dt>
        <dd className="mono">{build}</dd>
        <dt>Licence</dt>
        <dd className="muted small">Free and open source under the Apache License 2.0. Third-party components and their licences are listed on the <a href="https://github.com/rashiq-webdev/iris-local/blob/main/THIRD_PARTY_NOTICES.md" target="_blank" rel="noreferrer">project's page</a>.</dd>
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
      <PartsButtons />
      <button type="button" onClick={checkUpdates} disabled={checking} aria-describedby="update-privacy">
        Check for updates
      </button>
      <p id="update-privacy" className="muted small">Asks GitHub for the list of {BRAND.product} releases; nothing else is sent.</p>
      <div role="status">
        {checking && <p>Checking for updates…</p>}
        {updateError && <p>{updateError}</p>}
        {update && !update.newer && update.known && <p>{update.latest
          ? `You have the latest version (${update.current}).`
          : `You have ${update.current}. No newer version was found.`}</p>}
        {update && !update.newer && !update.known && <p>This copy of {BRAND.product} can't tell which beta it is, so it can't tell if
          it is up to date. {update.latest
            ? <>The newest version is {update.latest}. If you are not sure you have it, install it: <a href={update.url ?? RELEASES} target="_blank" rel="noreferrer">view release on GitHub</a>.</>
            : <>Every version is on the <a href={RELEASES} target="_blank" rel="noreferrer">release page</a>.</>}</p>}
        {update?.newer && (
          <>
            <p>{BRAND.product} {update.latest} is available</p>
            {update.url && <a href={update.url} target="_blank" rel="noreferrer">View release on GitHub</a>}
            <p className="muted small">Download the installer there and run it over this version. Your chats, settings and AI models stay.</p>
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
