/**
 * Page de vote des corrections de Dantekos (Cloudflare Worker + base D1), un seul fichier.
 *
 * Les viewers se connectent avec Twitch et votent pour les meilleures corrections de la semaine (un vote par
 * correction, jamais pour la sienne). Le bot (portable de DanTek) envoie les corrections et récupère les votes :
 * rien n'est ouvert sur le réseau de DanTek.
 *
 * Liaisons du Worker (tableau de bord Cloudflare) :
 *   DB                base D1 (schéma : schema.sql)
 *   CLE_BOT           secret partagé avec le bot (VOTE_CLE dans le .env du portable)
 *   TWITCH_CLIENT_ID  identifiant de l'application Twitch (public), dont l'adresse de la page est une « OAuth Redirect URL »
 *
 * Routes :
 *   GET  /                       la page
 *   GET  /api/corrections        corrections de la semaine + votes (public)
 *   GET  /api/mes-votes          corrections déjà votées par le viewer connecté
 *   POST /api/vote {id}          vote (jeton Twitch du viewer dans Authorization: Bearer)
 *   POST /api/bot/corrections    le bot envoie les corrections de la semaine (en-tête X-Cle)
 *   GET  /api/bot/votes?depuis=N le bot récupère les votes (en-tête X-Cle)
 */

const JSON_H = { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" };
const json = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: JSON_H });

async function semaineCourante(env) {
  const r = await env.DB.prepare("SELECT valeur FROM etat WHERE cle='semaine'").first();
  return r ? Number(r.valeur) : 0;
}

// Le jeton vient de la connexion Twitch du viewer : on demande à Twitch qui il est (et pour quelle application).
async function viewer(request, env) {
  const m = (request.headers.get("Authorization") || "").match(/^Bearer\s+(\S+)$/);
  if (!m) return null;
  const r = await fetch("https://id.twitch.tv/oauth2/validate", { headers: { Authorization: `OAuth ${m[1]}` } });
  if (!r.ok) return null;
  const v = await r.json();
  if (!v.user_id || (env.TWITCH_CLIENT_ID && v.client_id !== env.TWITCH_CLIENT_ID)) return null;
  return { id: String(v.user_id), login: String(v.login || "") };
}

// Colonnes ajoutées après la mise en ligne (29/11/2026) : l'échange du viewer qui a amené la réponse corrigée.
// Une base créée avant est complétée toute seule au premier appel (une fois par instance du Worker).
const COLONNES_AJOUTEES = ["viewer", "message"];
let baseAJour = false;
async function mettreAJourBase(env) {
  if (baseAJour) return;
  const { results } = await env.DB.prepare("PRAGMA table_info(corrections)").all();
  const presentes = new Set((results || []).map(c => c.name));
  for (const nom of COLONNES_AJOUTEES) {
    if (presentes.has(nom)) continue;
    try {
      await env.DB.prepare(`ALTER TABLE corrections ADD COLUMN ${nom} TEXT NOT NULL DEFAULT ''`).run();
    } catch (e) {
      if (!/duplicate column/i.test(String(e && e.message))) throw e; // une autre instance l'a ajoutée en même temps
    }
  }
  baseAJour = true;
}

function cleBot(request, env) {
  const cle = request.headers.get("X-Cle") || "";
  return Boolean(env.CLE_BOT) && cle.length === env.CLE_BOT.length && cle === env.CLE_BOT;
}

async function corrections(env) {
  const semaine = await semaineCourante(env);
  const { results } = await env.DB.prepare(
    `SELECT c.id, c.viewer, c.message, c.reponse, c.correction, c.par, c.corrige_le,
            (SELECT COUNT(*) FROM votes v WHERE v.correction_id = c.id) AS votes
     FROM corrections c WHERE c.semaine = ? ORDER BY c.corrige_le DESC`).bind(semaine).all();
  return { semaine, corrections: results || [] };
}

