import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { BRAND } from "../branding";

/**
 * Asking the user (docs/product/DESIGN_SYSTEM.md, "Dialog"): a themed modal on the native <dialog> element (focus kept
 * inside, Esc and Cancel close, labelled for screen readers), in place of window.confirm / window.prompt.
 *
 *   if (!(await confirmAsk("Remove this device?", { action: "Remove", danger: true }))) return;
 *   const text = await promptAsk("Reply to Mum");
 */
export interface AskOptions {
  title?: string;
  action?: string;        // the confirm button's label (default "OK")
  danger?: boolean;       // the action is destructive or risky: shown in the danger style
  placeholder?: string;   // promptAsk only
  initial?: string;       // promptAsk only
}

interface DialogProps extends AskOptions {
  message: string;
  input: boolean;
  onDone: (value: string | null) => void;
}

function AskDialog({ message, input, title, action, danger, placeholder, initial, onDone }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState(initial ?? "");
  const done = useRef(false);

  function finish(value: string | null) {
    if (done.current) return;
    done.current = true;
    ref.current?.close?.();
    onDone(value);
  }

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");  // environments without <dialog> support (tests)
  }, []);

  const lines = message.split("\n");
  return (
    <dialog
      ref={ref}
      className="ask"
      aria-labelledby="ask-title"
      aria-describedby="ask-message"
      onCancel={(event) => {
        event.preventDefault();
        finish(null);
      }}
    >
      <form
        method="dialog"
        onSubmit={(event) => {
          event.preventDefault();
          if (input && !text.trim()) return;
          finish(input ? text.trim() : "yes");
        }}
      >
        <h3 id="ask-title">{title ?? (input ? `${BRAND.assistant} needs a little more` : "Are you sure?")}</h3>
        <div id="ask-message" className="ask-message">
          {lines.map((line, index) => (line ? <p key={index}>{line}</p> : null))}
        </div>
        {input && (
          <input
            autoFocus
            className="ask-input"
            value={text}
            placeholder={placeholder}
            aria-label={lines[0]}
            onChange={(event) => setText(event.target.value)}
          />
        )}
        <div className="row ask-actions">
          <button type="button" onClick={() => finish(null)} autoFocus={!input && danger}>Cancel</button>
          <button type="submit" className={danger ? "danger" : "primary"} autoFocus={!input && !danger}
                  disabled={input && !text.trim()}>
            {action ?? "OK"}
          </button>
        </div>
      </form>
    </dialog>
  );
}

function show(message: string, input: boolean, options: AskOptions): Promise<string | null> {
  return new Promise((resolve) => {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const root = createRoot(host);
    root.render(
      <AskDialog
        {...options}
        message={message}
        input={input}
        onDone={(value) => {
          resolve(value);
          window.setTimeout(() => {
            root.unmount();
            host.remove();
          }, 0);
        }}
      />,
    );
  });
}

/** true when the user confirms, false when they cancel (Cancel, Esc). */
export async function confirmAsk(message: string, options: AskOptions = {}): Promise<boolean> {
  return (await show(message, false, options)) !== null;
}

/** The text the user typed, or null when they cancel. */
export function promptAsk(message: string, options: AskOptions = {}): Promise<string | null> {
  return show(message, true, options);
}
