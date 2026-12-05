"""A full-screen moving test picture for measuring screen-capture throughput (closes itself after the given seconds).

    python scripts/motion_window.py 15

Uses Tk only; draws large moving blocks on a topmost borderless window so every frame of the screen changes.
"""
import sys
import time
import tkinter as tk

seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 15
root = tk.Tk()
root.attributes("-fullscreen", True)
root.attributes("-topmost", True)
canvas = tk.Canvas(root, highlightthickness=0, bg="black")
canvas.pack(fill="both", expand=True)
width, height = root.winfo_screenwidth(), root.winfo_screenheight()
blocks = [canvas.create_rectangle(0, 0, 10, 10, fill=color, width=0)
          for color in ("#e05030", "#30a0e0", "#40d070", "#d0c030", "#a050e0", "#ffffff")]
started = time.perf_counter()


def step():
    t = time.perf_counter() - started
    if t > seconds:
        root.destroy()
        return
    for i, block in enumerate(blocks):
        x = int((0.5 + 0.45 * __import__("math").sin(t * (1.1 + i * .37))) * (width - 400))
        y = int((0.5 + 0.45 * __import__("math").cos(t * (0.9 + i * .29))) * (height - 300))
        canvas.coords(block, x, y, x + 400, y + 300)
    root.after(4, step)


step()
root.mainloop()
