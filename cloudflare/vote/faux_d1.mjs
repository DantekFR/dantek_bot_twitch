// Imitation locale de D1 (la base SQLite de Cloudflare) avec le SQLite intégré à Node 22, pour les tests et l'essai local.
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";

class Requete {
  constructor(db, sql, args = []) { this.db = db; this.sql = sql; this.args = args; }
  bind(...args) { return new Requete(this.db, this.sql, args); }
  async first() { return this.db.prepare(this.sql).get(...this.args) ?? null; }
  async all() { return { results: this.db.prepare(this.sql).all(...this.args) }; }
  async run() { const r = this.db.prepare(this.sql).run(...this.args); return { meta: { changes: Number(r.changes) } }; }
}

export function fauxD1(schema = new URL("./schema.sql", import.meta.url)) {
  const db = new DatabaseSync(":memory:");
  db.exec(readFileSync(schema, "utf8"));
  return {
    prepare: sql => new Requete(db, sql),
    async batch(ops) {
      db.exec("BEGIN");
      try { for (const o of ops) await o.run(); db.exec("COMMIT"); } catch (e) { db.exec("ROLLBACK"); throw e; }
    },
  };
}

// Faux Twitch : jeton -> viewer (remplace la vérification https://id.twitch.tv/oauth2/validate)
export function fauxTwitch(jetons, clientId = "client-test") {
  const vrai = globalThis.fetch;
  globalThis.fetch = async (url, opts = {}) => {
    if (String(url).startsWith("https://id.twitch.tv/oauth2/validate")) {
      const t = ((opts.headers || {}).Authorization || "").replace("OAuth ", "");
      const v = jetons[t];
      return new Response(JSON.stringify(v ? { client_id: clientId, ...v } : { status: 401 }), { status: v ? 200 : 401 });
    }
    return vrai(url, opts);
  };
}
