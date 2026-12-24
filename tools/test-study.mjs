// Typed-answer marking and offline fallback: node tools/test-study.mjs   (no installs needed)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = f => readFileSync(new URL("../public/" + f, import.meta.url), "utf8").replace(/\r\n/g, "\n");
const page = read("index.html");
/* a top-level const (one line) or function (up to its closing brace in column 1, or one line) from index.html, by name */
function src(name) {
  const m = page.match(new RegExp(`^(?:const ${name}=.*|function ${name}\\(.*(?:\\n[ \\t].*)*(?:\\n\\})?)$`, "m"));
  assert.ok(m, name + " not found in index.html");
  return m[0];
}

/* typed answers */
const idGrade = new Function(["idNorm", "lev", "idSquash", "ID_NUM", "idNums", "idDist", "idVariants", "idTol", "idBestWin", "idGrade"].map(src).join("\n") + "\nreturn idGrade;")();
const q = (key, acc = [], wrong = [], rej = []) => ({ o: [key, ...wrong], a: 0, acc, rej });
const nuclei = q("4", ["four", "4 nuclei", "four nuclei"], ["2", "1", "8"]);
const size = q("2–5 µm", ["2 5"], ["10–20 µm"]), many = q("100,000", [], ["10,000"]);
const cyst = q("Mature cyst", ["cyst", "cystic stage"], ["Trophozoite"]);
const parts = { o: ["Taenia, 4 suckers"], a: 0, parts: [{ acc: ["taenia"], rej: [] }, { acc: ["4 suckers"], rej: [] }] };
for (const [item, text, want] of [
  [nuclei, "4", true], [nuclei, "Four nuclei", true], [nuclei, "4 nucli", true], [nuclei, "8 nuclei", false], [nuclei, "nuclei", false], [q("2 weeks", ["two weeks"]), "ten weeks", false],
  [size, "2-5 um", true], [size, "2 to 5", false], [size, "25", false], [q("2.4%"), "2.4", true], [q("2.4%"), "24", false],
  [many, "100000", true], [many, "100 000", true], [many, "100,000", true], [many, "10000", false],
  [q("Figure-of-eight"), "figure of eigth", true], [q("Bone marrow"), "one marrow", true],
  [cyst, "cystic stage", true], [cyst, "c stage", true], [cyst, "stage", false],
  [parts, "tenia 4 suckers", true], [parts, "taenia 2 suckers", false],
]) assert.equal(idGrade(item, text).ok, want, `"${text}" for "${item.o[0]}"`);
console.log("typed answers: OK");

/* sw.js: a new page whose question files can't be downloaded uses the older saved ones */
const O = "https://site.test", on = {}, saved = new Map();
const key = r => new URL(typeof r === "string" ? r : r.url, O + "/").href;
const cache = {
  match: async r => saved.get(key(r))?.clone(), put: async (r, x) => { saved.set(key(r), x); },
  keys: async () => [...saved.keys()].map(url => ({ url })), delete: async r => saved.delete(key(r)),
};
let net;
new Function("self", "caches", "fetch", "location", read("sw.js"))(
  { addEventListener: (t, f) => { on[t] = f; } }, { open: async () => cache, match: cache.match }, async r => net(r), { origin: O });
const get = async u => {
  let p; on.fetch({ request: { url: O + u, method: "GET" }, respondWith: x => { p = x; }, waitUntil() {} });
  const r = await p; await new Promise(z => setTimeout(z, 5)); return r.status + " " + await r.text();
};
const offline = () => { throw new TypeError("offline"); }, broken = () => new Response("oops", { status: 500 });
saved.set(O + "/data/ane.js?v=1", new Response("v1")); saved.set(O + "/data/ane.js?v=2", new Response("v2"));
saved.set(O + "/data/para.js?v=9", new Response("other file"));
for (net of [offline, broken]) {
  assert.equal(await get("/data/ane.js?v=3"), "200 v2", "newest saved copy");
  assert.equal(saved.size, 3, "a failure changes nothing that was saved");
}
net = offline;
await assert.rejects(get("/data/epi.js?v=1"), /offline/, "nothing saved: the failure still shows");
net = () => new Response("v3");
assert.equal(await get("/data/ane.js?v=3"), "200 v3", "online: the new version");
assert.deepEqual([...saved.keys()].filter(k => /ane/.test(k)), [O + "/data/ane.js?v=3"], "older copies go once the new one is saved");
net = offline;
assert.equal(await get("/data/ane.js?v=3"), "200 v3", "exact version first");
console.log("offline question files: OK");
