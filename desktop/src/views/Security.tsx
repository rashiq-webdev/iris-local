import { useEffect, useState } from "react";
import type { JarvisClient } from "../api";
import type { SecurityReport } from "../types";
import { BRAND } from "../branding";

function details(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value;
  return Object.entries(value as Record<string, unknown>)
    .map(([key, item]) => `${key}: ${typeof item === "object" ? JSON.stringify(item) : String(item)}`)
    .join(", ");
}

export default function Security({ client }: { client: JarvisClient }) {
  const [report, setReport] = useState<SecurityReport | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    client.security().then(setReport, (failure) => setError(failure instanceof Error ? failure.message : String(failure)));
  }, []);

  if (error) return <p className="error">{error}</p>;
  if (!report) return <p className="muted">Loading…</p>;
  const servers = Object.entries(report.mcp_servers);
  const skills = Object.entries(report.skills);

  return (
    <div className="page">
      <header className="topbar">
        <div>
          <h1>Security</h1>
          <p className="muted">What {BRAND.assistant} may do, what it can reach, and what it did lately.</p>
        </div>
      </header>
      <div className="grid">
        <section className="card">
          <h2>Permissions</h2>
          <dl className="facts">
            <dt>Mode</dt><dd>{report.mode}{report.paused && <strong className="warn-text"> · paused</strong>}</dd>
            <dt>Standing grants</dt><dd>{report.grants.length ? report.grants.join(", ") : "none"}</dd>
            <dt>Voice lock</dt><dd>{report.voice_lock.lock ? `on (${report.voice_lock.clips} enrolled clips)` : report.voice_lock.enrolled ? "enrolled, off" : "not enrolled"}</dd>
            <dt>Paired phones</dt><dd>{report.devices}</dd>
            <dt>Sign-in at power-on</dt><dd className={report.auto_sign_in ? "warn-text" : ""}>{report.auto_sign_in ? "on (anyone at the PC gets in)" : "off"}</dd>
          </dl>
        </section>
        <section className="card">
          <h2>Cloud brain</h2>
          <dl className="facts">
            <dt>Status</dt><dd>{report.cloud.on ? `${report.cloud.label ?? "on"} (${report.cloud.vendor ?? ""})` : "off: everything stays on this PC"}</dd>
            <dt>Sees</dt><dd className={report.cloud.scope === "all" ? "warn-text" : ""}>{report.cloud.scope === "all" ? "every request, personal ones included" : "only non-personal requests (privacy guard)"}</dd>
            {report.cloud.consent_since && (<><dt>Your consent</dt><dd>since {report.cloud.consent_since.replace("T", " ").slice(0, 16)}</dd></>)}
          </dl>
        </section>
        <section className="card">
          <h2>Add-ons</h2>
          <p className="muted small">Installed skills</p>
          {skills.length === 0 ? <p className="muted">Built-in skills only.</p> : (
            <ul className="plain-list">{skills.map(([name, skill]) => <li key={name}><span className="mono">{name}</span> <span className="muted small">v{skill.version} · up to {skill.highest_risk}</span></li>)}</ul>
          )}
          <p className="muted small">MCP servers</p>
          {servers.length === 0 ? <p className="muted">None added.</p> : (
            <ul className="plain-list">
              {servers.map(([name, server]) => (
                <li key={name}><span className="mono">{name}</span> <span className="muted small">{Object.entries(server.tools).map(([tool, risk]) => `${tool} (${risk})`).join(", ")}</span></li>
              ))}
            </ul>
          )}
        </section>
      </div>
      <section className="card">
        <h2>Recent activity (audit log)</h2>
        <ol className="timeline audit">
          {report.audit.map((event, index) => (
            <li key={index}>
              <span className="muted small">{event.time.slice(11, 19)}</span> <strong>{event.kind}</strong> {event.outcome}
              {details(event.details) && <span className="muted small"> — {details(event.details).slice(0, 160)}</span>}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
