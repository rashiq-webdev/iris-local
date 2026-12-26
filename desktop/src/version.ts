/** This app's full version, beta number included ("2.0.0-beta.5"), from the two files jarvis_core/version.py describes. */
import base from "../../VERSION?raw";
import pre from "../../PRERELEASE?raw";

export const VERSION = pre.trim() === "final" ? base.trim() : `${base.trim()}-${pre.trim()}`;
