"""Per-stage timing of recent Jarvis Live turns, read from the agent's own timing log (no call is placed, nothing is sent).

    python scripts/live_stage_report.py [--log PATH] [--last N] [--json]

The Live agent (jarvis_live/agent.py) already writes one line per stage per turn to livekit/agent.log. This groups them by
turn and shows where the time went between the end of the caller's speech and the first reply audio:

    vad          end of speech to the voice-activity decision          (speech_end_to_vad_end_ms)
    stt          the speech-recognition request (Whisper)              (stt_request_ms)
    brain        recognised text to the first token of the answer      (stt_to_first_token_ms)
    tts          first token to the first reply audio frame            (first_token_to_first_audio_ms)
    total        end of speech to the first reply audio frame          (speech_end_to_first_frame_ms)

Run `python scripts/jarvis_live_call_test.py "<question>" ta` first to produce a Tamil turn, then run this. It only reads
the log; it never touches settings or models.
"""
import argparse
import json
import os
import re
import sys
from collections import OrderedDict

STAGES = (
    ("vad", "speech_end_to_vad_end_ms"),
    ("stt", "stt_request_ms"),
    ("brain", "stt_to_first_token_ms"),
    ("tts", "first_token_to_first_audio_ms"),
    ("total", "speech_end_to_first_frame_ms"),
)
LINE = re.compile(r"turn=([0-9a-f]+) ([a-z_]+_ms)=(\d+)")


def default_log():
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "OpenJarvisLocal", "livekit", "agent.log")


def parse(lines):
    """turn id -> {metric name: milliseconds}, in the order the turns first appear. Lines that are not timing lines are skipped."""
    turns = OrderedDict()
    for raw in lines:
        try:
            message = json.loads(raw).get("message", "")
        except (ValueError, AttributeError):
            message = raw
        match = LINE.search(message)
        if match:
            turns.setdefault(match.group(1), {})[match.group(2)] = int(match.group(3))
    return turns


def rows(turns, last=8):
    """One row per turn that reached reply audio: the turn id (short) and the five stage times, None where a stage is missing."""
    complete = [(turn, metrics) for turn, metrics in turns.items() if "speech_end_to_first_frame_ms" in metrics]
    return [{"turn": turn[:6], **{name: metrics.get(key) for name, key in STAGES}} for turn, metrics in complete[-last:]]


def render(table):
    if not table:
        return "No finished turns in the log."
    head = f"{'turn':<8}" + "".join(f"{name:>8}" for name, _ in STAGES) + "   (milliseconds)"
    out = [head]
    for row in table:
        out.append(f"{row['turn']:<8}" + "".join(f"{'-' if row[name] is None else row[name]:>8}" for name, _ in STAGES))
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--log", default=default_log())
    parser.add_argument("--last", type=int, default=8)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        with open(args.log, encoding="utf-8", errors="replace") as handle:
            table = rows(parse(handle), args.last)
    except OSError as error:
        print(f"Cannot read {args.log}: {error}", file=sys.stderr)
        return 1
    print(json.dumps(table, indent=2) if args.json else render(table))
    return 0


if __name__ == "__main__":
    sys.exit(main())
