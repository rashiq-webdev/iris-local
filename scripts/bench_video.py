"""Benchmark the remote-desktop video path on this PC (Jarvis Connect C3): DXGI capture through FFmpeg's ddagrab,
then H.264 encoding with each encoder that opens (NVENC, Quick Sync, x264). Prints one line per encoder with
capture and encode times and the bitrate. Run with the Jarvis venv:

    python scripts/bench_video.py [seconds] [fps]

Nothing is sent anywhere; frames are only measured.
"""
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import video_stream  # noqa: E402


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 5
    fps = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    print(f"monitors: {video_stream.monitors()}")
    for name in video_stream.ENCODERS:
        try:
            capture = video_stream.Capture(0, fps)
        except Exception as error:  # noqa: BLE001
            print(f"capture failed: {error!r}")
            return
        try:
            encoder = video_stream.Encoder(name, capture.width, capture.height, fps, 8_000_000)
        except Exception as error:  # noqa: BLE001
            print(f"{name}: unavailable ({str(error)[:80]})")
            capture.close()
            continue
        grab, encode, sizes, keys = [], [], [], 0
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            t0 = time.perf_counter()
            frame = capture.read()
            t1 = time.perf_counter()
            for packet in encoder.encode(frame):
                sizes.append(packet.size)
                keys += packet.is_keyframe
            t2 = time.perf_counter()
            grab.append((t1 - t0) * 1000)
            encode.append((t2 - t1) * 1000)
        encoder.close()
        capture.close()
        total = sum(sizes)
        print(f"{name:12s} {capture.width}x{capture.height} frames={len(grab)} ({len(grab) / seconds:.0f}/s) "
              f"capture median={statistics.median(grab):.1f}ms encode median={statistics.median(encode):.1f}ms "
              f"p95={sorted(encode)[int(len(encode) * .95) - 1]:.1f}ms bitrate={total * 8 / seconds / 1e6:.2f}Mbps "
              f"key={keys}")


if __name__ == "__main__":
    main()
