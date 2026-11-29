// Essai local de la page de vote, avec des données d'exemple : node cloudflare/vote/essai_local.mjs -> http://localhost:8792
// (la connexion Twitch n'est pas possible en local : jeton d'essai « jeton-kiwi » à mettre dans sessionStorage)
import { createServer } from "node:http";
import worker from "./worker.js";
import { fauxD1, fauxTwitch } from "./faux_d1.mjs";

fauxTwitch({ "jeton-kiwi": { user_id: "20", login: "kiwi_rouge" } });
const env = { DB: fauxD1(), CLE_BOT: "cle", TWITCH_CLIENT_ID: "client-test" };
// [n°, viewer, son message, réponse de Dantekos, correction, correcteur, id Twitch, votes]
const exemples = [
  [12, "Lina", "@Dantekos on joue à quoi lundi ?", "Lundi c'est The Forest !", "non, lundi c'est un live dev", "Moustik", "10", 4],
  [13, "Moustik", "@Dantekos le Deck a combien de RAM ?", "Le Steam Deck a 32 Go de RAM.", "16 Go, pas 32", "Kiwi_Rouge", "20", 2],
  [14, "Kiwi_Rouge", "il joue en quelle difficulté là ?", "DanTek joue en difficile.", "en normal, c'est de l'exploration", "LaCanardeuse", "30", 1],
  [15, "", "", "Le bot tourne sur le PC fixe.", "il tourne sur le portable", "Moustik", "10", 0],  // ancien bot : pas de message
];
await worker.fetch(new Request("http://x/api/bot/corrections", { method: "POST", headers: { "X-Cle": "cle" },
  body: JSON.stringify({ semaine: 1, corrections: exemples.map(([id, viewer, message, reponse, correction, par, par_id], i) =>
    ({ id, viewer, message, reponse, correction, par, par_id, corrige_le: 1000 + i })) }) }), env);
let k = 100;
for (const [id, , , , , , , n] of exemples)
  for (let i = 0; i < n; i++)
    await env.DB.prepare("INSERT INTO votes (correction_id, votant_id, votant, cree_le) VALUES (?, ?, ?, 0)").bind(id, String(k++), "v" + k).run();

createServer(async (req, res) => {
  const corps = req.method === "POST" ? await new Promise(r => { let d = ""; req.on("data", c => d += c); req.on("end", () => r(d)); }) : undefined;
  const r = await worker.fetch(new Request("http://localhost:8792" + req.url, { method: req.method, headers: req.headers, body: corps }), env);
  res.writeHead(r.status, Object.fromEntries(r.headers)); res.end(Buffer.from(await r.arrayBuffer()));
}).listen(8792, () => console.log("Page de vote d'essai : http://localhost:8792"));
