// Tests de la page de vote : node --test cloudflare/vote/test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.js";
import { fauxD1, fauxTwitch } from "./faux_d1.mjs";

fauxTwitch({ "jeton-kiwi": { user_id: "20", login: "kiwi_rouge" }, "jeton-moustik": { user_id: "10", login: "moustik" } });
const env = { DB: fauxD1(), CLE_BOT: "cle-secrete-du-bot", TWITCH_CLIENT_ID: "client-test" };
const appel = (chemin, { methode = "GET", corps, entetes = {} } = {}) => worker.fetch(new Request("https://vote.test" + chemin, {
  method: methode, headers: { "Content-Type": "application/json", ...entetes }, body: corps ? JSON.stringify(corps) : undefined }), env);
const SEMAINE = 1795388400;

test("le bot envoie les corrections, avec sa clé seulement", async () => {
  const corrections = [
    { id: 12, reponse: "Lundi c'est The Forest !", correction: "non, lundi c'est un live dev", par: "Moustik", par_id: "10", corrige_le: 100 },
    { id: 13, reponse: "Le Deck a 32 Go", correction: "16 Go", par: "Kiwi_Rouge", par_id: "20", corrige_le: 200 }];
  assert.equal((await appel("/api/bot/corrections", { methode: "POST", corps: { semaine: SEMAINE, corrections } })).status, 403);
  const r = await appel("/api/bot/corrections", { methode: "POST", corps: { semaine: SEMAINE, corrections },
    entetes: { "X-Cle": "cle-secrete-du-bot" } });
  assert.equal(r.status, 200);
  const liste = await (await appel("/api/corrections")).json();
  assert.equal(liste.corrections.length, 2);
  assert.equal(liste.corrections[0].id, 13); // la plus récente d'abord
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
