// Check that the website's TypeScript port (website/app/hardware/recommend.ts) picks exactly what
// jarvis_core/recommend.py picks. The fixture comes from the Python code:
//
//   python scripts/website_catalog.py
//   node scripts/check_website_recommend.mjs
//
// Node 22.18+ runs the .ts file directly (type stripping). Also checks the rows of
// docs/intelligence/HARDWARE_RECOMMENDATIONS.md.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { advise, classify, communityFit, estimateGb, hardwareFromInputs, PURPOSES, recommend } from "../website/app/hardware/recommend.ts";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (path) => JSON.parse(readFileSync(join(ROOT, path), "utf8").replace(/^﻿/, ""));
const site = read("website/data/model_catalog.json");
const config = read("config/model_catalog.json");
const fixture = read("website/test-fixtures/recommend_fixture.json");
const entries = site.models;
const problems = [];
const fail = (message) => { if (problems.length < 40) problems.push(message); else problems.length++; };

if (site.version !== config.version) fail(`website catalog ${site.version} != config catalog ${config.version}: run scripts/website_catalog.py`);
if (fixture.version !== config.version) fail(`fixture ${fixture.version} != config catalog ${config.version}: run scripts/website_catalog.py`);
if (entries.length !== config.models.length) fail(`website catalog has ${entries.length} models, config has ${config.models.length}`);

for (const entry of entries) {
  for (const tokens of ["4096", "2048"]) {
    const want = fixture.estimates[entry.id]?.[tokens];
    const got = estimateGb(entry, Number(tokens));
    if (got !== want) fail(`estimate ${entry.id} @${tokens}: ts ${got}, python ${want}`);
  }
}

const KEYS = ["id", "class", "fit_class", "placement", "context_tokens", "need_gb", "reasons", "warnings"];
let picks = 0;
for (const testCase of fixture.cases) {
  const label = JSON.stringify(testCase.inputs);
  const hw = hardwareFromInputs(testCase.inputs);
  const advice = advise(entries, testCase.inputs);
  if (advice.reflexOnly !== testCase.reflex_only) fail(`${label}: reflex ts ${advice.reflexOnly}, python ${testCase.reflex_only}`);
  if (advice.gpuBudget !== testCase.budgets[0] || advice.ramBudget !== testCase.budgets[1]) {
    fail(`${label}: budgets ts ${[advice.gpuBudget, advice.ramBudget]}, python ${testCase.budgets}`);
  }
  if (testCase.inputs.storage_gb === 500) {
    // 500 GB never limits anything, so "unknown disk space" (a blank field) must give the same answer.
    const blank = advise(entries, { ...testCase.inputs, storage_gb: null });
    if (blank.reflexOnly !== advice.reflexOnly || blank.tooSmall !== advice.tooSmall
        || PURPOSES.some((p) => JSON.stringify(blank.picks[p].map((f) => f.id)) !== JSON.stringify(advice.picks[p].map((f) => f.id)))) {
      fail(`${label}: blank storage changes the advice`);
    }
  }
  for (const entry of entries) {
    const got = classify(entry, hw).class;
    if (got !== testCase.classes[entry.id]) fail(`${label} ${entry.id}: class ts ${got}, python ${testCase.classes[entry.id]}`);
  }
  for (const purpose of PURPOSES) {
    const want = testCase.picks[purpose];
    const got = recommend(entries, hw, { purpose, limit: 3, allowNoncommercial: testCase.inputs.allow_noncommercial });
    if (JSON.stringify(got.map((p) => p.id)) !== JSON.stringify(want.map((p) => p.id))) {
      fail(`${label} ${purpose}: ts ${got.map((p) => p.id)} python ${want.map((p) => p.id)}`);
      continue;
    }
    got.forEach((pick, i) => {
      for (const key of KEYS) {
        if (JSON.stringify(pick[key]) !== JSON.stringify(want[i][key])) {
          fail(`${label} ${purpose} ${pick.id}.${key}: ts ${JSON.stringify(pick[key])}, python ${JSON.stringify(want[i][key])}`);
        }
      }
      picks++;
    });
  }
}

