/* Med Reviewer Hub — progress sync API (Cloudflare Worker + D1).
 *
 * POST /api/sync  JSON {user, dev, since, push?:[{k, v}]}
 *   user  : SHA-256 hex of the person's sync code (the code itself never leaves the browser)
 *   dev   : random id of the sending device, so a device never re-downloads its own writes
 *   since : server time (ms) of the caller's last pull; rows changed after it are returned
 *   push  : changed localStorage entries; v === null means "deleted on that device"
 * Response {now, pull:[{k, v, t}]}
 *
 * Other actions (same endpoint, body.action):
 *   "claim"     first device creates a code → 409 if that code is already in use
 *   "check"     another device joins → {exists} so a mistyped code is caught
 *   "snap-save" {data} once a day: a full copy of the progress (first copy of the day wins)
 *   "snap-list" → {snaps:[{day, t, size}]} (last 14 days kept)
 *   "snap-get"  {day} → {day, data}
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
  ]);
  schemaDone = true;
}
const manilaDay = (ms) => new Date(ms + 8 * 3600_000).toISOString().slice(0, 10);   // the user's calendar day (UTC+8)
const codeInUse = async (db, user) => !!(await db.prepare("SELECT 1 AS x FROM kv WHERE u = ? LIMIT 1").bind(user).first());

async function handleAction(action, body, user, dev, env) {
  const db = env.DB, now = Date.now();
  if (action === "check") return json({ exists: await codeInUse(db, user) });
  if (action === "claim") {
    if (await codeInUse(db, user)) return json({ error: "This code is already in use. Try another one." }, 409);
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
  if (!USER_RE.test(user)) return json({ error: "Bad sync code" }, 400);

  if (body.action) {
    await ensureSchema(env.DB);
    return handleAction(String(body.action), body, user, dev, env);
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
        " ON CONFLICT (u, k) DO UPDATE SET v = excluded.v, t = excluded.t, d = excluded.d";
      const params = [];
      for (const [k, v] of chunk) params.push(user, k, v, now, dev);
      stmts.push(env.DB.prepare(sql).bind(...params));
    }
    await env.DB.batch(stmts);
  }

  const res = await env.DB.prepare("SELECT k, v, t, d FROM kv WHERE u = ? AND t > ?").bind(user, since).all();
  const pull = (res.results || []).filter(r => r.d !== dev).map(r => ({ k: r.k, v: r.v, t: r.t }));
  return json({ now, pull });
}

export default {
  async fetch(request, env) {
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
    if (url.pathname.startsWith("/api/")) return json({ error: "Not found" }, 404);
    return env.ASSETS.fetch(request);
  }
};
