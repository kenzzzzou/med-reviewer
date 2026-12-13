/* Med Reviewer Hub — progress sync API (Cloudflare Worker + D1).
 *
 * POST /api/sync  JSON {user, dev, since, push?:[{k, v}]}
 *   user  : SHA-256 hex of the person's sync code (the code itself never leaves the browser)
 *   dev   : random id of the sending device, so a device never re-downloads its own writes
 *   since : server time (ms) of the caller's last pull; rows changed after it are returned
 *   push  : changed localStorage entries; v === null means "deleted on that device"
 *   base  : server time up to which the caller has pulled; a pushed key someone else changed after it is not written
 * Response {now, pull:[{k, v, t}], refused:[k]}   refused = keys not written because a newer copy is on the server
 *
 * Other actions (same endpoint, body.action):
 *   "claim"     first device creates a code → 409 if that code is already in use
 *   "check"     another device joins → {exists} so a mistyped code is caught
 *   "snap-save" {data} once a day: a full copy of the progress (first copy of the day wins)
 *   "snap-list" → {snaps:[{day, t, size}]} (last 14 days kept)
 *   "snap-get"  {day} → {day, data}
 *   check/claim: wrong codes are limited per network per day (CHECK_MISSES) so sync codes can't be found by guessing.
 *
 * POST /api/ask  JSON {user, ctx, msgs:[{r:"u"|"a", t}]}  → {text, model, backup}
 *   "Ask about this question": an AI tutor that already has the question, the choices,
 *   your answer and the rationalization (ctx). Free: Google Gemini Flash (free tier) first,
 *   then Cloudflare Workers AI (free daily allowance) as a backup when Gemini is busy or out.
 *   Open to every visitor of the site, with limits so nobody can use up the free quota:
 *     per device ASK_DAILY (default 50/day) · per network/IP ASK_IP_DAILY (default 200/day) ·
 *     the owner (sync code = optional secret ASK_CODE) ASK_OWNER_DAILY (default 300/day, no IP limit) ·
 *     the Workers AI backup ASK_BACKUP_DAILY for the whole site (default 60/day ≈ the free 10,000 neurons).
 *   Only requests from the site itself are accepted (Origin check). IPs are stored only as salted hashes.
 *   Secrets (Cloudflare → Worker → Settings → Variables and Secrets): GEMINI_API_KEY, optional ASK_CODE.
 *
 * One row per (user, key). Writes are last-writer-wins per key; the browser merges
 * best scores / history / weak spots / stats before pushing, so nothing is lost.
 */

const KEY_RE = /^medrev-(?!sync-)[A-Za-z0-9_-]{1,100}$/;
const USER_RE = /^[0-9a-f]{64}$/;
const MAX_BODY = 2_000_000;       // bytes per request
const MAX_ITEMS = 400;            // entries per push
const MAX_VALUE = 300_000;        // chars per entry
const ROWS_PER_INSERT = 10;       // 5 params per row -> 50 bound params (D1 allows 100)
const BYTES_PER_INSERT = 80_000;  // keep each statement's data well under D1's ~100 KB statement size

const SNAP_DAYS = 14;
const MAX_SNAP = 1_800_000;       // chars per daily copy (D1 rows max out at 2 MB)

/* Only a plain flag is shared between requests. A promise must never be shared: if the request that
   created it ends first (e.g. a keepalive push when the tab closes), Workers refuses to settle it for
   any other request ("This promise was created by a request that has since ended…"). Until one
   request has finished the setup, each request runs its own (idempotent) CREATE TABLE IF NOT EXISTS. */
