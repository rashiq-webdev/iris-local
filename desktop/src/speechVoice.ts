/**
 * The browser voice to speak with. In strict local-only mode only a voice that runs on this machine
 * (`localService`) may speak: some WebView2 / Chrome voices ("Online (Natural)", "Google ...") synthesize in the
 * cloud, and the text of the reply would leave the PC. With no local voice Jarvis stays silent (the reply is on
 * screen). Outside strict mode nothing changes: null means "let the browser choose".
 */
export type VoiceLike = { lang: string; localService: boolean };

export function pickVoice<T extends VoiceLike>(voices: T[], lang: string, strict: boolean): { voice: T | null; allowed: boolean } {
  if (!strict) return { voice: null, allowed: true };
  const local = voices.filter((voice) => voice.localService);
  const prefix = lang.split("-")[0].toLowerCase();
  const match = local.find((voice) => voice.lang.toLowerCase() === lang.toLowerCase())
    ?? local.find((voice) => voice.lang.toLowerCase().startsWith(prefix));
  return match ? { voice: match, allowed: true } : { voice: null, allowed: false };
}
