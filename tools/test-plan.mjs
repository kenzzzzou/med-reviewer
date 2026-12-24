// Exam plan, weak spots and guessed reviews: node tools/test-plan.mjs
// Runs the site's own functions, taken by name from public/index.html, over a made-up plan with a fake clock.
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";

const html = readFileSync(new URL("../public/index.html", import.meta.url), "utf8").replace(/\r\n/g, "\n");
const grab = name => {
  const m = html.match(new RegExp(`^(?:function ${name}\\(.*\\{(?:.*\\}|[\\s\\S]*?\\n\\})|const ${name}=.*)(?=[ \\t]*(?:/\\*.*)?$)`, "m"));
  assert(m, name + " not found in index.html"); return m[0];
};
const NAMES = ["qHash", "weakKey", "SRS_P", "DAYMS", "srsDayStart", "srsDayAt", "srsDayEnd", "cardKeyOf", "srsFind", "srsSet", "srsSchedule",
  "fitExam", "srsFromExam", "planDays", "planReserve", "examRank", "planToday", "noteAnswer"];
let now = 0, plan = null, srs = {};
class Clock extends Date { constructor(...a) { a.length ? super(...a) : super(now); } static now() { return now; } }
const load = src => new Function("Date", "livePlans", "getSrs", "lsSet", "SRSK", "EXAMS", "isScratch", src + `;return {${NAMES}}`)(
  Clock, () => plan ? [plan] : [], id => srs[id] || {}, (id, v) => { srs[id] = v; }, id => id, { a: {} }, () => false);
const src = NAMES.map(grab).join("\n"), F = load(src);
const oldRule = load(src.replace("if(last<3||", "if(last<1||"));
assert.notEqual(src, src.replace("if(last<3||", "if(last<1||"));

const T0 = new Date("2027-02-01T19:00:00").getTime();
/* study every evening, everything right: → new and review cards per day */
function sim(f, counts, days, { r, from = 0 } = {}) {
  const e = new Date(f.srsDayAt(T0, days)), pad = n => String(n).padStart(2, "0");
  const ex = Object.keys(counts);
  plan = { id: "x", ex, d: `${e.getFullYear()}-${pad(e.getMonth() + 1)}-${pad(e.getDate())}`, r: r ?? f.planReserve({}, days) };
  const cards = ex.flatMap(id => Array.from({ length: counts[id] }, (_, i) => ({ ref: [id, i, "h" + i], c: null })));
  const nw = [], rev = [];
  for (let d = from; d < days; d++) {
    now = f.srsDayAt(T0, d) + 15 * 36e5; nw[d] = rev[d] = 0;
    for (const x of cards) if (x.c && x.c.d < f.srsDayEnd(now)) { x.c = f.fitExam(x.ref, x.c, f.srsSchedule(x.c, 3, now), now); rev[d]++; }
    const un = cards.filter(x => !x.c).sort((a, b) => f.examRank(a.ref[0]) - f.examRank(b.ref[0]));
    for (const x of un.slice(0, f.planToday(plan, un, now).goal)) { x.c = f.srsSchedule(f.srsSchedule(null, 3, now), 3, now); nw[d]++; }
  }
  const unseen = id => cards.filter(x => x.ref[0] === id && !x.c).length;
  plan = null;
  return { nw, rev, unseen };
}
const show = (t, s) => console.log(t + ":", s.nw.map((n, i) => n + "+" + s.rev[i]).join(" "));

const before = sim(oldRule, { "a-hy": 280 }, 14, { r: 0 }), after = sim(F, { "a-hy": 280 }, 14);
show("280 questions, 14 days, before (new+review)", before); show("280 questions, 14 days, after", after);
assert(after.rev[13] < before.rev[13] / 1.8, "the day before the exam has far fewer reviews");
assert.equal(after.unseen("a-hy"), 0);
assert.deepEqual(after.nw.slice(-2), [0, 0], "no new cards in the last 2 days");

const both = sim(F, { "a-hy": 140, "a-once": 300 }, 14); show("140 repeated + 300 asked once, 14 days", both);
assert.equal(both.unseen("a-hy"), 0);
assert(Math.max(...both.nw.slice(-4)) <= 60 && both.nw[13] === 0, "Exam 2 doesn't flood the last days");
const early = sim(F, { "a-hy": 2, "a-once": 300 }, 14); show("2 repeated + 300 asked once, 14 days", early);
assert(Math.max(...early.nw) <= 30, "Exam 2 stays evenly spread once Exam 1 is done");
assert.deepEqual(early.nw.slice(-2), [0, 0]);
assert.equal(early.unseen("a-once"), 0, "Exam 2 is finished too when there is time");
const lateTwo = sim(F, { "a-hy": 2, "a-once": 300 }, 14, { from: 9 }); show("same, started 5 days before", { nw: lateTwo.nw.slice(9), rev: lateTwo.rev.slice(9) });
assert(Math.max(...lateTwo.nw.slice(9)) <= Math.ceil(300 / 3), "a late start doesn't pile Exam 2 into one day");
assert.equal(sim(F, { "a-once": 100 }, 14).unseen("a-once"), 0, "a plan with only Exam 2 gets through all of it");

const late = sim(F, { "a-hy": 90 }, 14, { from: 12 }); show("nothing done until 2 days before", { nw: late.nw.slice(12), rev: late.rev.slice(12) });
assert.equal(late.unseen("a-hy"), 0, "falling behind still shows every must-do question");

const q = { _r: ["a", 1, "h"], t: "LOTS" }, D = 864e5, weak = {}, at = (t, ok) => { now = t; F.noteAnswer(weak, {}, q, ok); return Object.keys(weak).length; };
at(T0, false); assert.equal(at(T0 + 6e4, true), 1); assert.equal(at(T0 + 12e4, true), 1, "twice on one day is not mastered");
assert.equal(at(T0 + D, true), 0, "right on a second day clears it");
at(T0, false); at(T0 + 6e4, true); at(T0 + D, false); assert.equal(at(T0 + 2 * D, true), 1, "a miss starts over");
weak["a|1|h"] = { r: q._r, m: 1, s: 1, u: T0 };   /* saved before the day was stored */
assert.equal(at(T0 + 6e4, true), 1); assert.equal(at(T0 + D, true), 0);

const guess = c => { now = T0; srs = { a: { "1|h": c } }; F.srsFromExam([{ ...q, a: 0 }], [0], [true]); return srs.a["1|h"]; };
const due = { s: 2, i: 20, e: 2.5, st: 0, l: 0, r: 5 }, g = guess({ ...due, d: T0 - 1000 });
assert.equal(g.i, 10); assert.equal(g.d, F.srsDayAt(T0, 10)); assert.equal(g.l, 0);
assert.equal(guess({ ...due, d: T0 + 3 * D }).d, T0 + 3 * D, "never later than it was due");
assert.equal(guess({ ...due, i: 1, d: T0 - 1000 }).i, 1);
console.log("all checks passed");
