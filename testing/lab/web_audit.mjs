// Automated checks of the public website at phone and desktop width (system Edge via playwright-core, no download).
// Usage: node web_audit.mjs https://openiris.vercel.app/ > out.json
import { chromium } from "playwright-core";
const base = process.argv[2] ?? "https://openiris.vercel.app/";
const browser = await chromium.launch({ channel: "msedge", headless: true });
const report = { base, when: "run-time", pages: [] };
const seen = new Set(); const queue = [base];
while (queue.length && seen.size < 15) {
  const url = queue.shift(); if (seen.has(url)) continue; seen.add(url);
  for (const [name, vp] of [["phone", { width: 390, height: 844 }], ["desktop", { width: 1366, height: 800 }]]) {
    const ctx = await browser.newContext({ viewport: vp }); const page = await ctx.newPage();
    const errors = []; page.on("console", (m) => m.type() === "error" && errors.push(m.text().slice(0, 160)));
    page.on("pageerror", (e) => errors.push(String(e).slice(0, 160)));
    const resp = await page.goto(url, { waitUntil: "networkidle", timeout: 45000 }).catch((e) => ({ status: () => 0, err: String(e) }));
    const info = await page.evaluate(() => {
      const imgs = [...document.images]; const links = [...document.querySelectorAll("a[href]")].map((a) => a.href);
      const h = [...document.querySelectorAll("h1,h2,h3")].map((e) => e.tagName);
      const small = [...document.querySelectorAll("a,button")].filter((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && (r.width < 44 || r.height < 24); }).length;
      return { title: document.title, h1: document.querySelector("h1")?.innerText?.slice(0, 100) ?? null, lang: document.documentElement.lang,
        overflowX: document.documentElement.scrollWidth > window.innerWidth + 1, imgNoAlt: imgs.filter((i) => !i.alt).length,
        h1Count: h.filter((x) => x === "H1").length, headingJumps: h.some((x, i) => i && +x[1] - +h[i - 1][1] > 1),
        hasMain: !!document.querySelector("main"), smallTargets: small, links };
    }).catch(() => ({}));
    if (name === "phone") for (const l of info.links ?? []) { try { const u = new URL(l); if (u.origin === new URL(base).origin && !u.hash && !seen.has(u.href)) queue.push(u.href); } catch {} }
    delete info.links;
    report.pages.push({ url, viewport: name, status: resp.status?.() ?? 0, errors, ...info });
    await ctx.close();
  }
}
await browser.close();
console.log(JSON.stringify(report, null, 1));
