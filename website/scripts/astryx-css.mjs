// Writes app/astryx.generated.css: only the Astryx styles this site uses. (The full file is 335 KB, on every page.)
//
//   node scripts/astryx-css.mjs     runs before `next build` and `next dev`; run it again after adding an Astryx component in dev
//
// It reads which @astryxdesign/core components app/ imports, follows their own imports, and keeps each rule whose class names
// appear in that code. Astryx's class names are fixed strings, so a kept component never misses a rule.
import { existsSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import postcss from "postcss";

const site = fileURLToPath(new URL("../", import.meta.url));
const core = join(site, "node_modules/@astryxdesign/core");
const problems = [];

const queue = [];
const sources = readdirSync(join(site, "app"), { recursive: true }).map((file) => join(site, "app", file));
for (const file of [...sources, join(site, "mdx-components.tsx")].filter((name) => /\.([cm]?[jt]sx?|mdx|css)$/.test(name) && !name.endsWith("astryx.generated.css"))) {
  const code = readFileSync(file, "utf8");
  const found = [...code.matchAll(/\b(?:from|import)\s*\(?\s*(["'])@astryxdesign\/core\/([\w/]+)\1/g)];
  // Anything else would leave a component on the page without its styles, so stop instead.
  if (code.split("@astryxdesign/core").length - 1 !== found.length) {
    problems.push(`${file}: import Astryx only as "@astryxdesign/core/Name", so its styles can be found`);
  }
  for (const [, , name] of found) {
    const entry = join(core, "dist", name, "index.js");
    if (existsSync(entry)) queue.push(entry);
    else problems.push(`${file}: @astryxdesign/core/${name} has no dist/${name}/index.js`);
  }
}

const seen = new Set();
const words = new Set();
const tokens = new Set(); // design tokens named outside the theme folder, which lists every token there is
while (queue.length) {
  const file = queue.pop();
  if (seen.has(file)) continue;
  seen.add(file);
  const code = readFileSync(file, "utf8");
  for (const [word] of code.matchAll(/[\w-]+/g)) {
    words.add(word);
    if (word.startsWith("--") && !/[\\/]theme[\\/]/.test(file)) tokens.add(word);
  }
  for (const [, path] of code.matchAll(/(?:from\s*|import\s*\(?\s*)["'](\.[^"']+\.js)["']/g)) {
    const next = resolve(dirname(file), path);
    if (existsSync(next)) queue.push(next);
    else problems.push(`${file}: can't find ${path}`);
  }
}
if (!seen.size) problems.push("no Astryx component is used; remove this step");

const sheet = postcss.parse(readFileSync(join(core, "dist/astryx.css"), "utf8"));
// `:root, .x123` declares the design tokens: the :root part is always needed.
const used = (selector) => (selector.match(/\.x[\w-]+/g) ?? []).every((name) => words.has(name.slice(1)));
sheet.walkRules((rule) => {
  if (rule.parent.type === "atrule" && /keyframes$/.test(rule.parent.name)) return;
  const kept = rule.selectors.filter(used);
  if (kept.length) rule.selectors = kept;
  else rule.remove();
});
const text = () => sheet.toString();
let body = text();
sheet.walkAtRules(/^(keyframes|property)$/, (rule) => {
  if (body.split(rule.params.trim()).length < 3) rule.remove();
});
// Tokens nothing asks for (charts, code colors of unused components...). One token can use another, so repeat until none goes.
const own = readFileSync(join(site, "app/globals.css"), "utf8");
for (let before = ""; before !== body;) {
  before = body;
  const asked = new Set([...(body + own).matchAll(/var\(\s*(--[\w-]+)/g)].map((found) => found[1]));
  sheet.walkRules(/:root/, (rule) => rule.walkDecls(/^--(?!_|x-)/, (token) => {
    if (!asked.has(token.prop) && !tokens.has(token.prop)) token.remove();
  }));
  body = text();
}
sheet.walkComments((comment) => comment.remove());
for (let again = true; again;) {
  again = false;
  sheet.walkAtRules((rule) => { if (rule.nodes?.length === 0) { rule.remove(); again = true; } });
}
if (problems.length) {
  console.error("Astryx styles failed:\n" + problems.join("\n"));
  process.exit(1);
}
body = "/* Made by scripts/astryx-css.mjs from @astryxdesign/core (MIT, Copyright (c) Meta Platforms, Inc. and affiliates). Don't edit. */\n" + text();
writeFileSync(join(site, "app/astryx.generated.css"), body);
console.log(`Astryx styles: ${Math.round(body.length / 1000)} KB, from ${seen.size} files`);
