// After `next build`: every page needs its own title and description, its own address, and a place in the sitemap.
// Also: security.txt must be in the site, with a date that has not passed (a warning, so an old date never blocks an urgent fix).
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";

const out = new URL("../out/", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const site = JSON.parse(readFileSync(new URL("../brand.json", import.meta.url), "utf8")).siteUrl;
const pages = readdirSync(out, { recursive: true, withFileTypes: true })
  .filter((entry) => entry.isFile() && entry.name === "index.html")
  .map((entry) => join(entry.parentPath, entry.name))
  .filter((file) => !/[\\/](404|_not-found)[\\/]/.test(file));
const sitemap = readFileSync(join(out, "sitemap.xml"), "utf8");
const problems = [];
const seen = { title: new Map(), description: new Map() };
const one = (html, pattern) => (html.match(pattern) ?? [])[1] ?? "";

for (const file of pages) {
  const path = "/" + relative(out, file).split(sep).join("/").replace(/index\.html$/, "");
  const html = readFileSync(file, "utf8");
  const found = { title: one(html, /<title>([^<]*)/), description: one(html, /<meta name="description" content="([^"]*)/) };
  for (const [kind, text] of Object.entries(found)) {
    if (!text) problems.push(`${path}: no ${kind}`);
    if (seen[kind].has(text)) problems.push(`${path}: same ${kind} as ${seen[kind].get(text)}`);
    seen[kind].set(text, path);
  }
  if (one(html, /<link rel="canonical" href="([^"]*)/) !== site + path) problems.push(`${path}: wrong canonical address`);
  if (!sitemap.includes(`<loc>${site + path}</loc>`)) problems.push(`${path}: not in app/sitemap.ts`);
  if ((html.match(/<h1[\s>]/g) ?? []).length !== 1) problems.push(`${path}: needs exactly one h1`);
}
const listed = (sitemap.match(/<loc>/g) ?? []).length;
if (listed !== pages.length) problems.push(`the sitemap lists ${listed} pages, the site has ${pages.length}`);
if (!pages.length) problems.push("no pages were built");
const contact = readFileSync(join(out, ".well-known", "security.txt"), "utf8");
const days = (Date.parse(one(contact, /^Expires: (\S+)/m)) - Date.now()) / 86_400_000;
if (!(days > 30 && days < 365)) console.warn(`WARNING: renew Expires in public/.well-known/security.txt (${Math.floor(days)} days left; keep it under a year)`);
if (problems.length) {
  console.error("SEO check failed:\n" + problems.join("\n"));
  process.exit(1);
}
console.log(`SEO check: ${pages.length} pages, each with its own title, description and address, all in the sitemap`);
