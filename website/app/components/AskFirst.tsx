"use client";

import { useRef, useState } from "react";

/** The first thing on the home page: one request, waiting for the visitor's answer, in the app's own words (the approval text
 * is jarvis_core/tools_files.py's, the buttons are HomeScreen.kt's). It is an example: nothing here talks to a PC. */
const RESULT = {
  approve: { pc: "Moved to the Recycle Bin", said: "Done. It's in the Recycle Bin, so you can still get it back." },
  deny: { pc: "Nothing was changed", said: "Okay, I left it where it is." },
};
type Answer = keyof typeof RESULT;

export default function AskFirst() {
  const [answer, setAnswer] = useState<Answer | null>(null);
  const again = useRef<HTMLButtonElement>(null);
  const first = useRef<HTMLButtonElement>(null);
  const choose = (next: Answer | null) => {
    setAnswer(next);
    // The button that was tapped goes away: keep the keyboard on this example.
    requestAnimationFrame(() => (next ? again : first).current?.focus({ preventScroll: true }));
  };
  const gone = answer === "approve";
  return (
    <figure className="ask" aria-label="Example: Iris asks before it deletes a file">
      <div className="ask-pc">
        <p className="ask-place">Your PC, Downloads folder</p>
        <ul>
          <li><span>holiday-photos.zip</span><span>212 MB</span></li>
          <li className={gone ? "ask-gone" : answer ? "" : "ask-held"}><span>old-setup.exe</span><span>{gone ? "Recycle Bin" : "48 MB"}</span></li>
          <li><span>rent-receipt.pdf</span><span>1 MB</span></li>
        </ul>
        <p className="ask-state">{answer ? RESULT[answer].pc : "Waiting for your answer"}</p>
      </div>
      <div className="ask-phone">
        <p className="ask-place">Your phone</p>
        <p className="ask-you">Delete the old setup file in Downloads</p>
        <div className="ask-card" aria-live="polite">
          {answer ? (
            <>
              <p>{RESULT[answer].said}</p>
              <button ref={again} type="button" className="btn btn-ghost btn-small mt-4 w-full" onClick={() => choose(null)}>Ask again</button>
            </>
          ) : (
            <>
              <p className="font-semibold">Move this file to the Recycle Bin (48.0 MB)?</p>
              <p className="mt-1 text-sm text-muted">Downloads\old-setup.exe</p>
              <div className="mt-4 flex gap-2">
                <button ref={first} type="button" className="btn btn-primary btn-small flex-1" onClick={() => choose("approve")}>Approve</button>
                <button type="button" className="btn btn-ghost btn-small flex-1" onClick={() => choose("deny")}>Deny</button>
              </div>
            </>
          )}
        </div>
      </div>
      <figcaption>An example you can try. It isn’t connected to a PC.</figcaption>
    </figure>
  );
}
