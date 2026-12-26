// Keeps the site working under vercel.json's strict `script-src 'self'`, which blocks every inline script.
//
//   node scripts/csp.mjs                      after `next build`: moves the inline scripts Next writes into files, then checks
//   node scripts/csp.mjs https://openiris.in  after a deploy: checks the headers and pages that are really served
//
// Why files and not hashes in vercel.json: Next puts a random build id in these scripts, so their hashes change with every
// build, and Vercel reads vercel.json before it runs the build. A hash written by the build would never reach the header.
import { createHash } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const out = fileURLToPath(new URL("../out/", import.meta.url));
const FOLDER = "/_next/static/inline/";
const SCRIPT = /<script\b((?:[^>"']|"[^"]*"|'[^']*')*)>([\s\S]*?)<\/script\s*>/gi;
// Neighbouring inline scripts without attributes (the page data) run in order, so they can share one file.
const RUN = /<script>[\s\S]*?<\/script>(?:<script>[\s\S]*?<\/script>)*/g;
const problems = [];

// Structured data (JSON-LD) is data, not code: browsers don't run it and the policy doesn't touch it.
const isData = (attributes) => /\btype=["']?application\/(ld\+)?json\b/i.test(attributes);
const hasSrc = (attributes) => /\ssrc=/i.test(attributes);

function toFile(code) {
  const name = `${createHash("sha256").update(code).digest("hex").slice(0, 20)}.js`;
  writeFileSync(join(out, FOLDER, name), code);
  return FOLDER + name;
}

function moveScripts(html) {
  // Plain <script src> in the same place, never async or defer: Next needs the page data in order, before the page is done.
  return html
    .replace(RUN, (run) => `<script src="${toFile([...run.matchAll(SCRIPT)].map((found) => found[2]).join(";\n"))}"></script>`)
    .replace(SCRIPT, (whole, attributes, code) =>
      hasSrc(attributes) || isData(attributes) ? whole : `<script${attributes} src="${toFile(code)}"></script>`);
}

function checkPolicy(where, policy) {
  const scripts = (policy ?? "").split(";").map((part) => part.trim()).find((part) => part.startsWith("script-src "));
  if (scripts !== "script-src 'self'") problems.push(`${where}: expected script-src 'self', found ${scripts ?? "no script-src"}`);
}

function checkPage(where, html) {
  for (const [, attributes, code] of html.matchAll(SCRIPT)) {
    if (!hasSrc(attributes) && !isData(attributes)) problems.push(`${where}: inline script would be blocked: ${code.slice(0, 80)}`);
    const src = (attributes.match(/\ssrc="([^"]*)"/i) ?? [])[1];
    if (src && !/^\/(?!\/)/.test(src)) problems.push(`${where}: script from another site would be blocked: ${src}`);
  }
  const markup = html.replace(SCRIPT, "");
  if (/<[a-z][^>]*\son[a-z]+\s*=/i.test(markup)) problems.push(`${where}: an on...= attribute would be blocked`);
  if (/\b(href|src|action)=["']?\s*javascript:/i.test(markup)) problems.push(`${where}: a javascript: link would be blocked`);
}

async function checkSite(site) {
  const sitemap = await (await fetch(`${site}/sitemap.xml`)).text();
  const paths = [...sitemap.matchAll(/<loc>([^<]*)<\/loc>/g)].map(([, address]) => new URL(address).pathname);
  if (!paths.length) problems.push("the sitemap lists no pages");
  for (const path of [...paths, "/no-such-page/"]) {
    const answer = await fetch(site + path);
    if (answer.status !== (path === "/no-such-page/" ? 404 : 200)) problems.push(`${path}: answered ${answer.status}`);
    checkPolicy(path, answer.headers.get("content-security-policy"));
    const html = await answer.text();
    checkPage(path, html);
    for (const [, src] of html.matchAll(/<script\b[^>]*\ssrc="(\/[^"]*)"/g)) {
      const script = await fetch(site + src);
      if (!script.ok || !/javascript/.test(script.headers.get("content-type") ?? "")) problems.push(`${path}: ${src} answered ${script.status}`);
    }
    // The page data Next loads when a link is clicked. (An export built on Windows gets these names wrong; Vercel builds on Linux.)
    const data = `${path}__next${path.replace(/\/$/, "").replaceAll("/", ".")}.__PAGE__.txt`;
    if (answer.ok && !(await fetch(site + data)).ok) problems.push(`${path}: ${data} is missing`);
  }
  const contact = await fetch(`${site}/.well-known/security.txt`);
  if (!contact.ok || !/^Contact: https:/m.test(await contact.text())) problems.push("/.well-known/security.txt is missing");
  return paths.length + 1;
}

function buildSite() {
  mkdirSync(join(out, FOLDER), { recursive: true });
  const files = readdirSync(out, { recursive: true }).filter((file) => file.endsWith(".html"));
  if (!files.length) problems.push("no pages were built");
  for (const file of files) {
    const html = moveScripts(readFileSync(join(out, file), "utf8"));
    writeFileSync(join(out, file), html);
    checkPage(file, html);
  }
  const config = JSON.parse(readFileSync(new URL("../vercel.json", import.meta.url), "utf8"));
  const policies = config.headers.flatMap((rule) => rule.headers).filter((header) => header.key === "Content-Security-Policy");
  if (policies.length !== 1) problems.push("vercel.json needs exactly one Content-Security-Policy");
  for (const { value } of policies) checkPolicy("vercel.json", value);
  return files.length;
}

const site = process.argv[2]?.replace(/\/$/, "");
const count = site ? await checkSite(site) : buildSite();
if (problems.length) {
  console.error("Script policy check failed:\n" + problems.join("\n"));
  process.exit(1);
}
console.log(`Script policy check: ${count} pages${site ? ` on ${site}` : ""}, no inline scripts, script-src 'self'`);
