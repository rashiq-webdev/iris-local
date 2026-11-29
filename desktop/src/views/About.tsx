import { getVersion } from "@tauri-apps/api/app";
import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";

export default function About({ client }: { client: JarvisClient }) {
  const [version, setVersion] = useState("unknown");
  const [build, setBuild] = useState("unknown");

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

  return (
    <section className="card">
      <h2>About Jarvis</h2>
      <dl>
        <dt>Jarvis Desktop</dt>
        <dd className="mono">{version}</dd>
        <dt>Jarvis on this PC</dt>
        <dd className="mono">{build}</dd>
        <dt>Licence</dt>
        <dd className="muted small">Free and open source under the Apache License 2.0. Third-party components and their licences are listed in THIRD_PARTY_NOTICES.md and NOTICE in the Jarvis folder.</dd>
        <dt>Your data</dt>
        <dd className="muted small">Stored on this PC in <span className="mono">%LOCALAPPDATA%\OpenJarvisLocal</span>. Nothing is sent to the Jarvis project.</dd>
      </dl>
    </section>
  );
}
