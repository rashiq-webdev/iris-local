import { Badge } from "@astryxdesign/core/Badge";
import { STATE_LABEL, type State } from "../features";

const LOOK = { verified: "green", experimental: "yellow", coming: "purple" } as const;

export default function Chip({ state }: { state: State }) {
  return <Badge variant={LOOK[state]} label={STATE_LABEL[state]} className="shrink-0 text-xs" />;
}
