"use client";

import { usePathname } from "next/navigation";

/** The first stop for the Tab key. In the guides it also jumps over the list of guides. */
export default function SkipLink() {
  const guide = (usePathname() ?? "").startsWith("/docs");
  return (
    <a href={guide ? "#guide" : "#main"} className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 bg-panel px-3 py-2 rounded">
      Skip to content
    </a>
  );
}
