import { STATE_LABEL, type State } from "../features";

export default function Chip({ state }: { state: State }) {
  return <span className={`chip chip-${state}`}>{STATE_LABEL[state]}</span>;
}
