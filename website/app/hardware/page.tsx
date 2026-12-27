import type { Metadata } from "next";
import Advisor from "./Advisor";

export const metadata: Metadata = {
  title: "Hardware: which local AI model can my PC run?",
  description: "Check what your PC needs to run a local AI assistant, and which model size suits your graphics card and memory.",
};

export default function Hardware() {
  return (
    <>
      <p className="eyebrow">Hardware advisor</p>
      <h1 className="mt-4 text-4xl font-bold sm:text-5xl">What your PC needs</h1>
      <p className="mt-3 max-w-2xl text-muted">
        Iris is tested on Windows 11, x64 (Windows 10 22H2 should work but hasn't been tested yet). The AI part depends on your hardware; everything else —
        remote desktop, files, notifications, Privacy Mode — works without a dedicated graphics card.
      </p>
      <div className="mt-8"><Advisor /></div>
      <section className="prose mt-10 max-w-3xl">
        <h2>Without a graphics card</h2>
        <ul>
          <li>Connecting your phone, remote desktop, files, notifications and the clipboard work on any supported PC.</li>
          <li>Remote desktop video uses NVIDIA&apos;s or Intel&apos;s video encoder when there is one, and the processor otherwise (more CPU; AMD cards use the processor for now).</li>
          <li>The local AI works on the processor, slowly. You can also choose an optional cloud brain.</li>
        </ul>
        <h2>Android</h2>
        <p>Tested on one Android 16 phone. Other phones are being tested. Some phone makers stop background apps to save battery; allowing Iris to run in the background keeps the wake word (Experimental) and connection working.</p>
      </section>
    </>
  );
}
