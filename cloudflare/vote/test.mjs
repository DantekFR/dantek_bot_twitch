// Tests de la page de vote : node --test cloudflare/vote/test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.js";
import { fauxD1, fauxTwitch } from "./faux_d1.mjs";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

fauxTwitch({ "jeton-kiwi": { user_id: "20", login: "kiwi_rouge" }, "jeton-moustik": { user_id: "10", login: "moustik" } });
const env = { DB: fauxD1(), CLE_BOT: "cle-secrete-du-bot", TWITCH_CLIENT_ID: "client-test" };
const appel = (chemin, { methode = "GET", corps, entetes = {} } = {}) => worker.fetch(new Request("https://vote.test" + chemin, {
  method: methode, headers: { "Content-Type": "application/json", ...entetes }, body: corps ? JSON.stringify(corps) : undefined }), env);
const SEMAINE = 1795388400;

test("le bot envoie les corrections, avec sa clé seulement", async () => {
  const corrections = [
    { id: 12, viewer: "Lina", message: "@Dantekos on joue à quoi lundi ?", reponse: "Lundi c'est The Forest !",
      correction: "non, lundi c'est un live dev", par: "Moustik", par_id: "10", corrige_le: 100 },
    { id: 13, reponse: "Le Deck a 32 Go", correction: "16 Go", par: "Kiwi_Rouge", par_id: "20", corrige_le: 200 }];
  assert.equal((await appel("/api/bot/corrections", { methode: "POST", corps: { semaine: SEMAINE, corrections } })).status, 403);
  const r = await appel("/api/bot/corrections", { methode: "POST", corps: { semaine: SEMAINE, corrections },
    entetes: { "X-Cle": "cle-secrete-du-bot" } });
  assert.equal(r.status, 200);
  const liste = await (await appel("/api/corrections")).json();
  assert.equal(liste.corrections.length, 2);
  assert.equal(liste.corrections[0].id, 13); // la plus récente d'abord
  // l'échange du viewer qui a amené la réponse ; vide si le bot ne l'envoie pas (ancienne version du bot)
  assert.deepEqual([liste.corrections[1].viewer, liste.corrections[1].message], ["Lina", "@Dantekos on joue à quoi lundi ?"]);
  assert.deepEqual([liste.corrections[0].viewer, liste.corrections[0].message], ["", ""]);
});

test("une base créée avant l'ajout des colonnes viewer et message est complétée toute seule", async () => {
  const ancien = readFileSync(new URL("./schema.sql", import.meta.url), "utf8")
    .replace(/^\s*(viewer|message) TEXT NOT NULL DEFAULT '',.*$/gm, "");
  assert.doesNotMatch(ancien, /viewer TEXT/);
  const fichier = join(mkdtempSync(join(tmpdir(), "vote-")), "ancien.sql");
  writeFileSync(fichier, ancien);
  const vieux = { ...env, DB: fauxD1(fichier) };
  const { default: frais } = await import("./worker.js?ancienne-base");  // instance neuve du Worker
  const r = await frais.fetch(new Request("https://vote.test/api/bot/corrections", { method: "POST",
    headers: { "X-Cle": "cle-secrete-du-bot", "Content-Type": "application/json" },
    body: JSON.stringify({ semaine: SEMAINE, corrections: [{ id: 1, viewer: "Lina", message: "salut", reponse: "r", correction: "c",
      par: "Kiwi", par_id: "20", corrige_le: 1 }] }) }), vieux);
  assert.equal(r.status, 200);
  const liste = await (await frais.fetch(new Request("https://vote.test/api/corrections"), vieux)).json();
  assert.deepEqual([liste.corrections[0].viewer, liste.corrections[0].message], ["Lina", "salut"]);
});

test("voter : connexion Twitch obligatoire, une fois, jamais pour soi", async () => {
  assert.equal((await appel("/api/vote", { methode: "POST", corps: { id: 12 } })).status, 401);
  const faux = await appel("/api/vote", { methode: "POST", corps: { id: 12 }, entetes: { Authorization: "Bearer n-importe-quoi" } });
  assert.equal(faux.status, 401);
  const ok = await appel("/api/vote", { methode: "POST", corps: { id: 12 }, entetes: { Authorization: "Bearer jeton-kiwi" } });
  assert.equal(ok.status, 200);
  assert.equal((await ok.json()).votes, 1);
  const deux = await appel("/api/vote", { methode: "POST", corps: { id: 12 }, entetes: { Authorization: "Bearer jeton-kiwi" } });
  assert.equal(deux.status, 409);
  const soi = await appel("/api/vote", { methode: "POST", corps: { id: 12 }, entetes: { Authorization: "Bearer jeton-moustik" } });
  assert.equal(soi.status, 403);
  assert.equal((await appel("/api/vote", { methode: "POST", corps: { id: 999 }, entetes: { Authorization: "Bearer jeton-kiwi" } })).status, 404);
  const mes = await (await appel("/api/mes-votes", { entetes: { Authorization: "Bearer jeton-kiwi" } })).json();
  assert.deepEqual(mes, { login: "kiwi_rouge", votes: [12] });
});

test("le bot récupère les votes depuis un numéro, avec sa clé", async () => {
  assert.equal((await appel("/api/bot/votes?depuis=0")).status, 403);
  const v = await (await appel("/api/bot/votes?depuis=0", { entetes: { "X-Cle": "cle-secrete-du-bot" } })).json();
  assert.equal(v.votes.length, 1);
  assert.equal(v.votes[0].correction_id, 12);
  assert.equal(v.votes[0].votant_id, "20");
  const rien = await (await appel(`/api/bot/votes?depuis=${v.votes[0].id}`, { entetes: { "X-Cle": "cle-secrete-du-bot" } })).json();
  assert.equal(rien.votes.length, 0);
});

test("nouvel envoi du bot : la liste est remplacée, les votes restent", async () => {
  const r = await appel("/api/bot/corrections", { methode: "POST", entetes: { "X-Cle": "cle-secrete-du-bot" }, corps: { semaine: SEMAINE,
    corrections: [{ id: 12, reponse: "Lundi c'est The Forest !", correction: "non, lundi c'est un live dev", par: "Moustik", par_id: "10", corrige_le: 100 }] } });
  assert.equal(r.status, 200);
  const liste = await (await appel("/api/corrections")).json();
  assert.deepEqual(liste.corrections.map(c => [c.id, c.votes]), [[12, 1]]);
});

test("la page et la configuration publique", async () => {
  const page = await appel("/");
  assert.equal(page.status, 200);
  assert.match(await page.text(), /Se connecter avec Twitch|Les corrections/);
  assert.deepEqual(await (await appel("/config.json")).json(), { client_id: "client-test" });
  assert.equal((await appel("/nimporte")).status, 404);
});
