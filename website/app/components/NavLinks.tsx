"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const NAV = [
  { href: "/features/", label: "Features" },
  { href: "/ai-hub/", label: "AI Hub" },
  { href: "/download/", label: "Download" },
  { href: "/hardware/", label: "Hardware" },
  { href: "/docs/", label: "Docs" },
  { href: "/help/", label: "Help" },
  { href: "/faq/", label: "FAQ" },
];

export default function NavLinks() {
  const pathname = usePathname() ?? "";
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-1">
      {NAV.map((item) => {
        const active = pathname === item.href || pathname.startsWith(item.href);
        return (
          <li key={item.href}>
            <Link href={item.href} className="navlink" aria-current={active ? "page" : undefined}>{item.label}</Link>
          </li>
        );
      })}
    </ul>
  );
}