let schemaDone = false;
async function ensureSchema(db) {
  if (schemaDone) return;
  await db.batch([
    db.prepare("CREATE TABLE IF NOT EXISTS kv (u TEXT NOT NULL, k TEXT NOT NULL, v TEXT, t INTEGER NOT NULL, d TEXT, PRIMARY KEY (u, k))"),
    db.prepare("CREATE TABLE IF NOT EXISTS snaps (u TEXT NOT NULL, day TEXT NOT NULL, v TEXT NOT NULL, t INTEGER NOT NULL, PRIMARY KEY (u, day))"),
    db.prepare("CREATE TABLE IF NOT EXISTS ask_use (u TEXT NOT NULL, day TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (u, day))"),
    db.prepare("CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT, t INTEGER NOT NULL, exam TEXT, item TEXT, hash TEXT, reason TEXT, msg TEXT, q TEXT, info TEXT, who TEXT, done INTEGER NOT NULL DEFAULT 0)"),
  ]);
  schemaDone = true;
}
/* simple per-day counters in ask_use (key = what is counted) */
async function usedToday(db, key) {
  const r = await db.prepare("SELECT n FROM ask_use WHERE u = ? AND day = ?").bind(key, manilaDay(Date.now())).first();
  return r ? r.n : 0;
}
const bump = (db, key) => db.prepare("INSERT INTO ask_use (u, day, n) VALUES (?, ?, 1) ON CONFLICT (u, day) DO UPDATE SET n = n + 1").bind(key, manilaDay(Date.now())).run();
async function overLimit(db, key, cap) {   /* counts this call; true when the cap was already reached */
  if (await usedToday(db, key) >= cap) return true;
  await bump(db, key);
  return false;
}
const ipKeyOf = async (request, env, kind) => {
  const ip = request.headers.get("CF-Connecting-IP") || "";
  return ip ? kind + ":" + (await sha256hex("medrev-ask-ip:" + (env.ASK_SALT || "salt") + ":" + ip)).slice(0, 32) : "";
};
const CHECK_MISSES = 60;   /* wrong sync codes tried per network per day ("check" of a code nobody uses): plenty for typos, far too few to guess codes */
const REPORT_DAILY = 30;  /* question reports per network per day */

const manilaDay = (ms) => new Date(ms + 8 * 3600_000).toISOString().slice(0, 10);   // the user's calendar day (UTC+8)
const codeInUse = async (db, user) => !!(await db.prepare("SELECT 1 AS x FROM kv WHERE u = ? LIMIT 1").bind(user).first());

async function handleAction(action, body, user, dev, env, request) {
  const db = env.DB, now = Date.now();
  /* check/claim are the only calls that reveal whether a code exists: misses are counted per network so codes
     can't be found by guessing (a whole class on one campus network still has room for typos) */
  const ck = (action === "check" || action === "claim") ? await ipKeyOf(request, env, "chk") : "";
  if (ck && await usedToday(db, ck) >= (+env.CHECK_MISSES || CHECK_MISSES))
    return json({ error: "Too many sync-code attempts from this network today. Try again tomorrow." }, 429);
  if (action === "check") {
    const exists = await codeInUse(db, user);
    if (!exists && ck) await bump(db, ck);
    return json({ exists });
  }
  if (action === "claim") {
    if (await codeInUse(db, user)) { if (ck) await bump(db, ck); return json({ error: "This code is already in use. Try another one." }, 409); }
    await db.prepare("INSERT INTO kv (u, k, v, t, d) VALUES (?, '_claimed', NULL, ?, ?) ON CONFLICT (u, k) DO NOTHING").bind(user, now, dev).run();
    return json({ ok: true, now });
  }
  if (action === "snap-save") {
    const data = typeof body.data === "string" ? body.data : "";
    if (!data || data.length > MAX_SNAP) return json({ error: "Backup too large" }, 413);
    const day = manilaDay(now), cutoff = manilaDay(now - SNAP_DAYS * 86400_000);
    await db.batch([
      db.prepare("INSERT INTO snaps (u, day, v, t) VALUES (?, ?, ?, ?) ON CONFLICT (u, day) DO NOTHING").bind(user, day, data, now),
      db.prepare("DELETE FROM snaps WHERE u = ? AND day <= ?").bind(user, cutoff)
    ]);
    return json({ ok: true, day });
  }
  if (action === "snap-list") {
    const r = await db.prepare("SELECT day, t, length(v) AS size FROM snaps WHERE u = ? ORDER BY day DESC").bind(user).all();
    return json({ snaps: r.results || [] });
  }
  if (action === "snap-get") {
    const day = String(body.day || "");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) return json({ error: "Bad day" }, 400);
    const row = await db.prepare("SELECT v FROM snaps WHERE u = ? AND day = ?").bind(user, day).first();
    return row ? json({ day, data: row.v }) : json({ error: "No backup for that day" }, 404);
  }
  return json({ error: "Unknown action" }, 400);
}

