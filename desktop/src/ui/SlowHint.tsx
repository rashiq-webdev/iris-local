import { useEffect, useState } from "react";
import { BRAND } from "../branding";

/** Shown while an answer is awaited: after 10 seconds it says why the first one is slow and how long it has been, so a PC without a
 *  graphics card does not look frozen. Unmount it when the answer (or its first words) arrives. */
export default function SlowHint() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const began = Date.now();
    const timer = setInterval(() => setSeconds(Math.round((Date.now() - began) / 1000)), 1000);
    return () => clearInterval(timer);
  }, []);
  if (seconds < 10) return null;
  const time = seconds < 60 ? `${seconds} seconds` : `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
  return <p className="muted small">
    {BRAND.assistant} is still working ({time}). The first answer takes the longest, because the AI has to load. On a PC without a graphics
    card it can take several minutes.
  </p>;
}
