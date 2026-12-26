import "./Security.css";
import { useEffect, useState } from "react";
import Loading from "../ui/Loading";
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

type AuditEvent = SecurityReport["audit"][number];

const words = (value: unknown) => String(value ?? "").replace(/[._]+/g, " ").trim();

// What the record is about, in everyday words. Anything not listed is shown with its own name, spaces for underscores.
const KIND_WORDS: Record<string, string> = {
  direct_action: "Request from an app", api: "App action", tool: "Tool", voice_call: "Phone link", connect_pairing: "Pairing",
  phone_access: "Phone access", voice_lock: "Voice lock", unlock: "Unlocking the PC", cloud_consent: "Cloud consent",
  skill: "Add-on", input_share: "Keyboard and mouse sharing", act_mode: "Acting mode", untrusted_gate: "Outside text check",
};
const OUTCOME_WORDS: Record<string, string> = { desktop_login: "the app on this PC signed in" };
const GOOD = new Set(["allowed", "ok", "done", "paired", "ready", "unlocked", "resumed"]);
const BAD = /refused|denied|failed|error|blocked|locked/;

/** One audit record as a sentence. Nothing is left out: every field that has a value is still said. */
export function plainAudit(event: AuditEvent): { label: string; text: string; tone: "good" | "bad" | "plain" } {
  const outcome = String(event.outcome ?? "");
  const tone = GOOD.has(outcome) ? "good" : BAD.test(outcome) ? "bad" : "plain";
  const label = KIND_WORDS[event.kind] ?? (words(event.kind).replace(/^./, (letter) => letter.toUpperCase()) || "Record");
  const fields = event.details && typeof event.details === "object" ? { ...(event.details as Record<string, unknown>) } : {};
  const parts: string[] = [];
  if (typeof event.details === "string" && event.details) parts.push(event.details);
  if (fields.action) { parts.push(words(fields.action)); delete fields.action; }
  if (fields.channel) { parts.push(fields.channel === "desktop" ? "from the app on this PC" : `from ${words(fields.channel)}`); delete fields.channel; }
  for (const [key, value] of Object.entries(fields)) {
    if (value === "" || value == null) continue;
    parts.push(`${words(key)}: ${typeof value === "object" ? JSON.stringify(value) : String(value)}`);
  }
  const said = OUTCOME_WORDS[outcome] ?? words(outcome);
  return { label, tone, text: [said, ...parts].filter(Boolean).join(" · ").slice(0, 200) };
}

function when(time: string) {
  const today = new Date();
  const local = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  return time.slice(0, 10) === local ? time.slice(11, 19) : `${time.slice(0, 10)} ${time.slice(11, 19)}`;
}

export default function Security({ client }: { client: JarvisClient }) {
  const [report, setReport] = useState<SecurityReport | null>(null);
  const [error, setError] = useState("");
  const [raw, setRaw] = useState(false);

  useEffect(() => {
    client.security().then(setReport, (failure) => setError(failure instanceof Error ? failure.message : String(failure)));
  }, []);

  if (error) return <p className="error">{error}</p>;
  if (!report) return <Loading />;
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
            <dt>Permission mode</dt><dd>{report.mode}{report.paused && <strong className="warn-text"> · paused</strong>}</dd>
            <dt>Standing approvals</dt><dd>{report.grants.length ? report.grants.map(words).join(", ") : "none"}</dd>
            <dt>Voice lock</dt><dd>{report.voice_lock.lock ? `on (${report.voice_lock.clips} enrolled clips)` : report.voice_lock.enrolled ? "enrolled, off" : "not enrolled"}</dd>
            <dt>Paired phones</dt><dd>{report.devices}</dd>
            <dt>Sign-in at power-on</dt><dd className={report.auto_sign_in ? "warn-text" : ""}>{report.auto_sign_in ? "on (anyone at the PC gets in)" : "off"}</dd>
          </dl>
        </section>
        <section className="card">
          <h2>Cloud brain</h2>
          <dl className="facts">
            <dt>Status</dt><dd>{report.cloud.on ? `${report.cloud.label ?? "on"} (${report.cloud.vendor ?? ""})` : "off: no cloud AI is in use"}</dd>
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
          <p className="muted small">Connected tool servers (MCP)</p>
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
        <div className="sec-audit-head">
          <div>
            <h2>Recent activity (audit log)</h2>
            <p className="muted small">What {BRAND.assistant} was asked to do and what it allowed or refused, newest first. Kept on this PC only.</p>
          </div>
          {report.audit.length > 0 && (
            <button type="button" className="small-button" aria-pressed={raw} onClick={() => setRaw(!raw)}>
              {raw ? "Show plain words" : "Show technical details"}
            </button>
          )}
        </div>
        {report.audit.length === 0 ? <p className="muted">Nothing recorded yet.</p> : (
          <ul className="sec-audit" tabIndex={0} aria-label="Recent activity">
            {report.audit.map((event, index) => {
              const plain = plainAudit(event);
              return (
                <li key={index}>
                  <span className="sec-time">{when(event.time)}</span>
                  {raw ? (
                    <span className="sec-line mono"><strong>{event.kind}</strong> {event.outcome}
                      {details(event.details) && <span className="muted"> — {details(event.details).slice(0, 160)}</span>}</span>
                  ) : (
                    <span className="sec-line"><strong>{plain.label}</strong>{" "}
                      <span className={plain.tone === "bad" ? "sec-bad" : plain.tone === "good" ? "sec-good" : undefined}>{plain.text}</span></span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
