# Tamil by a real voice: manual test (about 10 minutes)

Nobody has yet tested Tamil with a real human voice through the phone. Do this once on the phone.

1. Restart Jarvis (so the new warm-up is active), open Jarvis Live on the phone and start a call. Wait 30 seconds
   after it connects (the Tamil model loads in the background). Audit line to look for in
   `%LOCALAPPDATA%\OpenJarvisLocal\audit.jsonl`: `"kind": "speech", "outcome": "tamil_warmed"`.
2. Say each of these, one per turn, normal speed, a second of silence after each:
   - இப்போது நேரம் என்ன?
   - இன்று என்ன கிழமை?
   - ஒலியை குறை.
   - குரோம் ஆப்பை திற.
   - இன்று வானிலை எப்படி இருக்கிறது?
   - நாளை காலை ஏழு மணிக்கு நினைவூட்டு.
   Then two English ones: "What time is it?" and "Turn the volume down."
3. What to look for: Jarvis answers each question in the language you spoke; a turn that gets no answer is a failure.
4. Log lines (audit.jsonl, newest at the end): `"kind": "live_voice", "outcome": "stt"` has `chars` (0 = empty
   result), `recognition_ms` (Tamil on the CPU is 4-7 s; about 0.3 s on the GPU). If `voice_debug` is on (it is), the voice
   debug folder keeps the candidates per turn (`general` vs `tamil`, their scores and the reason one was dropped).
5. Write down for each phrase: heard text (the captions/transcript), empty or not, wrong language, seconds to reply.
6. If any turn is empty: note whether it was the first turn after the call started, whether the voice lock was on
   (Settings > voice lock), and how loud you were (a very quiet clip, RMS under 0.03, is dropped on purpose).
7. For a recording-based check on the PC: save a 16-bit WAV of the same phrase (phone voice recorder is fine; keep it
   private) and run `venv\Scripts\python.exe scripts\tamil_stt_eval.py --wav my.wav --expected "<the text>" --warm`.
   To send the same recording through a live call: `python scripts\jarvis_live_call_test.py "" ta my.wav`.