const json = (obj, status = 200) => new Response(JSON.stringify(obj), {
  status,
  headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
});

async function handleSync(request, env) {
  if (request.method !== "POST") return json({ error: "POST only" }, 405);
  if (!env.DB) return json({ error: "Sync database is not connected" }, 503);
  const text = await request.text();
  if (text.length > MAX_BODY) return json({ error: "Request too large" }, 413);
  let body;
  try { body = JSON.parse(text); } catch { return json({ error: "Bad JSON" }, 400); }
  const user = String(body.user || "");
  const dev = String(body.dev || "").slice(0, 40);
  const since = Number.isFinite(body.since) ? Math.max(0, body.since) : 0;
  /* base: server time up to which the device has pulled. A pushed entry is only written if nobody else changed
     that key after base; otherwise it is refused (listed in `refused`), the device pulls the newer copy, merges
     it with its own and pushes again. Without this a device that hadn't pulled for a while (e.g. pushing as its
     tab closes) overwrote newer progress from another device. Older pages send no base: written as before. */
  const base = Number.isFinite(body.base) ? body.base : 9e15;
  if (!USER_RE.test(user)) return json({ error: "Bad sync code" }, 400);

  if (body.action) {
    await ensureSchema(env.DB);
    return handleAction(String(body.action), body, user, dev, env, request);
  }

  const push = Array.isArray(body.push) ? body.push : [];
  if (push.length > MAX_ITEMS) return json({ error: "Too many items" }, 413);
  const rows = [];
  for (const it of push) {
    const k = String(it && it.k || "");
    const v = it && it.v === null ? null : (typeof (it && it.v) === "string" ? it.v : undefined);
    if (!KEY_RE.test(k) || v === undefined) continue;
    if (v !== null && v.length > MAX_VALUE) return json({ error: "Entry too large: " + k }, 413);
    rows.push([k, v]);
  }

  await ensureSchema(env.DB);
  const now = Date.now();

  const refused = [];
  if (rows.length) {
    const chunks = [];   /* small statements: few rows each and limited total size */
    let cur = [], size = 0;
    for (const r of rows) {
      const n = (r[1] || "").length + r[0].length + 200;
      if (cur.length && (cur.length >= ROWS_PER_INSERT || size + n > BYTES_PER_INSERT)) { chunks.push(cur); cur = []; size = 0; }
      cur.push(r); size += n;
    }
    if (cur.length) chunks.push(cur);
    const stmts = [];
    for (const chunk of chunks) {
      const sql = "INSERT INTO kv (u, k, v, t, d) VALUES " + chunk.map(() => "(?, ?, ?, ?, ?)").join(", ") +
        " ON CONFLICT (u, k) DO UPDATE SET v = excluded.v, t = excluded.t, d = excluded.d" +
        " WHERE kv.t <= ? OR kv.d IS excluded.d OR kv.v IS excluded.v RETURNING k";
      const params = [];
      for (const [k, v] of chunk) params.push(user, k, v, now, dev);
      params.push(base);
      stmts.push(env.DB.prepare(sql).bind(...params));
    }
    const out = await env.DB.batch(stmts);   /* one transaction; RETURNING lists the keys actually written */
    const wrote = new Set();
    for (const r of out) for (const row of (r && r.results) || []) wrote.add(row.k);
    for (const [k] of rows) if (!wrote.has(k)) refused.push(k);
  }

  const res = await env.DB.prepare("SELECT k, v, t, d FROM kv WHERE u = ? AND t > ?").bind(user, since).all();
  const pull = (res.results || []).filter(r => r.d !== dev).map(r => ({ k: r.k, v: r.v, t: r.t }));
  return json({ now, pull, refused });
}

