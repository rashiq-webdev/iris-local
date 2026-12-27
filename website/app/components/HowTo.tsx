// The how-to videos (recorded by scripts/site_media/record.py from the real app, with example data). They have no sound: the captions
// are in the picture, and the same steps are written below each one for people who can't watch it.
export const VIDEOS = {
  "install-windows": {
    title: "Install Iris on Windows",
    seconds: 30,
    note: "The Windows warning is drawn; the rest is the real app. Setup is sped up from about 6 minutes on our test PC.",
    steps: [
      "Open the file you downloaded. Windows warns, because Iris is not code-signed yet. Compare the checksum, then choose More info and Run anyway.",
      "Voice and local AI are ticked for you. Untick what you don't want.",
      "Iris sets itself up and shows a percentage. No administrator rights are needed.",
      "Iris walks you through the rest.",
    ],
  },
  "pair-phone": {
    title: "Pair your phone",
    seconds: 48,
    note: "The real app, with an example address and an example phone. Tailscale's own steps are simulated and shortened.",
    steps: [
      "On your PC, open Devices, then Pair. The first time only, choose Set up phone access. It installs Tailscale and asks you to sign in; only your own account gets in.",
      "On your phone, install Tailscale, sign in with the same account and switch it on.",
      "On your PC, choose Pair a new device.",
      "Point your phone's camera at the QR code and tap the link. Iris opens. Type the 6-digit code; it works once.",
      "At first, the phone can only talk to Iris. Switch on what else it may do. You can remove the phone at any time.",
    ],
  },
};

export default function HowTo({ video, heading = "h3" }: { video: keyof typeof VIDEOS; heading?: "h2" | "h3" | "h4" }) {
  const { title, seconds, note, steps } = VIDEOS[video];
  const Heading = heading;
  return (
    <figure className="card min-w-0">
      <Heading className="mt-0! mb-3 text-lg font-semibold">{title} <span className="text-sm font-normal text-muted">({seconds} seconds, no sound)</span></Heading>
      <video controls muted playsInline preload="none" width={1280} height={800} poster={`/media/${video}.webp`} aria-label={`${title}, video`}
        className="h-auto w-full rounded-lg border border-line bg-bg">
        <source src={`/media/${video}.mp4`} type="video/mp4" />
        <a href={`/media/${video}.mp4`}>Download the video</a>
      </video>
      <figcaption className="mt-3 text-sm text-muted">
        {note}
        <details className="mt-2">
          <summary className="cursor-pointer text-text">The same steps in words</summary>
          <ol className="mt-2 grid list-decimal gap-1 pl-5">{steps.map((step) => <li key={step}>{step}</li>)}</ol>
        </details>
      </figcaption>
    </figure>
  );
}
