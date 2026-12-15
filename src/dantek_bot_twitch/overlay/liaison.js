// Connexion commune des pages de l'overlay au bot (15/12/2026).
// WebSocket d'abord : le navigateur d'OBS n'ouvre que 6 connexions HTTP par adresse, toutes sources confondues, et
// chaque flux SSE (/overlay/evenements) en gardait une en permanence (chat disparu les 01/12 et 14/12). Les WebSockets
// ne comptent pas dans cette limite. Si le WebSocket n'arrive jamais à s'ouvrir (2 échecs de suite), la page repasse
// sur l'ancien flux SSE, qui marche toujours.
//
//   Liaison({ page, ouverte(), message(m), etat(ok) })
//   ouverte : à chaque (re)connexion (pour relire /overlay/etat) ; message : chaque événement du bot (pas les pings) ;
//   etat(true/false) : liaison vivante ou coupée (panneau Tekia).
(function () {
  window.Liaison = function (o) {
    const page = o.page ? "?page=" + encodeURIComponent(o.page) : "";
    const ouverte = o.ouverte || (() => {}), message = o.message || (() => {}), etat = o.etat || (() => {});
    let ws = null, es = null, vu = Date.now(), echecs = 0, sse = false, minuterie = null;

    const vivant = () => { vu = Date.now(); etat(true); };
    const recu = brut => {
      vivant();
      let m; try { m = JSON.parse(brut); } catch (_) { return; }
      if (m.type !== "ping") message(m);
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
})();
