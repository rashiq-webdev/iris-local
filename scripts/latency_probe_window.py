"""A full-screen window for measuring input-to-picture latency on the phone's live view (docs/performance/ANDROID_MEASUREMENTS.md).

Run it on the PC, open the phone's live view with `?stats=1&probe=1`, and leave it up for a minute or two. Every time the pointer
moves over the window it flips between black and white. The phone page moves the pointer a few pixels every 1.5 seconds, waits
for the middle pixel of the decoded picture to change, and reports how long that took (input-to-pixel, the whole loop: phone ->
network -> PC input -> screen capture -> encode -> network -> decode). Read the numbers with scripts/read_client_stats.py.

Only pointer *moves* are used (no clicks, no keys). Press Escape or close the window to stop. The colour flips are written
with a timestamp to the log file given by --log, if any, so the PC side of the timing can be checked too.

    python scripts/latency_probe_window.py [--log probe.log] [--seconds 300]
"""
import argparse
import time
import tkinter as tk


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--log", help="write one line per flip (monotonic seconds) here")
    parser.add_argument("--seconds", type=float, default=300.0, help="close by itself after this long (default 300)")
    args = parser.parse_args(argv)

    root = tk.Tk()
    root.title("Jarvis latency probe (Esc closes)")
    root.attributes("-fullscreen", True)
    root.attributes("-topmost", True)
    canvas = tk.Canvas(root, bg="black", highlightthickness=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)
    state = {"white": False, "last": 0.0, "flips": 0}
    log = open(args.log, "a", encoding="utf-8") if args.log else None

    def flip(_event):
        now = time.monotonic()
        if now - state["last"] < 0.3:  # one flip per probe nudge, not per pixel of a movement
            return
        state["last"] = now
        state["white"] = not state["white"]
        state["flips"] += 1
        canvas.configure(bg="white" if state["white"] else "black")
        if log:
            log.write(f"{now:.4f} flip {state['flips']}\n")
            log.flush()

    canvas.bind("<Motion>", flip)
    root.bind("<Escape>", lambda _e: root.destroy())
    root.after(int(args.seconds * 1000), root.destroy)
    try:
        root.mainloop()
    finally:
        if log:
            log.close()
    print(f"{state['flips']} flips")


if __name__ == "__main__":
    main()
