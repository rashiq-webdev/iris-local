# Extended display (preview)

Use a paired Android phone or tablet as an extra Windows desktop. At the PC,
grant the device **Extended display** and **See the PC screen**, select it, and
choose **Start**. Drag a window across the edge of a physical screen to move it
onto the device. Touch control also requires the existing screen input grant.

## Display layout

Jarvis looks for the same installed Virtual Display Driver monitor as Privacy
Mode. Windows must expose an available target and an independent display source.
A newly extended monitor goes immediately to the right of the physical desktop.
An already extended VDD keeps its position and resolution. A VDD that duplicates
a physical screen needs a free source before it can become an independent screen.

Jarvis saves the active Windows paths and modes before applying a temporary
configuration. It checks every physical path and resolves the VDD rectangle
against the H.264 capture monitor list. Android uses that monitor for both video
and touch. Privacy Mode and Extended display share the display operation lock.

**Stop** at the PC restores the saved layout, including an existing VDD or clone.
Server startup and orderly shutdown also finish an outstanding restore. A lost
viewer has a 45-second reconnect window. Revoking access or pausing Jarvis ends
the session. If Windows refuses restoration, Jarvis keeps the journal and retries.
When a screen has been unplugged, reconnect it. While waiting, Jarvis attempts
to detach any VDD it added while keeping the currently active physical screens.

## Limits

The installed VDD supplies the resolution. The Android panel can scale the video.
Encoding, Wi-Fi, decoding and touch input all add latency. HDCP-protected content
cannot be streamed. The Windows lock screen and other users' sessions are outside
this preview. If Windows exposes no matching VDD, the PC needs a compatible
installed Virtual Display Driver. Jarvis does not install or configure drivers.

## Verification

Hardware verification is pending for Windows display negotiation, mixed-DPI
capture and touch, rotation, cloned screens, sleep, hot-plug and crash recovery.
Actual latency and Android H.264 decoder compatibility have not been measured.
After an abrupt server exit, recovery runs when the server next starts.
