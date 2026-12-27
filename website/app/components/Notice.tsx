import { Card } from "@astryxdesign/core/Card";
import Icon from "./Icon";

/** Something to know before you go on. */
export default function Notice({ title, children, className = "" }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <Card role="note" variant="yellow" padding={4} className={`border border-warn/40 ${className}`}>
      <div className="flex gap-3">
        <Icon name="warn" className="mt-0.5 h-5 w-5 text-warn" />
        <div className="min-w-0"><p className="font-semibold">{title}</p><div className="mt-1">{children}</div></div>
      </div>
    </Card>
  );
}
