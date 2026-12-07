// Help Center helpers: local lists (saved, recent, language), interface words in English and Tamil, and the
// navigation guard. A help button only navigates to a screen the app really has (SECTIONS); anything else is hidden.
import { SECTIONS, type Section } from "./nav";
import type { HelpAction, HelpLang } from "./helpApi";

export interface Remembered { id: string; title: string }

function read<T>(key: string, fallback: T): T {
  try {
    const value = JSON.parse(window.localStorage.getItem(key) ?? "null");
    return value ?? fallback;
  } catch {
    return fallback;
  }
}
function write(key: string, value: unknown) {
  try { window.localStorage.setItem(key, JSON.stringify(value)); } catch { /* lasts until the window closes */ }
}

export function readList(key: "help.saved" | "help.recent"): Remembered[] {
  const value = read<unknown>(key, []);
  return Array.isArray(value)
    ? value.filter((item): item is Remembered => !!item && typeof item.id === "string" && typeof item.title === "string").slice(0, 20)
    : [];
}
export function rememberRecent(item: Remembered) {
  write("help.recent", [item, ...readList("help.recent").filter((x) => x.id !== item.id)].slice(0, 6));
}
export function toggleSaved(item: Remembered): Remembered[] {
  const list = readList("help.saved");
  const next = list.some((x) => x.id === item.id) ? list.filter((x) => x.id !== item.id) : [item, ...list].slice(0, 20);
  write("help.saved", next);
  return next;
}
export function savedLang(): HelpLang { return read<string>("help.lang", "en") === "ta" ? "ta" : "en"; }
export function saveLang(lang: HelpLang) { write("help.lang", lang); }
export function savedDetail(): "simple" | "advanced" { return read<string>("help.detail", "simple") === "advanced" ? "advanced" : "simple"; }
export function saveDetail(detail: "simple" | "advanced") { write("help.detail", detail); }
export function rephraseChoice(): boolean { return read<boolean>("help.rephrase", false) === true; }
export function saveRephrase(on: boolean) { write("help.rephrase", on); }

/** The section a verified action opens, or null when this app has no such screen (then no button is shown). */
export function sectionFor(action: Pick<HelpAction, "target">): Section | null {
  const screen = action.target?.screen;
  return SECTIONS.find((item) => item.id === screen)?.id ?? null;
}

/** The new Tamil interface text (tours, support report, quick check, glossary terms) has NOT been reviewed by a native
 * speaker (docs/help/TAMIL_GLOSSARY.md). The Help screen shows a notice while this is false; do not flip it without a review. */
export const TAMIL_UI_REVIEWED = false;

/** The inner tab a verified action asks for (the view only accepts ids it really has). */
export function tabFor(action: Pick<HelpAction, "target">): string | undefined {
  const tab = action.target?.tab;
  return typeof tab === "string" ? tab : undefined;
}