/* ---------- Ask about this question ---------- */
const ASK_SYSTEM = `You are a friendly, precise tutor for a 2nd-year medical student in the Philippines (University of Santo Tomas) reviewing for exams.
The student is looking at ONE practice question from their own reviewer. Its text, choices, the answer key, the student's answer and the reviewer's rationalization are given below.
Rules:
- Answer only what is asked, about this question and its topic. Be concise: usually under 180 words, unless the student asks for more.
- Use short paragraphs or bullet points. Bold the key terms with **double asterisks**. No tables, no headings bigger than bold text.
- Refer to choices by their letter, exactly as given below (the letters are the order the student sees).
- Stay consistent with the answer key and the rationalization. If you are fairly sure the answer key is wrong, say so plainly and explain why — never silently contradict it.
- If you are not sure about a fact, say so. Never invent sources, studies or numbers.
- Plain, warm language. No filler, no "Great question!".`;
const GEMINI_MODELS = ["gemini-3.6-flash", "gemini-3.5-flash", "gemini-3.8-flash", "gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-2.5-flash"];
let GOOD_MODEL = "";   /* the model that answered last time (per Worker instance) is tried first */
/* speed: Gemini 3 "thinks" at a high level unless told otherwise — a tutor reply doesn't need that */
const thinkFor = m => /^gemini-2\.5/.test(m) ? { thinkingBudget: 0 } : { thinkingLevel: "minimal" };
const CF_MODEL = "@cf/openai/gpt-oss-120b";
const ASK_MAX_CTX = 12_000, ASK_MAX_MSG = 2_000, ASK_MAX_TURNS = 16;

