# Dry run

Say **"dry run: <request>"** (typed or spoken; "hey Iris, dry run, close the tab") and Iris plans and checks the
request exactly as usual but does nothing: no click, key, file, message or command is carried out, and no approval box
is shown. You get "would do X" for each step. Idea from Freefall's Dry-run mode (MIT), written for Iris.

For every request, set the setting `dry_run` to `true` (default `false`). The words "dry run:" still work when it is off.

## What happens

- Every check still runs: pause, Stop, safe mode, the rules for each channel and tier, the untrusted-content gate and
  argument validation. A call the rules would refuse is refused and the reason is reported.
- Tools that only read (risk tier `read`: listing windows, `screen_elements`, status) run for real, so the plan can use
  the real screen.
- Every other tool returns "Dry run, nothing was done: would <what it would do>". When the real run would have asked
  you first, it adds "(you would be asked first)". The model is told to treat the step as done and to finish with a
  step-by-step summary.
- Simple commands without a model ("volume up", "scroll down") answer with the same "would" sentence.
- Each simulated step is written to the audit log (`dry_run` / `would_do`, with the tool, risk and whether it would ask).

## Limits

- A plan that depends on what a step changes (clicking a link, then reading the next page) cannot be followed past the
  first step: the screen stays as it is. The model is told so, but long plans may stop early.
- `describe_screen` needs your approval in a real run (tier consequential), so a dry run only says it would look.
- Tools that are not marked `read` but are harmless are still only described.