export const WORDS = {
  en: {
    title: "Help Center", ask: "Ask Iris", hero: "How can we help you today?", search: "Ask a question or search help",
    categories: "Categories", all: "All articles", recent: "Recently viewed", saved: "Saved articles", none: "Nothing yet.",
    browse: "Browse", faq: "FAQ", troubleshoot: "Guided troubleshooting", simple: "Simple", advanced: "Advanced",
    save: "Save", unsaved: "Saved", helpful: "Was this helpful?", yes: "Yes", no: "No", report: "Report incorrect help",
    offline: "Offline: help works without internet or an AI model", related: "Related", steps: "Steps",
    notReviewed: "The Tamil text has not been reviewed by a native speaker yet.", noTamil: "No Tamil version yet; showing English.",
    experimental: "Experimental", back: "Back", noResults: "No help article matches. Try other words.",
    runCheck: "Read PC status (read-only)", shareNothing: "Nothing is shared or sent. Preview first.",
    useValues: "Run the checks with these values", cancel: "Cancel", thanks: "Thank you. Saved on this PC only.",
    send: "Send", note: "What is wrong or missing?", noFlowYet: "Choose a guide.",
    panelTitle: "Iris Help", askPlaceholder: "Ask Iris for help", minimize: "Minimize", close: "Close", onScreen: "You are on",
    sources: "Based on", openArticle: "Open article", openCenter: "Browse Help Center",
    offlineBadge: "Works offline: showing help articles", modelBadge: "Rephrased by the local model on this PC",
    rephrase: "Rephrase with the local model", noMatch: "I could not find a help article for that. Try other words or browse the Help Center.",
    tours: "Guided tours", tourStart: "Start", tourResume: "Resume", tourStep: "Step {n} of {total}", tourNext: "Next",
    tourBack: "Back", tourDone: "Done", tourSkip: "Skip tour", tourPause: "Pause", tourLabel: "Guided tour",
    tourMissing: "This part of the screen is not visible right now. You can still continue.", tourNone: "No tours available.",
    tourIntro: "Short walk-throughs that point at real buttons in this app. You can skip or pause at any time.",
    support: "Support report", supportIntro: "Make a file with your PC status and recent error codes to attach to a support request. It is never sent for you.",
    supportPreview: "Preview report", supportSave: "Save report file", supportSaved: "Saved as {file} in {folder}. It was not sent anywhere. Attach it yourself if you want help.",
    supportChanged: "Review the report again before saving.", supportShown: "This is exactly what will be saved:",
    quickCheck: "Run quick check", quickIntro: "Reads this PC's status (read-only). You see the values first.", quickRun: "Check with these values",
    quickNone: "No problems found.", quickProblems: "Possible problems", quickUnsure: "{n} checks could not tell (not enough information).",
    uiNotReviewed: "The Tamil interface text has not been reviewed by a native speaker yet.",
  },
  ta: {
    title: "உதவி மையம்", ask: "Iris-இடம் கேளுங்கள்", hero: "இன்று உங்களுக்கு எப்படி உதவலாம்?", search: "கேள்வி கேளுங்கள் அல்லது உதவியில் தேடுங்கள்",
    categories: "வகைகள்", all: "அனைத்து கட்டுரைகள்", recent: "சமீபத்தில் பார்த்தவை", saved: "சேமித்த கட்டுரைகள்", none: "இன்னும் இல்லை.",
    browse: "உலாவு", faq: "அடிக்கடி கேட்கப்படும் கேள்விகள்", troubleshoot: "வழிகாட்டும் சிக்கல் தீர்வு", simple: "எளிய", advanced: "விரிவான",
    save: "சேமி", unsaved: "சேமித்தது", helpful: "இது உதவியதா?", yes: "ஆம்", no: "இல்லை", report: "தவறான உதவியைத் தெரிவிக்கவும்",
    offline: "ஆஃப்லைன்: இணையம் அல்லது AI மாடல் இல்லாமலும் உதவி வேலை செய்யும்", related: "தொடர்புடையவை", steps: "படிகள்",
    notReviewed: "தமிழ் உரையை இன்னும் தாய்மொழிப் பேச்சாளர் சரிபார்க்கவில்லை.", noTamil: "தமிழ் பதிப்பு இன்னும் இல்லை; ஆங்கிலம் காட்டப்படுகிறது.",
    experimental: "சோதனை", back: "பின்", noResults: "பொருந்தும் கட்டுரை இல்லை. வேறு சொற்களை முயலுங்கள்.",
    runCheck: "PC நிலையைப் படி (படிக்க மட்டும்)", shareNothing: "எதுவும் பகிரப்படாது. முதலில் முன்னோட்டம்.",
    useValues: "இந்த மதிப்புகளுடன் சோதனைகளை இயக்கு", cancel: "ரத்து", thanks: "நன்றி. இந்த PC-யில் மட்டும் சேமிக்கப்பட்டது.",
    send: "அனுப்பு", note: "என்ன தவறு அல்லது விடுபட்டது?", noFlowYet: "ஒரு வழிகாட்டியைத் தேர்ந்தெடுக்கவும்.",
    panelTitle: "Iris உதவி", askPlaceholder: "Iris-இடம் உதவி கேளுங்கள்", minimize: "சிறிதாக்கு", close: "மூடு", onScreen: "நீங்கள் இருப்பது",
    sources: "ஆதாரம்", openArticle: "கட்டுரையைத் திற", openCenter: "உதவி மையத்தை உலாவு",
    offlineBadge: "ஆஃப்லைனில் வேலை செய்யும்: உதவிக் கட்டுரைகள் காட்டப்படுகின்றன", modelBadge: "இந்த PC-யில் உள்ள மாடலால் மாற்றி எழுதப்பட்டது",
    rephrase: "உள்ளூர் மாடலால் மாற்றி எழுது", noMatch: "அதற்கான உதவிக் கட்டுரை கிடைக்கவில்லை. வேறு சொற்களை முயலுங்கள் அல்லது உதவி மையத்தை உலாவுங்கள்.",
    tours: "வழிகாட்டும் சுற்றுலாக்கள்", tourStart: "தொடங்கு", tourResume: "தொடரவும்", tourStep: "படி {n} / {total}", tourNext: "அடுத்து",
    tourBack: "பின்", tourDone: "முடிந்தது", tourSkip: "சுற்றுலாவைத் தவிர்", tourPause: "இடைநிறுத்து", tourLabel: "வழிகாட்டும் சுற்றுலா",
    tourMissing: "திரையின் இந்தப் பகுதி இப்போது தெரியவில்லை. நீங்கள் தொடரலாம்.", tourNone: "சுற்றுலாக்கள் இல்லை.",
    tourIntro: "இந்தச் செயலியில் உள்ள உண்மையான பொத்தான்களைக் காட்டும் சிறு வழிகாட்டிகள். எப்போது வேண்டுமானாலும் தவிர்க்கலாம் அல்லது இடைநிறுத்தலாம்.",
    support: "ஆதரவு அறிக்கை", supportIntro: "ஆதரவுக் கோரிக்கையுடன் இணைக்க, உங்கள் PC நிலை மற்றும் சமீபத்திய பிழைக் குறியீடுகளுடன் ஒரு கோப்பை உருவாக்கவும். அது தானாக அனுப்பப்படாது.",
    supportPreview: "அறிக்கையை முன்னோட்டமிடு", supportSave: "அறிக்கைக் கோப்பைச் சேமி", supportSaved: "{folder} இல் {file} ஆகச் சேமிக்கப்பட்டது. எங்கும் அனுப்பப்படவில்லை. உதவி வேண்டுமெனில் நீங்களே இணைக்கவும்.",
    supportChanged: "சேமிக்கும் முன் அறிக்கையை மீண்டும் பாருங்கள்.", supportShown: "சேமிக்கப்படப்போவது சரியாக இதுதான்:",
    quickCheck: "விரைவுச் சோதனையை இயக்கு", quickIntro: "இந்த PC-யின் நிலையைப் படிக்கும் (படிக்க மட்டும்). முதலில் மதிப்புகளைப் பார்ப்பீர்கள்.", quickRun: "இந்த மதிப்புகளுடன் சோதி",
    quickNone: "சிக்கல் எதுவும் இல்லை.", quickProblems: "சாத்தியமான சிக்கல்கள்", quickUnsure: "{n} சோதனைகளால் உறுதியாகச் சொல்ல முடியவில்லை (போதிய தகவல் இல்லை).",
    uiNotReviewed: "தமிழ் இடைமுக உரையை இன்னும் தாய்மொழிப் பேச்சாளர் சரிபார்க்கவில்லை.",
  },
} as const;
export type Words = Record<keyof typeof WORDS.en, string>;
export const fill = (text: string, values: Record<string, string | number>) =>
  text.replace(/\{(\w+)\}/g, (all, key: string) => (key in values ? String(values[key]) : all));

/** Opens (or closes) the floating Help panel, exactly like pressing Ctrl+/. */
export function toggleHelpPanel() {
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "/", ctrlKey: true }));
}