async function voter(request, env) {
  const qui = await viewer(request, env);
  if (!qui) return json({ erreur: "connecte-toi avec Twitch pour voter" }, 401);
  let corps = {};
  try { corps = await request.json(); } catch (e) {}
  const id = Number(corps.id);
  if (!Number.isInteger(id)) return json({ erreur: "correction inconnue" }, 400);
  const c = await env.DB.prepare("SELECT id, par_id, par FROM corrections WHERE id = ? AND semaine = ?")
    .bind(id, await semaineCourante(env)).first();
  if (!c) return json({ erreur: "cette correction n'est plus dans les votes de la semaine" }, 404);
  if (String(c.par_id) === qui.id || c.par.toLowerCase() === qui.login.toLowerCase())
    return json({ erreur: "pas de vote pour ta propre correction 😉" }, 403);
  const r = await env.DB.prepare(
    "INSERT OR IGNORE INTO votes (correction_id, votant_id, votant, cree_le) VALUES (?, ?, ?, ?)")
    .bind(id, qui.id, qui.login, Math.floor(Date.now() / 1000)).run();
  if (!r.meta || !r.meta.changes) return json({ erreur: "tu as déjà voté pour celle-ci" }, 409);
  const n = await env.DB.prepare("SELECT COUNT(*) AS n FROM votes WHERE correction_id = ?").bind(id).first();
  return json({ ok: true, votes: n.n });
}

async function mesVotes(request, env) {
  const qui = await viewer(request, env);
  if (!qui) return json({ erreur: "non connecté" }, 401);
  const { results } = await env.DB.prepare("SELECT correction_id FROM votes WHERE votant_id = ?").bind(qui.id).all();
  return json({ login: qui.login, votes: (results || []).map(r => r.correction_id) });
}

// Le bot envoie la liste complète de la semaine : on remplace celle de la base (les votes restent).
async function recevoirCorrections(request, env) {
  if (!cleBot(request, env)) return json({ erreur: "clé du bot invalide" }, 403);
  const corps = await request.json();
  const semaine = Number(corps.semaine) || 0;
  const liste = Array.isArray(corps.corrections) ? corps.corrections.slice(0, 500) : [];
  const ops = [
    env.DB.prepare("INSERT OR REPLACE INTO etat (cle, valeur) VALUES ('semaine', ?)").bind(String(semaine)),
    env.DB.prepare("DELETE FROM corrections WHERE semaine = ?").bind(semaine),
  ];
  for (const c of liste) {
    ops.push(env.DB.prepare(
      "INSERT OR REPLACE INTO corrections (id, viewer, message, reponse, correction, par, par_id, corrige_le, semaine) " +
      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")
      .bind(Number(c.id), String(c.viewer || "").slice(0, 40), String(c.message || "").slice(0, 500),
            String(c.reponse || "").slice(0, 500), String(c.correction || "").slice(0, 500),
            String(c.par || "").slice(0, 40), String(c.par_id || ""), Number(c.corrige_le) || 0, semaine));
  }
  await env.DB.batch(ops);
  return json({ ok: true, corrections: liste.length });
}

async function donnerVotes(request, env) {
  if (!cleBot(request, env)) return json({ erreur: "clé du bot invalide" }, 403);
  const depuis = Number(new URL(request.url).searchParams.get("depuis")) || 0;
  const { results } = await env.DB.prepare(
    "SELECT id, correction_id, votant_id, votant, cree_le FROM votes WHERE id > ? ORDER BY id LIMIT 1000").bind(depuis).all();
  return json({ votes: results || [] });
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const m = request.method;
    try {
      if (m === "GET" && url.pathname === "/") return new Response(PAGE, { headers: { "Content-Type": "text/html; charset=utf-8" } });
      if (m === "GET" && url.pathname === "/config.json") return json({ client_id: env.TWITCH_CLIENT_ID || "" });
      if (url.pathname.startsWith("/api/")) await mettreAJourBase(env);
      if (m === "GET" && url.pathname === "/api/corrections") return json(await corrections(env));
      if (m === "GET" && url.pathname === "/api/mes-votes") return mesVotes(request, env);
      if (m === "POST" && url.pathname === "/api/vote") return voter(request, env);
      if (m === "POST" && url.pathname === "/api/bot/corrections") return recevoirCorrections(request, env);
      if (m === "GET" && url.pathname === "/api/bot/votes") return donnerVotes(request, env);
      return json({ erreur: "introuvable" }, 404);
    } catch (e) {
      return json({ erreur: "erreur du serveur" }, 500);
    }
  },
};

