import { useState } from "react";
import { previewSupportReport, saveSupportReport, type HelpClient, type SavedReport, type SupportReport } from "../helpApi";
import { fill, type Words } from "../help";

const message = (error: unknown) => (error instanceof Error ? error.message : "The report could not be made.");

/** "Export support report": click to PREVIEW the exact text, then click again to save it as a local file. The report is
 * allow-listed PC status plus sanitised error codes; it is never sent anywhere by this app. */
export default function SupportReportPanel({ client, words }: { client: HelpClient; words: Words }) {
  const [report, setReport] = useState<SupportReport | null>(null);
  const [saved, setSaved] = useState<SavedReport | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function preview() {
    setBusy(true); setError(""); setSaved(null);
    try { setReport(await previewSupportReport(client)); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  async function save() {
    if (!report) return;
    setBusy(true); setError("");
    try { setSaved(await saveSupportReport(client, report.digest)); setReport(null); }
    catch (e) {
      setError(/changed/i.test(message(e)) ? words.supportChanged : message(e));
      setReport(null);
    } finally { setBusy(false); }
  }
  return (
    <section className="card help-support" aria-labelledby="help-support-title">
      <h3 id="help-support-title">{words.support}</h3>
      <p className="muted">{words.supportIntro}</p>
      {!report && <button type="button" className="small-button primary" disabled={busy} onClick={() => void preview()}>{words.supportPreview}</button>}
      {report && (
        <>
          <p className="small">{words.supportShown}</p>
          <pre className="help-report-text" tabIndex={0} aria-label={words.support}>{report.text}</pre>
          <div className="help-actions">
            <button type="button" className="small-button primary" disabled={busy} onClick={() => void save()}>{words.supportSave}</button>
            <button type="button" className="small-button" onClick={() => setReport(null)}>{words.cancel}</button>
          </div>
        </>
      )}
      {saved && <p role="status">{fill(words.supportSaved, { file: saved.file, folder: saved.folder })}</p>}
      {error && <p role="alert" className="help-error">{error}</p>}
    </section>
  );
}
