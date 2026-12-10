# User journeys

Stitch's tools available here create and edit screens and design systems. I found no tool for linking screens into clickable prototypes, so the journeys below are interaction specs that point to real generated screens. No prototype links exist.

## A. First-time Windows user
Welcome -> Language -> What you need -> Setup type -> Check computer (screen 40550d28...) -> Choose AI -> Download (recovery: b9ec8f92...) -> first conversation (Ask Iris) -> Home.
Rules: every optional step is skippable; no jargon by default; closing the window resumes (the shipped setup already saves progress server-side).
Designed: step 5 and one recovery screen. Missing: the other steps.

## B. First-time Android user
Welcome -> Language -> Goals -> Connect computer (ae7d005d...; failure: 852c4a53...) -> Permissions (07a8dcb0...) -> Home -> Remote screen (b4531261...).
Designed: connect, failure, permission education, remote viewer. Missing: welcome, language, goals, remaining steps.

## C. Everyday AI
Home -> Ask Iris -> conversation (approval before answer) -> voice conversation (Listening, Thinking, Speaking) -> history.
Designed: all except history.

## D. Connected devices
Devices -> device details -> remote screen -> file transfer. Designed: Devices (desktop and Android), Android remote viewer. Missing: file transfer.

## E. Floating Companion
Collapsed eye with badge -> expanded card -> quick action -> personalized update. Designed: collapsed and expanded on Android. The Companion exists only on Android today.

## F. User support
Help -> ask a question -> troubleshooting -> relevant settings -> resolution. Designed: Help Center with panel, Android Help sheet. Help answers come from the built-in guide.

## G. AI model management
AI Hub -> recommended model -> details -> download -> select AI. Designed: AI Hub on both platforms with download progress. Missing: details and select-AI confirmation.

## H. Productivity
Activity -> running task -> approval -> completion notification. Designed: Activity on both platforms. Missing: the notification.
