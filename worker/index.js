/* Med Reviewer Hub — progress sync API (Cloudflare Worker + D1).
 *
 * POST /api/sync  JSON {user, dev, since, push?:[{k, v}]}
 *   user  : SHA-256 hex of the person's sync code (the code itself never leaves the browser)
 *   dev   : random id of the sending device, so a device never re-downloads its own writes
 *   since : server time (ms) of the caller's last pull; rows changed after it are returned
 *   push  : changed localStorage entries; v === null means "deleted on that device"
 * Response {now, pull:[{k, v, t}]}
 *
 * One row per (user, key). Writes are last-writer-wins per key; the browser merges
 * best scores / history / weak spots / stats before pushing, so nothing is lost.
 */

const KEY_RE = /^medrev-(?!sync-)[A-Za-z0-9_-]{1,100}$/;
const USER_RE = /^[0-9a-f]{64}$/;
const MAX_BODY = 2_000_000;       // bytes per request
const MAX_ITEMS = 400;            // entries per push
const MAX_VALUE = 300_000;        // chars per entry
const ROWS_PER_INSERT = 20;       // 5 params per row -> 100 bound params (D1 maximum)

let schemaReady = null;
function ensureSchema(db) {
  if (!schemaReady) {
    schemaReady = db.prepare(
      "CREATE TABLE IF NOT EXISTS kv (u TEXT NOT NULL, k TEXT NOT NULL, v TEXT, t INTEGER NOT NULL, d TEXT, PRIMARY KEY (u, k)) WITHOUT ROWID"
    ).run().catch(err => { schemaReady = null; throw err; });
  }
  return schemaReady;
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
    const stmts = [];
    for (let i = 0; i < rows.length; i += ROWS_PER_INSERT) {
      const chunk = rows.slice(i, i + ROWS_PER_INSERT);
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
        const quota = /limit/i.test(msg);
        return json({ error: quota ? "Daily free sync limit reached — try again tomorrow" : "Server error", detail: msg.slice(0, 200) }, quota ? 429 : 500);
      }
    }
    if (url.pathname.startsWith("/api/")) return json({ error: "Not found" }, 404);
    return env.ASSETS.fetch(request);
  }
};
