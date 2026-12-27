"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef } from "react";
import { DOCS, NAV } from "./nav";

const current = (pathname: string, href: string) => (pathname === href ? "page" : pathname.startsWith(href) ? "true" : undefined);

/** The menu bar's links on a wide screen. */
export default function NavLinks() {
  const pathname = usePathname() ?? "";
  return (
    <ul className="hidden items-center gap-1 lg:flex">
      {NAV.map(({ href, label }) => (
        <li key={href}><Link href={href} className="navlink" aria-current={current(pathname, href)}>{label}</Link></li>
      ))}
    </ul>
  );
}

/** A menu that folds. It is a plain <details>, so it opens without JavaScript; the script only closes it again. */
function Fold({ label, className, children }: { label: React.ReactNode; className: string; children: React.ReactNode }) {
  const pathname = usePathname();
  const box = useRef<HTMLDetailsElement>(null);
  useEffect(() => { box.current?.removeAttribute("open"); }, [pathname]);
  useEffect(() => {
    const away = (event: Event) => {
      const menu = box.current;
      if (menu?.open && !menu.contains(event.target as Node)) menu.open = false;
    };
    const escape = (event: KeyboardEvent) => {
      const menu = box.current;
      if (event.key !== "Escape" || !menu?.open) return;
      menu.open = false;
      menu.querySelector("summary")?.focus();
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("focusin", away);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("focusin", away);
      document.removeEventListener("keydown", escape);
    };
  }, []);
  return (
    <details ref={box} className={className} onClick={(event) => { if ((event.target as Element).closest("a")) box.current!.open = false; }}>
      <summary>{label}</summary>
      {children}
    </details>
  );
}

/** The same links on a phone, behind one Menu button. */
export function PhoneMenu() {
  const pathname = usePathname() ?? "";
  return (
    <Fold className="phone-menu lg:hidden" label={<><span className="bars" aria-hidden="true" />Menu</>}>
      <ul>
        {[{ href: "/download/", label: "Download" }, ...NAV].map(({ href, label }) => (
          <li key={href}><Link href={href} aria-current={current(pathname, href)}>{label}</Link></li>
        ))}
      </ul>
    </Fold>
  );
}

/** The list of guides: beside the page on a wide screen, folded above it on a phone. */
export function DocsNav() {
  const pathname = usePathname() ?? "";
  const list = (
    <ul className="guides">
      {DOCS.map(({ href, title }) => (
        <li key={href}><Link href={href} aria-current={pathname === href ? "page" : undefined}>{title}</Link></li>
      ))}
    </ul>
  );
  return (
    <>
      <nav aria-label="Guides" className="sticky top-24 hidden self-start lg:block">
        <Link href="/docs/" className="mb-2 block px-3 text-sm font-semibold text-text no-underline">Documentation</Link>
        {list}
      </nav>
      <nav aria-label="Guides" className="lg:hidden"><Fold className="guide-menu" label="All guides">{list}</Fold></nav>
    </>
  );
}