// The published table (simulated NVIDIA PCs, 500 GB free, AVX2).
const doc = readFileSync(join(ROOT, "docs/intelligence/HARDWARE_RECOMMENDATIONS.md"), "utf8");
const names = Object.fromEntries(entries.map((e) => [e.id, e.name]));
let rows = 0;
for (const line of doc.split(/\r?\n/)) {
  const match = line.match(/^\| (\d+) GB RAM(?:, (no GPU|integrated GPU only)| \+ (\d+) GB GPU) \| (.*) \|$/);
  if (!match) continue;
  rows++;
  const [, ram, , vram, rest] = match;
  const inputs = { ram_gb: Number(ram), gpu: vram ? "nvidia" : "none", vram_gb: Number(vram || 0), storage_gb: 500, avx2: true, allow_noncommercial: false };
  const advice = advise(entries, inputs);
  const cells = rest.split(" | ");
  if (cells[0].startsWith("Reflex mode only")) {
    if (!advice.reflexOnly) fail(`doc row ${ram}/${vram ?? "-"}: doc says Reflex only, ts disagrees`);
    continue;
  }
  if (advice.reflexOnly) fail(`doc row ${ram}/${vram ?? "-"}: ts says Reflex only`);
  PURPOSES.forEach((purpose, i) => {
    const pick = advice.picks[purpose][0];
    let cell = "-";
    if (pick) {
      cell = `${names[pick.id]}, ${{ gpu: "GPU", cpu: "CPU", hybrid: "GPU+RAM" }[pick.placement]}`;
      if (pick.context_tokens === 2048) cell += " (2k context)";
      if (pick.fit_class === "slow") cell += " (slow)";
    }
    if (cell !== cells[i]) fail(`doc row ${ram}/${vram ?? "-"} ${purpose}: doc "${cells[i]}", ts "${cell}"`);
  });
}
if (rows < 10) fail(`only parsed ${rows} rows of HARDWARE_RECOMMENDATIONS.md`);

// Experimental community models: the website data matches the config file, nothing community-made is ever
// recommended, and the rough fit is sane (nothing smaller in memory and parameters is refused where a bigger one fits).
const communitySite = read("website/data/community_catalog.json");
const communityConfig = read("config/community_catalog.json");
if (communitySite.version !== communityConfig.version) fail(`website community catalog ${communitySite.version} != config ${communityConfig.version}: run scripts/website_catalog.py`);
if (communitySite.models.length !== communityConfig.models.length) fail("website community catalog has a different number of models than the config");
const communityIds = new Set(communitySite.models.map((m) => m.id));
for (const entry of communitySite.models) {
  const source = communityConfig.models.find((m) => m.id === entry.id);
  if (!source || source.ollama_tag !== entry.ollama_tag || source.download_gb !== entry.download_gb
      || source.license.name !== entry.license.name) fail(`community ${entry.id}: website data differs from the config`);
  if (!/^2026-/.test(entry.verified) || !entry.source_url.startsWith("https://")) fail(`community ${entry.id}: missing verification`);
  if (entries.some((e) => e.id === entry.id)) fail(`community ${entry.id} is also in the official catalog`);
}
let communityChecks = 0;
for (const testCase of fixture.cases) {
  const hw = hardwareFromInputs(testCase.inputs);
  const advice = advise(entries, testCase.inputs);
  for (const purpose of PURPOSES) {
    if (advice.picks[purpose].some((pick) => communityIds.has(pick.id))) fail(`a community model was recommended for ${purpose}`);
  }
  const fits = communitySite.models.map((m) => {
    const fit = communityFit(m, hw);
    return { params: m.params_b, need: fit.need_gb, ok: ["compatible", "compatible_reduced_context", "cpu_fallback", "slow", "experimental"].includes(fit.class) };
  });
  // A model that needs no more memory and has no more parameters than one that fits must fit too.
  for (const a of fits) for (const b of fits) {
    if (a.need <= b.need && a.params <= b.params && b.ok && !a.ok && testCase.inputs.storage_gb === 500) {
      fail(`${JSON.stringify(testCase.inputs)}: a ${b.need} GB / ${b.params}B community model fits but a ${a.need} GB / ${a.params}B one does not`);
    }
  }
  communityChecks += fits.length;
}

if (problems.length) {
  console.error(`FAIL: ${problems.length} mismatch(es)`);
  for (const p of problems) if (p) console.error(" -", p);
  process.exit(1);
}
console.log(`OK: catalog ${site.version}, ${entries.length} models; ${fixture.cases.length} simulated PCs, ${picks} picks and `
  + `${fixture.cases.length * entries.length} fit classes match recommend.py; ${rows} rows of HARDWARE_RECOMMENDATIONS.md match; `
  + `${communitySite.models.length} experimental models checked (${communityChecks} rough fits, none recommended).`);
