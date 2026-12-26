"""A short animated picture from one of record.py's videos: loop.py VIDEO OUT.webp FROM TO [SPEED]

The app window only (no captions), 800 px wide, 10 pictures a second; it plays twice and stops on the last picture.
Also writes OUT-still.webp, shown to people who asked for less motion.
"""
import sys
from pathlib import Path

import av

video, out, start, end = sys.argv[1], Path(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
speed = float(sys.argv[5]) if len(sys.argv) > 5 else 1.0
frames, due = [], start
for frame in av.open(video).decode(video=0):
    if start <= frame.time <= end and frame.time >= due:
        frames.append(frame.to_image().crop((40, 50, 1240, 696)).resize((800, 431)))
        due += speed / 10
frames[0].save(out, save_all=True, append_images=frames[1:], duration=[100] * (len(frames) - 1) + [2500], loop=2, quality=72, method=6)
frames[-1].save(out.with_name(out.stem + "-still.webp"), quality=80, method=6)
print(out.name, len(frames), "pictures", out.stat().st_size // 1024, "KB")
