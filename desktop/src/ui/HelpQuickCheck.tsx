import { useState } from "react";
import { previewDiagnostics, quickCheck, type FlowAction, type HelpClient, type Preview, type QuickResult } from "../helpApi";
import { fill, type Words } from "../help";
import type { Section } from "../nav";
import { ActionButtons } from "./HelpActions";

const message = (error: unknown) => (error instanceof Error ? error.message : "Help could not be read.");
const toTarget = (action: FlowAction): { screen?: string; tab?: string } => {
  const p = action.params ?? {};
  if (action.action === "desktop.open_section") return { screen: p.section === "models" ? "ai-hub" : p.section };
  if (action.action === "desktop.open_ai_hub") return { screen: "ai-hub", tab: p.tab };
  if (action.action === "desktop.open_settings") return { screen: "settings", tab: p.tab };
  if (action.action === "desktop.open_devices") return { screen: "devices", tab: p.tab };
  return {};
};

/** "Run quick check": an explicit click reads the allow-listed PC status (read-only), shows it, and only after a second
 * click are the checks run on exactly those values. Nothing is stored or sent. */
export default function QuickCheck({ client, words, onNavigate, onOpenArticle }: {
  client: HelpClient; words: Words; onNavigate: (section: Section, tab?: string) => void; onOpenArticle?: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [result, setResult] = useState<QuickResult | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function read() {
    setBusy(true); setError(""); setResult(null);
    try { setPreview(await previewDiagnostics(client)); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  async function run() {
    if (!preview) return;
    setBusy(true);
    try { setResult(await quickCheck(client, preview.snapshot)); setPreview(null); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  if (!open) {
    return <div className="help-quick"><button type="button" className="small-button" onClick={() => setOpen(true)}>{words.quickCheck}</button></div>;
  }
  return (
    <div className="help-quick" role="group" aria-label={words.quickCheck}>
      <p className="muted small">{words.quickIntro}</p>
      {!preview && !result && <button type="button" className="small-button primary" disabled={busy} onClick={() => void read()}>{words.runCheck}</button>}
      {preview && (
        <div className="help-preview">
          <table><tbody>{preview.rows.map((row) => <tr key={row.field}><th scope="row">{row.field}</th><td className="mono">{row.value}</td></tr>)}</tbody></table>
          {preview.rows.length === 0 && <p className="muted small">{words.none}</p>}
          <div className="help-actions">
            <button type="button" className="small-button primary" disabled={busy} onClick={() => void run()}>{words.quickRun}</button>
            <button type="button" className="small-button" onClick={() => setPreview(null)}>{words.cancel}</button>
          </div>
        </div>
      )}
      {result && (
        <div role="status" aria-live="polite">
          {result.findings.length === 0 ? <p>{words.quickNone}</p> : (
            <>
              <strong>{words.quickProblems}</strong>
              <ul>
                {result.findings.map((item) => (
                  <li key={item.flow_id}>
                    <span>{item.title}: {item.explanation}</span>{" "}
                    {onOpenArticle && <button type="button" className="link small" onClick={() => onOpenArticle(item.article_id)}>{words.openArticle}</button>}
                    <ActionButtons actions={item.next_actions.filter((a) => a.type === "navigate").map((a) => ({ target: toTarget(a), label: labelOf(a) }))} onNavigate={onNavigate} />
                  </li>
                ))}
              </ul>
            </>
          )}
          {result.inconclusive > 0 && <p className="muted small">{fill(words.quickUnsure, { n: result.inconclusive })}</p>}
          <button type="button" className="small-button" onClick={() => setResult(null)}>{words.cancel}</button>
        </div>
      )}
      {error && <p role="alert" className="small">{error}</p>}
    </div>
  );
}

const labelOf = (a: FlowAction) => ({
  "desktop.open_section": "Open " + (a.params?.section ?? "screen"), "desktop.open_ai_hub": "Open the AI Hub",
  "desktop.open_settings": "Open Settings", "desktop.open_devices": "Open My devices",
}[a.action ?? ""] ?? "Open");
