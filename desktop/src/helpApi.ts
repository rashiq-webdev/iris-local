// The Help Center client: /api/v1/help (jarvis_server/help.py). Everything shown comes from the server's knowledge
// base; navigation buttons come from the server's verified registry only (never from model text).
import type { JarvisClient } from "./api";

export type HelpClient = Pick<JarvisClient, "request">;
export type HelpLang = "en" | "ta";
export type Detail = "simple" | "advanced";

export interface HelpHit {
  id: string; title: string; category: string; summary: string; experimental: boolean;
  language_shown: string; tamil_fallback: boolean; tamil_reviewed: boolean;
}
export interface HelpAction { action: string; params: Record<string, string>; target: { screen?: string; tab?: string }; label: string }
export interface HelpArticle {
  id: string; title: string; title_en?: string; category: string; difficulty: string; experimental: boolean;
  summary: string; body: string; steps: string[]; troubleshooting: string[]; flow_id: string | null;
  error_codes: string[]; last_verified_commit: string; language_shown: string; tamil_fallback: boolean;
  tamil_reviewed: boolean; notice?: string; nav_actions: HelpAction[]; related: HelpHit[];
}
export interface HelpCategory { id: string; label: string; label_en: string; label_ta: string; count: number }
export interface FaqItem {
  id: string; category: string; question: string; answer: string; language_shown: string; tamil_fallback: boolean;
  tamil_reviewed: boolean; experimental: boolean;
}
export interface FlowInfo { id: string; title: string; article_id: string }
export interface FlowStep { id: string; question: string; status: string; explanation: string }
export interface FlowAction { type: "navigate" | "instruction"; action?: string; params?: Record<string, string>; text?: string }
export interface FlowResult {
  flow_id: string; title: string; outcome: string; steps: FlowStep[]; next_actions: FlowAction[]; article_id: string; notes: string[];
}
export interface Preview { snapshot: Record<string, unknown>; rows: { field: string; value: string }[]; note: string }
export interface AskResult {
  mode: "offline" | "model"; answer: string | null; matched: boolean;
  articles: (Omit<HelpArticle, "related" | "nav_actions">)[]; sources: { id: string; title: string }[]; actions: HelpAction[];
}
export interface TourInfo {
  id: string; title: string; summary: string; steps: number; language_shown: string; tamil_fallback: boolean;
  tamil_reviewed: boolean; notice: string | null;
}
export interface TourStep { anchor: string | null; screen: string; tab: string | null; title: string; body: string }
export interface HelpTour {
  id: string; title: string; summary: string; article_id: string | null; language_shown: string; tamil_fallback: boolean;
  tamil_reviewed: boolean; notice?: string; steps: TourStep[];
}
export interface QuickFinding {
  flow_id: string; title: string; question: string; explanation: string; article_id: string; next_actions: FlowAction[];
}
export interface QuickResult { findings: QuickFinding[]; checked: number; inconclusive: number }
export interface SupportReport {
  text: string; digest: string; rows: { field: string; value: string }[]; error_codes: { code: string; when: string }[];
  sources_failed: string[];
}
export interface SavedReport { file: string; folder: string; digest: string }
export type FeedbackKind = "helpful" | "not_helpful" | "incorrect";

const root = "/api/v1/help";
const post = (client: HelpClient, path: string, body: object) =>
  client.request<never>(`${root}${path}`, { method: "POST", body: JSON.stringify(body) }) as Promise<never>;
const q = (params: Record<string, string | undefined>) =>
  Object.entries(params).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(v as string)}`).join("&");

export async function getCategories(client: HelpClient, lang: HelpLang) {
  return client.request<{ categories: HelpCategory[]; kb_version: string; counts: { articles: number; tamil: number } }>(
    `${root}/categories?${q({ lang })}`);
}
export async function searchHelp(client: HelpClient, query: string, lang: HelpLang, screen?: string, category?: string) {
  const reply = await client.request<{ results: HelpHit[] }>(`${root}/search?${q({ q: query, lang, screen, category })}`);
  return reply.results ?? [];
}
export function getArticle(client: HelpClient, id: string, lang: HelpLang) {
  return client.request<HelpArticle>(`${root}/article/${encodeURIComponent(id)}?${q({ lang })}`);
}
export async function getFaq(client: HelpClient, lang: HelpLang) {
  return (await client.request<{ faq: FaqItem[] }>(`${root}/faq?${q({ lang })}`)).faq ?? [];
}
export async function getFlows(client: HelpClient) {
  return (await client.request<{ flows: FlowInfo[] }>(`${root}/flows`)).flows ?? [];
}
/** Read-only check preview. Only call this from a click: it reads the PC's status fields (see the server). */
export function previewDiagnostics(client: HelpClient) {
  return post(client, "/diagnostics/preview", { confirmed: true }) as Promise<Preview>;
}
export function runFlow(client: HelpClient, flowId: string, snapshot: Record<string, unknown>) {
  return post(client, "/troubleshoot/run", { flow_id: flowId, snapshot }) as Promise<FlowResult>;
}
export function ask(client: HelpClient, question: string, lang: HelpLang, screen: string | undefined, rewrite: boolean) {
  return post(client, "/ask", { question, lang, context: { screen }, rewrite }) as Promise<AskResult>;
}
export function sendFeedback(client: HelpClient, kind: FeedbackKind, articleId: string | null, note = "", lang: HelpLang = "en") {
  return post(client, "/feedback", { kind, article_id: articleId, note, lang });
}
export async function getTours(client: HelpClient, lang: HelpLang) {
  return (await client.request<{ tours: TourInfo[] }>(`${root}/tours?${q({ lang })}`)).tours ?? [];
}
export function getTour(client: HelpClient, id: string, lang: HelpLang) {
  return client.request<HelpTour>(`${root}/tour/${encodeURIComponent(id)}?${q({ lang })}`);
}
/** Runs every guide on the values the user already previewed. Computes only; reads nothing new. */
export function quickCheck(client: HelpClient, snapshot: Record<string, unknown>) {
  return post(client, "/troubleshoot/quick", { snapshot }) as Promise<QuickResult>;
}
/** The report text for the user to read first. Only from a click; nothing is stored or sent. */
export function previewSupportReport(client: HelpClient) {
  return post(client, "/support-report", { action: "preview", confirmed: true }) as Promise<SupportReport>;
}
/** Saves exactly the previewed report (matched by digest) as a local file. Never sends it anywhere. */
export function saveSupportReport(client: HelpClient, digest: string) {
  return post(client, "/support-report", { action: "save", digest, confirmed: true }) as Promise<SavedReport>;
}
