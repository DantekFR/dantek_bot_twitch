// Connexion commune des pages de l'overlay au bot (15/12/2026).
// WebSocket d'abord : le navigateur d'OBS n'ouvre que 6 connexions HTTP par adresse, toutes sources confondues, et
// chaque flux SSE (/overlay/evenements) en gardait une en permanence (chat disparu les 01/12 et 14/12). Les WebSockets
// ne comptent pas dans cette limite. Si le WebSocket n'arrive jamais à s'ouvrir (2 échecs de suite), la page repasse
// sur l'ancien flux SSE, qui marche toujours.
//
//   Liaison({ page, ouverte(), message(m), etat(ok) })
//   ouverte : à chaque (re)connexion (pour relire /overlay/etat) ; message : chaque événement du bot (pas les pings) ;
//   etat(true/false) : liaison vivante ou coupée (panneau Tekia).
//
// Page assemblée (/overlay/tout, une seule source OBS pour toutes les scènes) : ses cadres (chat, derniers, fumée…)
// ne se connectent pas eux-mêmes, ils s'abonnent à la liaison unique de la page qui les contient (LiaisonCommune).
// Le bot regroupe les messages du chat quand il s'emballe : {"type": "lot", "evenements": [...]} est déplié ici.
(function () {
  window.Liaison = function (o) {
    // dans un cadre de la page assemblée : pas de connexion à soi, on écoute celle de la page
    if (window.parent !== window) {
      try {
        const commune = window.parent.LiaisonCommune;
        if (commune) {
          const abo = commune.abonner(o, window);
          addEventListener("pagehide", () => abo.fermer());
          return abo;
        }
      } catch (_) { /* autre origine : connexion normale */ }
    }

    const page = o.page ? "?page=" + encodeURIComponent(o.page) : "";
    const ouverte = o.ouverte || (() => {}), message = o.message || (() => {}), etat = o.etat || (() => {});
    let ws = null, es = null, vu = Date.now(), echecs = 0, sse = false, minuterie = null;

    const vivant = () => { vu = Date.now(); etat(true); };
    const recu = brut => {
      vivant();
      let m; try { m = JSON.parse(brut); } catch (_) { return; }
      if (m.type === "ping") return;
      if (m.type === "lot") (m.evenements || []).forEach(x => message(x));
      else message(m);
    };
    const fermer = () => {
      if (ws) { const w = ws; ws = null; w.onclose = w.onerror = null; try { w.close(); } catch (_) {} }
      if (es) { es.close(); es = null; }
    };
    const relancer = () => {
      fermer(); etat(false);
      clearTimeout(minuterie); minuterie = setTimeout(connecter, 3000);
    };

    function connecter() {
      fermer(); vu = Date.now();
      if (sse) {
        es = new EventSource("/overlay/evenements" + page);
        es.onopen = () => { vivant(); ouverte(); };
        es.addEventListener("ping", vivant);
        es.onmessage = e => recu(e.data);
        const ceLui = es;
        es.onerror = () => { if (es === ceLui) relancer(); };
        return;
      }
      const w = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/overlay/ws" + page);
      ws = w;
      let ouvert = false;
      w.onopen = () => { ouvert = true; echecs = 0; vivant(); ouverte(); };
      w.onmessage = e => recu(e.data);
      w.onclose = () => {
        if (ws !== w) return;
        if (!ouvert && ++echecs >= 2) sse = true;  // le WebSocket ne passe pas : on garde l'ancien flux
        relancer();
      };
      w.onerror = () => {};  // onclose suit toujours
    }

    // Le bot envoie un « ping » toutes les 15 s. Rien pendant 40 s : la connexion est morte même si le navigateur la
    // croit ouverte (câble ou Wi-Fi coupé) ; on la ferme pour libérer sa place et on en rouvre une.
    setInterval(() => { if (Date.now() - vu > 40000) relancer(); }, 10000);
    connecter();
    return { fermer };
  };

  // Liaison unique partagée par les cadres d'une page (/overlay/tout). Un cadre retiré de la page est oublié ; une
  // erreur dans le code d'un cadre ne le désabonne pas (comme avec sa propre connexion, l'événement suivant arrive).
  window.LiaisonCommune_creer = function (page) {
    const abonnes = new Map();   // abonné → fenêtre du cadre
    let ouvert = false;
    const mort = w => { try { return !w || w.closed || !w.frameElement || !w.frameElement.isConnected; } catch (_) { return true; } };
    const chacun = (cle, ...args) => abonnes.forEach((w, a) => {
      if (mort(w)) { abonnes.delete(a); return; }
      try { if (a[cle]) a[cle](...args); } catch (e) { console.error("overlay : cadre", e); }
    });
    window.LiaisonCommune = {
      abonner(o, w) {
        abonnes.set(o, w);
        if (ouvert) setTimeout(() => { try { o.etat && o.etat(true); o.ouverte && o.ouverte(); } catch (_) {} }, 0);
        return { fermer: () => abonnes.delete(o) };
      },
      nombre: () => abonnes.size,   // cadres abonnés (contrôle)
    };
    Liaison({
      page,
      ouverte: () => { ouvert = true; chacun("ouverte"); },
      message: m => chacun("message", m),
      etat: ok => { if (!ok) ouvert = false; chacun("etat", ok); },
    });
  };
})();
