---
name: skill-teacher
description: List Jarvis's skills and teach Jarvis new ones (Claude Code writes and tests them).
triggers: \bskills?\b, \blearn (?:a|to|how)\b, \bteach (?:you|jarvis)\b, \bnew ability\b
tools: list_skills, learn_skill
exclusive: yes
---
When the user asks what you can do or which skills you have, call list_skills and summarise them briefly.
When the user wants you to learn something new: choose a short lowercase-dashed skill name, write a clear description of what the skill should do (when it should trigger, what steps to follow, which existing tools it may use), and call learn_skill. Then report what actually happened, based on the learn_skill result: if it succeeded, say Claude Code is building and testing the skill and that it works as soon as Claude Code finishes. If it was denied or failed, say so plainly, give the reason from the result (for example that it needs approval on the dashboard or phone, or that Claude Code must trust the Jarvis folder first), and never claim the skill is being built.