// ---------------------------------------------------------------- la page ----------------------------------------
const PAGE = `<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Corrections de Dantekos · votes</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Barlow+Semi+Condensed:ital,wght@0,400;0,600;0,700;1,600;1,700;1,800&display=swap" rel="stylesheet">
<style>
  :root { --fond: #04110d; --surface: #0a2019; --surface2: #0f2c22; --ligne: #1c4234; --texte: #eef4f1; --doux: #93b0a4;
    --or: #e8a317; --or2: #f5c451; --bleu: #3b82f6; --vert: #10b981; --violet: #9146ff;
    --titre: Bahnschrift, "Barlow Semi Condensed", "Segoe UI", sans-serif;
    --coupe: polygon(0 0, calc(100% - 14px) 0, 100% 14px, 100% 100%, 0 100%); }
  * { box-sizing: border-box; }
  body { margin: 0; min-height: 100vh; color: var(--texte); font-family: var(--titre);
    background: radial-gradient(1000px 500px at 85% -10%, rgba(16,185,129,.12), transparent 60%),
                radial-gradient(800px 500px at -10% 110%, rgba(232,163,23,.08), transparent 60%), var(--fond); }
  .page { max-width: 880px; margin: 0 auto; padding: 28px 16px 60px; }
  header { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; margin-bottom: 22px; }
  header svg { width: 58px; height: 40px; flex: none; }
  h1 { margin: 0; font-size: clamp(26px, 5vw, 36px); font-style: italic; font-weight: 800; letter-spacing: .02em; line-height: 1.05; }
  h1 span { color: var(--or); }
  .compte { margin-left: auto; display: flex; align-items: center; gap: 10px; font-size: 15px; color: var(--doux); flex-wrap: wrap; justify-content: flex-end; }
  .compte .securite { flex-basis: 100%; text-align: right; font-size: 13px; color: var(--doux); margin-top: 2px; }
  @media (max-width: 560px) { .compte { margin-left: 0; justify-content: flex-start; } .compte .securite { text-align: left; } }
  .intro { color: var(--doux); font-size: 17px; line-height: 1.5; margin: 0 0 22px; }
  .intro b { color: var(--texte); }
  .btn { cursor: pointer; border: 0; padding: 10px 18px; font: inherit; font-weight: 700; font-style: italic; letter-spacing: .04em;
    background: var(--or); color: #1b1306; clip-path: polygon(8px 0, 100% 0, calc(100% - 8px) 100%, 0 100%); white-space: nowrap; }
  .btn:hover { filter: brightness(1.1); } .btn:disabled { opacity: .45; cursor: default; filter: none; }
  .btn.twitch { background: var(--violet); color: #fff; }
  .btn.fantome { background: transparent; color: var(--doux); box-shadow: inset 0 0 0 1px var(--ligne); }
  .podium { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin-bottom: 26px; }
  .podium div { background: linear-gradient(180deg, var(--surface2), var(--surface)); border: 1px solid var(--ligne); padding: 12px;
    text-align: center; clip-path: var(--coupe); }
  .podium b { display: block; color: var(--or); font-size: 26px; font-style: italic; line-height: 1; }
  .podium span { font-size: 18px; font-weight: 700; font-style: italic; word-break: break-word; }
  .podium small { display: block; color: var(--doux); font-size: 13px; margin-top: 2px; }
  .barre { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-bottom: 12px; flex-wrap: wrap; }
  .barre h2 { margin: 0; font-size: 15px; letter-spacing: .16em; color: var(--or); font-style: italic; text-transform: uppercase; }
  .tri button { background: none; border: 0; color: var(--doux); font: inherit; font-weight: 700; font-style: italic; cursor: pointer; padding: 4px 8px; }
  .tri button.on { color: var(--texte); box-shadow: inset 0 -2px 0 var(--or); }
  .carte { background: linear-gradient(180deg, var(--surface2), var(--surface)); border: 1px solid var(--ligne); padding: 16px 18px;
    margin-bottom: 12px; clip-path: var(--coupe); display: grid; grid-template-columns: 1fr auto; gap: 14px; align-items: center; }
  .question { font-size: 15px; line-height: 1.45; margin-bottom: 8px; padding-left: 10px; border-left: 2px solid var(--ligne);
    white-space: pre-line; overflow-wrap: anywhere; }
  .question b { color: var(--or2); font-style: italic; }
  .dit { color: var(--doux); font-size: 15px; line-height: 1.45; overflow-wrap: anywhere; }
  .dit s { text-decoration-color: rgba(239,68,68,.7); }
  .corr { font-size: 19px; font-weight: 600; line-height: 1.4; margin-top: 6px; }
  .par { color: var(--doux); font-size: 14px; margin-top: 6px; }
  .par b { color: var(--or2); font-style: italic; }
  .voix { text-align: center; min-width: 92px; }
  .voix .n { font-size: 28px; font-weight: 800; font-style: italic; color: var(--or); line-height: 1; }
  .voix .l { font-size: 12px; color: var(--doux); margin-bottom: 8px; }
  .vote.ok { background: var(--vert); color: #04110d; }
  .vide { color: var(--doux); font-style: italic; text-align: center; padding: 30px 0; }
  .toast { position: fixed; left: 50%; bottom: 22px; transform: translateX(-50%); background: var(--surface2); border: 1px solid var(--ligne);
    border-left: 3px solid var(--vert); padding: 10px 16px; display: none; max-width: 90vw; }
  .toast.erreur { border-left-color: #ef4444; }
  @media (max-width: 560px) { .carte { grid-template-columns: 1fr; } .voix { display: flex; align-items: center; gap: 12px; text-align: left; }
    .voix .l { margin: 0; } .podium span { font-size: 15px; } }
</style>
</head>
<body>
<div class="page">
  <header>
    <svg viewBox="0 0 462 320" aria-hidden="true">
      <polygon points="196.284,0 462.284,0 435.772,39.2 341.972,39.2 296.056,299.6 253.4,319.2 302.772,39.2 189.372,39.2" fill="#2563eb"/>
      <path d="M56.284 0 L260.402 0 L333.282 88.481 L308.202 230.719 L204.119 319.2 L0 319.2 Z M88.572 39.2 L46.112 280 L194.793 280 L271.865 214.481 L291.219 104.719 L237.253 39.2 Z" fill="#e8a317"/>
      <path d="M189.372 39.2 L196.284 0 L260.402 0 L292.69 39.2 L237.253 39.2 Z M291.219 104.719 L300.994 49.281 L333.282 88.481 L308.202 230.719 L262.09 269.919 L271.865 214.481 Z" fill="#10b981"/>
    </svg>
    <h1>Les corrections<br><span>de la semaine</span></h1>
    <div class="compte" id="compte"></div>
  </header>
  <p class="intro">Dantekos, le bot de la chaîne <b>dantekfr</b>, apprend de vos corrections. Pour chacune : le message du
    viewer, ce que Dantekos a répondu, puis la correction. Votez pour les meilleures :
    <b>un vote par correction</b>, pas pour la vôtre. Le <b>top 3 des correcteurs</b> est annoncé en live le lundi.</p>
  <div class="podium" id="podium"></div>
  <div class="barre"><h2>Toutes les corrections</h2>
    <div class="tri"><button data-tri="votes" class="on">Les plus votées</button><button data-tri="recentes">Les plus récentes</button></div></div>
  <div id="liste"><div class="vide">Chargement…</div></div>
</div>
<div class="toast" id="toast"></div>
<script>
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  let jeton = null, login = "", mesVotes = new Set(), donnees = [], tri = "votes", clientId = "";
  const config = async () => clientId || (clientId = (await (await fetch("/config.json")).json()).client_id);
  try { jeton = sessionStorage.getItem("jeton"); } catch (e) {}
  // retour de la connexion Twitch : le jeton arrive dans l'adresse (#access_token=…)
  if (location.hash.includes("access_token")) {
    const h = new URLSearchParams(location.hash.slice(1));
    let attendu = null; try { attendu = sessionStorage.getItem("etat"); } catch (e) {}
    if (h.get("state") && h.get("state") === attendu) { jeton = h.get("access_token"); try { sessionStorage.setItem("jeton", jeton); } catch (e) {} }
    history.replaceState(null, "", location.pathname);
  }
  function toast(t, erreur) {
    const d = $("toast"); d.textContent = t; d.className = "toast" + (erreur ? " erreur" : ""); d.style.display = "block";
    clearTimeout(toast.m); toast.m = setTimeout(() => d.style.display = "none", 3500);
  }
  async function connexion() {
    const client_id = await config();
    const etat = crypto.randomUUID(); try { sessionStorage.setItem("etat", etat); } catch (e) {}
    const p = new URLSearchParams({ response_type: "token", client_id, redirect_uri: location.origin + "/", scope: "", state: etat });
    location.href = "https://id.twitch.tv/oauth2/authorize?" + p;
  }
  async function deconnexion(annuler = true) {
    const ancien = jeton;
    jeton = null; login = ""; mesVotes = new Set(); try { sessionStorage.removeItem("jeton"); } catch (e) {}
    afficher();
    if (annuler && ancien) {  // révocation officielle chez Twitch
      try { await fetch("https://id.twitch.tv/oauth2/revoke", { method: "POST", mode: "no-cors",
        body: new URLSearchParams({ client_id: await config(), token: ancien }) }); } catch (e) {}
      toast("Déconnecté : l'accès est annulé chez Twitch.");
    }
  }
  function compte() {
    $("compte").innerHTML = jeton && login
      ? \`connecté : <b style="color:var(--texte)">\${esc(login)}</b> <button class="btn fantome" id="deco">Déconnexion</button>\`
      : \`<button class="btn twitch" id="co">Se connecter avec Twitch</button>
         <span class="securite">🔒 Connexion par Twitch : la page ne reçoit que ton pseudo, aucun accès à ton compte.</span>\`;
    if ($("co")) $("co").onclick = connexion;
    if ($("deco")) $("deco").onclick = () => deconnexion(true);
  }
  function afficher() {
    compte();
    const parCorrecteur = {};
    for (const c of donnees) (parCorrecteur[c.par] ??= { votes: 0, n: 0 }), parCorrecteur[c.par].votes += c.votes, parCorrecteur[c.par].n++;
    const top = Object.entries(parCorrecteur).sort((a, b) => b[1].votes - a[1].votes || b[1].n - a[1].n).slice(0, 3);
    $("podium").innerHTML = [0, 1, 2].map(i => top[i]
      ? \`<div><b>\${i + 1}</b><span>\${esc(top[i][0])}</span><small>\${top[i][1].votes} vote\${top[i][1].votes > 1 ? "s" : ""}</small></div>\`
      : \`<div><b>\${i + 1}</b><span style="color:var(--doux)">à prendre</span></div>\`).join("");
    const liste = [...donnees].sort(tri === "votes" ? (a, b) => b.votes - a.votes || b.corrige_le - a.corrige_le : (a, b) => b.corrige_le - a.corrige_le);
    $("liste").innerHTML = liste.length ? liste.map(c => {
      const deja = mesVotes.has(c.id), sienne = login && c.par.toLowerCase() === login.toLowerCase();
      const question = c.message ? \`<div class="question">💬 <b>\${esc(c.viewer || "un viewer")}</b> : \${esc(c.message)}</div>\` : "";
      return \`<div class="carte"><div>\${question}<div class="dit">Dantekos a répondu : <s>\${esc(c.reponse)}</s></div>
        <div class="corr">\${esc(c.correction)}</div><div class="par">corrigé par <b>\${esc(c.par)}</b></div></div>
        <div class="voix"><div><div class="n">\${c.votes}</div><div class="l">vote\${c.votes > 1 ? "s" : ""}</div></div>
          <button class="btn vote \${deja ? "ok" : ""}" data-id="\${c.id}" \${deja || sienne ? "disabled" : ""}>\${deja ? "✓ Voté" : sienne ? "La tienne" : "Voter"}</button></div></div>\`;
    }).join("") : \`<div class="vide">Pas encore de correction cette semaine. Corrige Dantekos dans le chat : « Répondre » à son message + !corrige</div>\`;
  }
  async function charger() {
    try { donnees = (await (await fetch("/api/corrections")).json()).corrections || []; } catch (e) { donnees = []; }
    if (jeton) {
      const r = await fetch("/api/mes-votes", { headers: { Authorization: "Bearer " + jeton } });
      if (r.ok) { const j = await r.json(); login = j.login; mesVotes = new Set(j.votes); } else { deconnexion(false); return; }
    }
    afficher();
  }
  document.addEventListener("click", async e => {
    const b = e.target.closest(".vote"); if (!b) { const t = e.target.closest("[data-tri]");
      if (t) { tri = t.dataset.tri; document.querySelectorAll("[data-tri]").forEach(x => x.classList.toggle("on", x === t)); afficher(); } return; }
    if (!jeton) { connexion(); return; }
    b.disabled = true;
    const r = await fetch("/api/vote", { method: "POST", headers: { Authorization: "Bearer " + jeton, "Content-Type": "application/json" },
      body: JSON.stringify({ id: Number(b.dataset.id) }) });
    const j = await r.json().catch(() => ({}));
    if (r.ok) { mesVotes.add(Number(b.dataset.id)); const c = donnees.find(x => x.id === Number(b.dataset.id)); if (c) c.votes = j.votes; toast("Vote enregistré, merci !"); afficher(); }
    else { toast(j.erreur || "vote impossible", true); if (r.status === 401) deconnexion(false); else b.disabled = false; }
  });
  charger(); setInterval(charger, 60000);
</script>
</body>
</html>`;
