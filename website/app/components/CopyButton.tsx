"use client";

import { useState } from "react";

/** Copies the text, or, where the browser refuses, says so: the text itself can always be selected. */
export default function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [said, setSaid] = useState("");
  const say = (word: string) => { setSaid(word); setTimeout(() => setSaid(""), 2000); };
  return (
    <>
      <button type="button" className="copy" aria-label={label}
        onClick={() => { try { navigator.clipboard.writeText(text).then(() => say("Copied"), () => say("Select it")); } catch { say("Select it"); } }}>
        {said || "Copy"}
      </button>
      {/* Outside the button: its aria-label hides what is written inside it from a screen reader. */}
      <span role="status" className="sr-only">{said === "Select it" ? "Copying is blocked. Select the text instead." : said}</span>
    </>
  );
}
