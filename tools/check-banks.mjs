// Question-bank checks: node tools/check-banks.mjs [--write]
// Loads every public/data/*.js bank and reports
//   - broken items (answer index out of range, duplicate choices, missing rationale)
//   - "longest answer" giveaways: the key is the longest choice and at least 1.8x the median other choice
// With --write, rewrites question-review-list.md with the giveaway list.
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), "..");
const dataDir = path.join(root, "public", "data");
const ctx = vm.createContext({}); ctx.window = ctx;
const banks = [];
for (const f of fs.readdirSync(dataDir).filter(f => f.endsWith(".js")).sort()) {
  const src = fs.readFileSync(path.join(dataDir, f), "utf8");
  vm.runInContext(src, ctx, { filename: f });
  for (const m of src.matchAll(/^const ([A-Z0-9_]+_RAW)\s*=/gm)) banks.push([f, m[1]]);
}
const plain = s => String(s ?? "").replace(/<[^>]+>/g, "").replace(/\s+/g, " ").trim();
const median = a => { const s = [...a].sort((x, y) => x - y), n = s.length; return n ? (n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2) : 0; };
let problems = 0, mcq = 0;
const flagged = [];
for (const [file, name] of banks) {
  const rows = vm.runInContext(name, ctx);
  rows.forEach((r, i) => {
    const at = `${name} #${i + 1}`, o = r[2], a = r[3];
    if (!Array.isArray(o) || o.length < 2) { console.log("BROKEN", at, "needs 2+ choices"); problems++; return; }
    if (!Number.isInteger(a) || a < 0 || a >= o.length) { console.log("BROKEN", at, "answer index", a); problems++; }
    if (new Set(o.map(x => plain(x).toLowerCase())).size !== o.length) { console.log("WARN", at, "duplicate choices"); problems++; }
    if (!plain(r[4])) { console.log("WARN", at, "missing rationale"); problems++; }
    const x = r[6];
    if (x && Array.isArray(x.pics) && !x.mc) return;   // identification item: typed answer, no choices to compare
    if (o.length < 3 || !Number.isInteger(a) || !o[a]) return;
    mcq++;
    const len = o.map(s => plain(s).length), key = len[a], others = len.filter((_, k) => k !== a);
    const med = median(others);
    if (key > Math.max(...others) && key >= 1.8 * med && key - med >= 15) flagged.push({ file, name, i, key, med, q: plain(r[1]).slice(0, 110) });
  });
}
console.log(`${banks.length} banks · ${mcq} multiple-choice items · ${problems} structural warnings · ${flagged.length} longest-answer giveaways`);
if (process.argv.includes("--write")) {
  const by = new Map();
  for (const f of flagged) { if (!by.has(f.name)) by.set(f.name, []); by.get(f.name).push(f); }
  const out = [
    "# Questions to review: correct answer is conspicuously the longest option", "",
    "Test-wise students can pick these without knowing the content. Fix by lengthening/specifying the distractors or trimming the key.",
    `Generated ${new Date().toISOString().slice(0, 10)} by \`node tools/check-banks.mjs --write\` (key is the longest choice, at least 1.8× and 15+ characters longer than the median other choice).`,
    "Item numbers are 1-based positions within each bank (the `*_RAW` array in `data/`).",
    `${flagged.length} of ${mcq} multiple-choice items flagged.`, ""];
  for (const [name, list] of by) {
    out.push(`## ${name} — ${list.length} flagged (${list[0].file})`, "");
    for (const f of list) out.push(`- #${f.i + 1} (key ${f.key} chars vs median distractor ${f.med}): ${f.q}`);
    out.push("");
  }
  fs.writeFileSync(path.join(root, "question-review-list.md"), out.join("\n"));
  console.log("wrote question-review-list.md");
}
