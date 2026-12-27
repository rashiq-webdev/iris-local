import CopyButton from "./CopyButton";

/** Commands to paste into a terminal. Long lines scroll inside the box. */
export default function Code({ text, label = "Copy the commands" }: { text: string; label?: string }) {
  return (
    <div className="code not-prose">
      <pre tabIndex={0}><code>{text}</code></pre>
      <CopyButton text={text} label={label} />
    </div>
  );
}
