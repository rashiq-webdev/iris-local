# Companion eye

The collapsed Companion orb is the Iris icon itself (`brand/iris/iris-mark.svg`, `ic_iris_mark.xml`) drawn on a Canvas
at orb size: the pointed almond outline with the cyan-indigo-violet gradient, the two iris rings and the six aperture
blades with the diagonal indigo-violet gradient, and the cyan pupil ring and dot with a soft glow, on a dark navy disc
(pure black with AMOLED). The path numbers are the icon's own (512 x 512 units, scaled to the orb; strokes are thickened
only when the orb is tiny). The pupil uses the accent setting (Cyan is now the brand #22D3EE, as in the icon). Size,
opacity, AMOLED and the unread badge are unchanged. The picture for any moment is pure math in `OrbEye.kt` (`EyePoser`,
`EyeBlink`, `BlinkScheduler`, tested by `OrbEyeTest`); `OrbView` only draws it. The lids close by squashing the whole eye
vertically about its centre line; fully closed, the almond is one gradient line.

Offline check (not a device render): a Pillow port of the same paths, strokes and gradients was compared by eye with
`static/icons/icon-512.png`.

## States

| State | Eye | Motion (only if animation is allowed) |
|---|---|---|
| Idle / Done | the icon's eye exactly | blink every 4-7 s (random), 15% double blink |
| Listening | eye 8% taller, ring and glow brightest | pupil ring and dot breathe with the mic level |
| Speaking | the icon's eye | pupil ring and glow pulse (1.2 s; no voice level is fed while speaking) |
| Thinking | the icon's eye | blades turn up to 8 degrees, pupil glances left and right (3.2 s), plus the idle blink |
| Working | the icon's eye | pupil circles slowly |
| Needs your OK | 5% taller, amber outline and rings | ring and glow pulse (1.8 s); the badge shows |
| Error | lid half lowered (50%), red outline | none |
| Not listening (paused/muted) | closed: one grey line, small dot | none |
| PC not reachable | closed: one grey line, slash | none |

Owner exception: this is the one idle animation allowed by the brand rules (they said "no idle animation"). It is blink-only.

Reduced motion, animation intensity Off, the system animator scale 0, or a hidden orb: a static eye (the resting
opening of the state), no blinking, no animator, no timer.

## Battery decision

An idle blink must not keep a 60 fps loop alive. `BlinkScheduler` picks the next blink 4-7 s away; the view waits with a
single `postDelayed` (the CPU is idle), plays a 250 ms (double: 590 ms) `ValueAnimator` for the blink, and goes back to
waiting. Frame loops exist only for thinking, working and needs-your-OK, and only while that state lasts. Listening has no loop: it redraws when a mic level update arrives. The overlay also stops when the display turns off. Everything stops when the view is hidden or detached.

## Rules kept

Class and resource ids keep the old internal names; every user-visible label says Iris. A Companion name saved before the
rename ("Jarvis", any case, or empty) is migrated to "Iris" when the file is read; a name the user typed is kept.
Brand colours follow `BRAND_GUIDELINES.md`; the warning colours (amber, red) are the existing Companion ones.
The tile, shortcuts and notifications already use the Iris eye mark (`ic_stat_jarvis`, white eye).
