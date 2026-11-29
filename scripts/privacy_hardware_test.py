"""Privacy Mode hardware check (Jarvis Connect C4), run only with the owner watching the PC's screen.

Makes the virtual monitor the only display for SECONDS seconds, captures what it shows (DXGI, then GDI), then
restores the saved layout, whatever happens (finally + a second restore attempt + DisplaySwitch as a last resort).
Prints what Windows reported at each step. The owner confirms by eye that the laptop panel showed nothing.

    python scripts/privacy_hardware_test.py [seconds]
"""
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import display_topology  # noqa: E402

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 10


def describe(summary):
    return (f"virtual={[p['name'] for p in summary['virtual']]} physical={[p['name'] for p in summary['physical']]} "
            f"duplicated={summary['duplicated']}")


def capture_checks():
    """What a viewer would get while private: DXGI duplication output sizes, and a GDI picture."""
    results = {}
    try:
        from jarvis_core import video_stream

        results["monitors"] = video_stream.monitors()
        capture = video_stream.Capture(0, 10, 1920, "nv12")
        frame = capture.read()
        results["capture"] = f"{capture.kind} {frame.width}x{frame.height}"
        capture.close()
    except Exception as error:  # noqa: BLE001
        results["capture"] = f"failed: {error!r}"[:200]
    try:
        from jarvis_core import remote_screen

        image = remote_screen.shot()
        lit = sum(1 for pixel in image.resize((64, 36)).get_flattened_data() if sum(pixel[:3]) > 30)
        results["gdi"] = f"{image.width}x{image.height}, lit {lit}/2304"
    except Exception as error:  # noqa: BLE001
        results["gdi"] = f"failed: {error!r}"[:200]
    return results


def main():
    print("before:", describe(display_topology.summary()), flush=True)
    applied = False
    try:
        after = display_topology.apply_only_virtual()
        applied = True
        print("private:", describe(after), flush=True)
        time.sleep(1.5)
        for key, value in capture_checks().items():
            print(f"  {key}: {value}", flush=True)
        time.sleep(max(0.0, SECONDS - 3))
    except Exception as error:  # noqa: BLE001
        print("apply failed:", repr(error), flush=True)
    finally:
        code = display_topology.restore()
        time.sleep(1.5)
        back = display_topology.summary()
        if back["physical"] == [] and applied:
            print("first restore didn't bring a physical screen back; trying again", flush=True)
            display_topology.restore()
            time.sleep(1.5)
            back = display_topology.summary()
        if not back["physical"]:
            subprocess.run(["DisplaySwitch.exe", "/clone"], check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            time.sleep(2)
            back = display_topology.summary()
        print(f"restored (code {code}):", describe(back), flush=True)


if __name__ == "__main__":
    main()