async function sha256hex(text) {
  const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(h)].map(b => b.toString(16).padStart(2, "0")).join("");
}
function cfText(r) {   /* Workers AI answers come in a few shapes depending on the model */
  if (!r) return "";
  if (typeof r === "string") return r;
  if (typeof r.response === "string") return r.response;
  if (r.result) return cfText(r.result);
  if (Array.isArray(r.choices) && r.choices[0]) { const m = r.choices[0].message || r.choices[0]; return String(m.content || m.text || ""); }
  if (Array.isArray(r.output)) {
    return r.output.filter(o => o && o.type === "message").flatMap(o => o.content || [])
      .map(c => (c && (c.text || c.output_text)) || "").join("");
  }
  if (typeof r.output_text === "string") return r.output_text;
  return "";
}
async function geminiOpen(env, ctx, msgs) {   /* → {r: a streaming response, model} or {err} */
  const key = env.GEMINI_API_KEY;
  if (!key) return { err: "no key" };
  const base = env.GEMINI_URL || "https://generativelanguage.googleapis.com/v1beta/models/";
  let models = env.GEMINI_MODELS ? String(env.GEMINI_MODELS).split(",").map(x => x.trim()).filter(Boolean) : GEMINI_MODELS;
  if (GOOD_MODEL && models.includes(GOOD_MODEL)) models = [GOOD_MODEL, ...models.filter(m => m !== GOOD_MODEL)];
  const mk = (model, think) => JSON.stringify({
    systemInstruction: { parts: [{ text: ASK_SYSTEM + "\n\n---\n" + ctx }] },
    contents: msgs.map(m => ({ role: m.r === "a" ? "model" : "user", parts: [{ text: m.t }] })),
    generationConfig: { temperature: 0.4, maxOutputTokens: 2048, ...(think ? { thinkingConfig: thinkFor(model) } : {}) }
  });
  let last = "";
  for (const model of models) {
    for (const think of [true, false]) {
      const ac = new AbortController(), tm = setTimeout(() => ac.abort(), 15000);   /* a model that hangs → next one */
      let r;
      try {
        r = await fetch(base + encodeURIComponent(model) + ":streamGenerateContent?alt=sse", {
          method: "POST", headers: { "content-type": "application/json", "x-goog-api-key": key }, body: mk(model, think), signal: ac.signal
        });
      } catch (e) { clearTimeout(tm); last = model + " " + String(e && e.message || e).slice(0, 80); break; }
      clearTimeout(tm);
      if (r.ok) return { r, model };
      const txt = (await r.text().catch(() => "")).slice(0, 300);
      last = model + " " + r.status; console.log("ask: gemini", last, txt);
      if (think && r.status === 400 && /think/i.test(txt)) continue;   /* this model doesn't take the thinking setting → retry without */
      break;   /* 404 not offered · 429 quota used up · 5xx busy → next model */
    }
  }
  return { err: last || "gemini failed" };
}
async function* geminiDeltas(r) {   /* SSE "data: {…}" lines → the answer's text pieces (thoughts skipped) */
  const rd = r.body.getReader(), dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await rd.read();
    if (value) buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
      if (!line.startsWith("data:")) continue;
      let j; try { j = JSON.parse(line.slice(5)); } catch { continue; }
      const parts = (j && j.candidates && j.candidates[0] && j.candidates[0].content && j.candidates[0].content.parts) || [];
      const t = parts.filter(p => p && !p.thought && typeof p.text === "string").map(p => p.text).join("");
      if (t) yield t;
    }
    if (done) break;
  }
}
async function askCloudflare(env, ctx, msgs) {
  if (!env.AI) return { err: "Workers AI not connected" };
  try {
    const r = await env.AI.run(CF_MODEL, {
      messages: [{ role: "system", content: ASK_SYSTEM + "\n\n---\n" + ctx }, ...msgs.map(m => ({ role: m.r === "a" ? "assistant" : "user", content: m.t }))],
      max_tokens: 2500, temperature: 0.4
    });
    const text = cfText(r).replace(/^[\s\S]*?<\/think>/, "").trim();
    return text ? { text, model: CF_MODEL } : { err: "empty answer" };
  } catch (e) { return { err: String(e && e.message || e).slice(0, 200) }; }
}
async function handleAsk(request, env, exec) {
  if (request.method !== "POST") return json({ error: "POST only" }, 405);
  const url = new URL(request.url), origin = request.headers.get("Origin") || "";
  let sameSite = false; try { sameSite = !!origin && new URL(origin).host === url.host; } catch { }
  if (!sameSite) return json({ error: "Ask only works on the Med Reviewer Hub site." }, 403);
  const raw = await request.text();
  if (raw.length > 60_000) return json({ error: "Question too long" }, 413);
  let body; try { body = JSON.parse(raw); } catch { return json({ error: "Bad JSON" }, 400); }
  if (!(env.GEMINI_API_KEY || env.AI)) return json({ error: "Ask isn't set up on the server yet.", setup: true }, 503);
  const user = USER_RE.test(String(body.user || "")) ? String(body.user) : "";
  const dev = /^[A-Za-z0-9-]{8,40}$/.test(String(body.dev || "")) ? String(body.dev) : "";
  const ctx = String(body.ctx || "").slice(0, ASK_MAX_CTX);
  const msgs = (Array.isArray(body.msgs) ? body.msgs : []).slice(-ASK_MAX_TURNS)
    .map(m => ({ r: m && m.r === "a" ? "a" : "u", t: String(m && m.t || "").slice(0, ASK_MAX_MSG).trim() })).filter(m => m.t);
  if (!ctx || !msgs.length || msgs[msgs.length - 1].r !== "u") return json({ error: "Nothing to ask" }, 400);
  while (msgs.length && msgs[0].r !== "u") msgs.shift();

  /* who is asking → which daily limits apply */
  const owner = !!(user && env.ASK_CODE && user === await sha256hex("medrev-sync-v1:" + String(env.ASK_CODE).trim()));
  const ip = request.headers.get("CF-Connecting-IP") || "";
  const ipKey = ip ? "ip:" + (await sha256hex("medrev-ask-ip:" + (env.ASK_SALT || "salt") + ":" + ip)).slice(0, 32) : "";
  const lim = [];
  if (owner) lim.push(["own:" + user.slice(0, 32), Math.max(1, +env.ASK_OWNER_DAILY || 300), "You've used today's {n} questions. It resets at midnight."]);
  else {
    lim.push(["dev:" + (dev || ipKey || "anon"), Math.max(1, +env.ASK_DAILY || 50), "You've used today's {n} free questions. It resets at midnight."]);
    if (ipKey) lim.push([ipKey, Math.max(1, +env.ASK_IP_DAILY || 200), "Too many questions from your network today. It resets at midnight."]);
  }
  const day = manilaDay(Date.now()), db = env.DB;
  const used = async k => { const r = await db.prepare("SELECT n FROM ask_use WHERE u = ? AND day = ?").bind(k, day).first(); return r ? r.n : 0; };
  if (db) {
    await ensureSchema(db);
    for (const [k, cap, msg] of lim) if (await used(k) >= cap) return json({ error: msg.replace("{n}", cap) }, 429);
  }

  /* the answer streams back as NDJSON lines: {d:"text"}… then {done, model, backup} or {error} */
  const enc = new TextEncoder(), pipe = new TransformStream(), w = pipe.writable.getWriter();
  const send = o => w.write(enc.encode(JSON.stringify(o) + "\n"));
  const pump = async () => {
    let got = "", model = "", backup = false, why = "";
    try {
      const g = await geminiOpen(env, ctx, msgs);
      if (g.r) {
        try { for await (const t of geminiDeltas(g.r)) { got += t; await send({ d: t }); } }
        catch (e) { why = g.model + " stream: " + String(e && e.message || e).slice(0, 80); }
        if (got.trim()) { model = g.model; GOOD_MODEL = g.model; } else why = why || g.model + " empty";
      } else why = g.err;
      if (!got.trim()) {
        console.log("ask: gemini unavailable →", why);
        const bcap = Math.max(0, env.ASK_BACKUP_DAILY === undefined ? 60 : +env.ASK_BACKUP_DAILY || 0);
        if (db && await used("__backup__") >= bcap) { await send({ error: "The AI tutor has hit today's free limit. Try again later or tomorrow.", detail: why.slice(0, 200) }); return; }
        const cf = await askCloudflare(env, ctx, msgs);
        if (!cf.text) { await send({ error: "The AI tutor is busy right now. Try again in a minute.", detail: (why + " · " + cf.err).slice(0, 300) }); return; }
        got = cf.text; model = CF_MODEL; backup = true; await send({ d: cf.text });
      }
      if (db) {
        const keys = lim.map(x => x[0]); if (backup) keys.push("__backup__");
        const up = k => db.prepare("INSERT INTO ask_use (u, day, n) VALUES (?, ?, 1) ON CONFLICT (u, day) DO UPDATE SET n = n + 1").bind(k, day);
        const stmts = keys.map(up);
        if (Math.random() < 0.02) stmts.push(db.prepare("DELETE FROM ask_use WHERE day < ?").bind(manilaDay(Date.now() - 7 * 86400_000)));
        await db.batch(stmts).catch(e => console.log("ask: count failed", String(e && e.message || e)));
      }
      await send({ done: true, model, backup });
    } catch (e) {
      console.error("ask failed:", String(e && e.message || e));
      await send({ error: "Server error", detail: String(e && e.message || e).slice(0, 200) }).catch(() => { });
    } finally { await w.close().catch(() => { }); }
  };
  const job = pump();
  if (exec && exec.waitUntil) exec.waitUntil(job);
  return new Response(pipe.readable, { headers: { "content-type": "application/x-ndjson; charset=utf-8", "cache-control": "no-store", "x-content-type-options": "nosniff" } });
}

