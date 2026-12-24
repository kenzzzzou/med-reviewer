// The home page's one main task and its "Also waiting" list: node tools/test-home.mjs   (no installs needed)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const page = readFileSync(new URL("../public/index.html", import.meta.url), "utf8").replace(/\r\n/g, "\n");
const src = page.match(/^function homeTasks\([\s\S]*?\n\}/m);
assert.ok(src, "homeTasks not found in index.html");
/* s: {plan: counts of a live plan, due: cards due per subject, prog: unfinished exam ids, used, weak} */
function home(s) {
  const env = {
    livePlans: () => s.plan ? [{ id: "p", n: "Shifting" }] : [], planDays: () => 6, planWhen: n => `Exam in ${n} days`,
    deckCounts: () => ({ total: 10, seen: 4, ...s.plan }), deckScan: () => ({ lrn: [], rev: Array(s.plan?.r || 0).fill({ ref: ["a1"] }) }),
    srsNewLeft: () => 20, nf: String, esc: String, ic: () => "", attAt: () => 1, syncAgo: () => "", weakestExam: () => null,
    backupKeys: () => s.used ? ["medrev-best-a1"] : [], weakList: () => Array(s.weak || 0).fill({}), CONT_ALL: false,
    SUBJECTS: { a: { name: "A" }, b: { name: "B" } }, EXAMS: { a1: { subject: "a", title: "One" }, b1: { subject: "b", title: "Two" }, b2: { subject: "b", title: "Three" } },
  };
  const dc = Object.fromEntries(["a", "b"].map(k => [k, { n: 5, l: 0, r: s.due?.[k] || 0 }]));
  const prog = (s.prog || []).map(id => ({ id, att: { answers: [0, null] } }));
  const { out, rest } = new Function(...Object.keys(env), "prog", "dc", `let HOME_REST=[];${src[0]}\nconst out=homeTasks(prog,dc);return {out,rest:HOME_REST};`)(...Object.values(env), prog, dc);
  return { btn: out.hero.match(/hero-cta"[^>]*>([^<]*)/)[1], wait: [...out.wait.matchAll(/<b>([^<]*)/g)].map(m => m[1]), rest };
}
const plan = { n: 3, l: 0, r: 2 }, done = { n: 0, l: 0, r: 0 }, prog = ["a1", "b1"], used = true;
assert.deepEqual(home({ plan, due: { a: 2, b: 4 }, prog, used, weak: 1 }), { btn: "Study today's set", wait: ["Resume One", "Resume Two", "4 other cards due", "1 weak spot"], rest: prog });
assert.deepEqual(home({ plan, due: { a: 2 }, used }), { btn: "Study today's set", wait: [], rest: [] }, "cards in the plan are not listed again");
assert.deepEqual(home({ plan: done, due: { b: 1 }, prog, used }), { btn: "Study now", wait: ["Resume One", "Resume Two"], rest: prog }, "plan done for today: due cards next");
assert.deepEqual(home({ prog: [...prog, "b2"], used }), { btn: "Resume", wait: ["Resume Two", "Resume Three", "Set your exam date"], rest: ["b1", "b2"] }, "Clear all leaves the main task alone");
assert.equal(home({ prog: ["a1", "b1", "b2"], due: { a: 1 }, used }).rest.length, 3, "Clear all covers the exams behind Show all");
assert.deepEqual(home({ used }), { btn: "Learn new cards", wait: ["Set your exam date"], rest: [] });
assert.deepEqual(home({}), { btn: "Choose a subject", wait: [], rest: [] });
console.log("home page tasks: OK");
