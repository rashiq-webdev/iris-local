import { DocsNav } from "../components/NavLinks";

export default function DocsLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid gap-6 lg:grid-cols-[15rem_minmax(0,1fr)] lg:gap-12">
      <DocsNav />
      <article id="guide" tabIndex={-1} className="prose scroll-mt-24 outline-none min-w-0 max-w-3xl">{children}</article>
    </div>
  );
}