/* ---------- Question reports (no GitHub account needed) ----------
 * POST /api/report {exam, item, hash, reason, msg, q, info}        → {ok}
 * POST /api/report {action:"list"|"done"|"reopen", user, id?}       → owner only (user = hash of the ASK_CODE sync code)
 */
const REASONS = ["Wrong answer key", "Typo or unclear wording", "Rationale is wrong", "Picture problem", "Other"];
async function handleReport(request, env) {
  if (request.method !== "POST") return json({ error: "POST only" }, 405);
  if (!env.DB) return json({ error: "Reports database is not connected" }, 503);
  const url = new URL(request.url), origin = request.headers.get("Origin") || "";
  let sameSite = false; try { sameSite = !!origin && new URL(origin).host === url.host; } catch { }
  if (!sameSite) return json({ error: "Reports only work on the Med Reviewer Hub site." }, 403);
  const raw = await request.text();
  if (raw.length > 20_000) return json({ error: "Report too long" }, 413);
  let body; try { body = JSON.parse(raw); } catch { return json({ error: "Bad JSON" }, 400); }
  const db = env.DB;
  await ensureSchema(db);
  const str = (v, n) => String(v == null ? "" : v).slice(0, n);
  if (body.action) {
    const user = String(body.user || "");
    const owner = !!(USER_RE.test(user) && env.ASK_CODE && user === await sha256hex("medrev-sync-v1:" + String(env.ASK_CODE).trim()));
    if (!owner) return json({ error: "Only the site owner can see reports.", owner: false }, 403);
    if (body.action === "list") {
      const r = await db.prepare("SELECT id, t, exam, item, hash, reason, msg, q, info, done FROM reports ORDER BY done ASC, t DESC LIMIT 300").all();
      return json({ reports: r.results || [] });
    }
    if (body.action === "done" || body.action === "reopen") {
      await db.prepare("UPDATE reports SET done = ? WHERE id = ?").bind(body.action === "done" ? 1 : 0, Math.floor(+body.id || 0)).run();
      return json({ ok: true });
    }
    return json({ error: "Unknown action" }, 400);
  }
  const reason = REASONS.includes(body.reason) ? body.reason : "Other";
  const msg = str(body.msg, 1000).trim();
  const exam = str(body.exam, 100), q = str(body.q, 600);
  if (!exam || !q) return json({ error: "Nothing to report" }, 400);
  const k = await ipKeyOf(request, env, "rep");
  if (k && await overLimit(db, k, +env.REPORT_DAILY || REPORT_DAILY)) return json({ error: "Too many reports from this network today. Thank you — try again tomorrow." }, 429);
  await db.prepare("INSERT INTO reports (t, exam, item, hash, reason, msg, q, info, who) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")
    .bind(Date.now(), exam, str(body.item, 40), str(body.hash, 40), reason, msg, q, str(body.info, 8000), k ? k.slice(4, 16) : "").run();
  return json({ ok: true });
}

export default {
  async fetch(request, env, exec) {
    const url = new URL(request.url);
    if (url.pathname === "/api/sync") {
      try { return await handleSync(request, env); }
      catch (err) {
        const msg = String(err && err.message || err);
        console.error("sync failed:", msg, err && err.cause ? String(err.cause) : "");
        const quota = /limit/i.test(msg);
        return json({ error: quota ? "Daily free sync limit reached — try again tomorrow" : "Server error", detail: msg.slice(0, 200) }, quota ? 429 : 500);
      }
    }
    if (url.pathname === "/api/ask") {
      try { return await handleAsk(request, env, exec); }
      catch (err) { console.error("ask failed:", String(err && err.message || err)); return json({ error: "Server error", detail: String(err && err.message || err).slice(0, 200) }, 500); }
    }
    if (url.pathname === "/api/report") {
      try { return await handleReport(request, env); }
      catch (err) { console.error("report failed:", String(err && err.message || err)); return json({ error: "Server error", detail: String(err && err.message || err).slice(0, 200) }, 500); }
    }
    if (url.pathname.startsWith("/api/")) return json({ error: "Not found" }, 404);
    return env.ASSETS.fetch(request);
  }
};
