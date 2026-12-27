"use client";

import { useEffect } from "react";

/** Opens the question an address points at (/faq/#...), when the page loads and when the address changes. */
export default function OpenLinked() {
  useEffect(() => {
    const open = () => {
      let id = window.location.hash.slice(1);
      try { id = decodeURIComponent(id); } catch { /* not a valid address: use it as it is */ }
      const heading = id ? document.getElementById(id) : null;
      const question = heading?.closest<HTMLDetailsElement>(".questions details");
      if (!heading || !question) return;
      question.open = true;
      heading.scrollIntoView();
    };
    open();
    window.addEventListener("hashchange", open);
    return () => window.removeEventListener("hashchange", open);
  }, []);
  return null;
}
