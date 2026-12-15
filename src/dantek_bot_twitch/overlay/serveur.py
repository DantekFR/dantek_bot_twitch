"""Page d'overlay servie par le bot, affichée dans OBS en source navigateur.

Activé par OVERLAY=1 dans .env :
  OVERLAY_HOTE=0.0.0.0   OVERLAY_PORT=8790
Dans OBS (PC fixe) : source navigateur 1920x1080, URL http://<IP du portable>:8790/overlay?univers=auto
  ?univers=gaming|dev|auto   accent or ou bleu (le gamedev passe en dev) ; auto = selon la catégorie Twitch de la
                         chaîne (OVERLAY_CATEGORIES_DEV, séparées par des virgules), la page suit les changements
  ?elements=alertes,carte   ce que la source affiche (par défaut) ; ?son=0 : alertes muettes
  ?elements=chat,derniers   scène DISCUSSION : chat permanent (à droite) + derniers follow / sub / sub offert qui tournent
                         (gardés dans data/overlay_derniers.json : ils survivent au redémarrage du bot)
  ?elements=chat&chat=ephemere   autres scènes : le chat sans fond, chaque message s'efface au bout de 15 s
  &seul=1                petite source à placer dans chaque scène (chat 340x460, derniers 440x150)
  ?demo=1 (image figée) ou ?demo=anime (boucle) pour régler la source ; /overlay/test?genre=raid&nom=X&nombre=42
Le bot pousse les événements en direct (Server-Sent Events) : la page n'a rien à interroger.
Réseau local seulement : ne jamais ouvrir ce port sur Internet.
"""

import re
import asyncio
import json

import aiohttp
import logging
import os
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp import web

LOGGER = logging.getLogger("Overlay")
PAGE = Path(__file__).with_name("page.html")
TEKIA = Path(__file__).with_name("tekia.html")  # panneau privé de DanTek : ce que fait Tekia (dock OBS)
FUMEE = Path(__file__).with_name("fumee.html")  # fumée au-dessus de la tête (source avec la caméra)
TOUT = Path(__file__).with_name("tout.html")  # page assemblée : une seule source OBS pour toutes les scènes
DISPOSITION = Path(__file__).with_name("disposition.json")  # où va chaque élément, scène par scène
LIAISON = Path(__file__).with_name("liaison.js")  # connexion commune des pages (WebSocket, secours SSE)
MEDIA = Path(__file__).with_name("media")  # GSAP, plaques d'alerte EffectCraft (WebM alpha), bruitages
PARIS = ZoneInfo("Europe/Paris")
CATEGORIES_DEV = "Software and Game Development,Science & Technology"
# Catégories « neutres » : ni jeu ni dev, le live garde son univers d'avant (09/12 au matin, live dev passé en
# Just Chatting à 13 h 26 : fenêtre jaune de jeu, voix du Deck et relance « il joue comment DanTek » en plein dev)
CATEGORIES_NEUTRES = "Just Chatting"


def categories_neutres() -> set[str]:
    return {c.strip().lower() for c in os.getenv("OVERLAY_CATEGORIES_NEUTRES", CATEGORIES_NEUTRES).split(",")
            if c.strip()}
# badges « liés à la chaîne » affichés à côté du pseudo (demande de DanTek, 04/12) : pas les badges globaux
# (Prime, Turbo, événements Twitch…)
BADGES_CHAINE = {"broadcaster", "lead_moderator", "moderator", "vip", "founder", "subscriber", "bits",
                 "sub-gifter", "artist-badge"}
DELAI_EVENEMENT_FOLLOW = 300   # s : un follow plus récent est laissé à l'événement EventSub (alerte), pas au rattrapage


def _horodatage(iso: str | None) -> float | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def nouveaux_follows(storage, followers: list[dict], maintenant: float, delai: float = DELAI_EVENEMENT_FOLLOW) -> list[dict]:
    """Rattrapage anti-refollow : parmi les followers renvoyés par Twitch (du plus récent au plus ancien), ceux que le
    bot n'a JAMAIS vus (un refollow est déjà connu) et suivis depuis plus de `delai` secondes (les plus récents
    arrivent par l'événement de follow, qui s'occupe de l'alerte : on ne les lui vole pas)."""
    out = []
    for d in followers:
        uid = d.get("user_id")
        if not uid or storage.follow_deja_vu(uid):
            continue
        t = _horodatage(d.get("followed_at"))
        if t is not None and maintenant - t < delai:
            continue
        out.append(d)
    return out


def debut_semaine(maintenant: datetime | None = None) -> int:
    """Lundi 00:00 (heure de Paris) de la semaine en cours, en horodatage Unix : les corrections de la semaine partent de là."""
    m = (maintenant or datetime.now(PARIS)).astimezone(PARIS)
    lundi = (m - timedelta(days=m.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(lundi.timestamp())


class Overlay:
    def __init__(self, bot, hote: str = "0.0.0.0", port: int = 8790):
        self.bot = bot
        self.hote, self.port = hote, int(port)
        self._abonnes: set[asyncio.Queue] = set()
        self._pages_fumee: set[asyncio.Queue] = set()
        self._pages_ws: set[asyncio.Queue] = set()
        self._lot_chat: list[dict] = []  # messages du chat en attente d'envoi groupé (LOT_CHAT_S)
        self._envoi_lot: asyncio.TimerHandle | None = None  # pages reliées en WebSocket (les autres sont en SSE)  # sources « FUMEE » (overlay/fumee.html) connectées
        self._runner: web.AppRunner | None = None
        self._tache_follow: asyncio.Task | None = None
        self._chat: deque = deque(maxlen=30)   # derniers messages : une page rechargée retrouve le chat
        self.emotes: dict[str, str] = {}       # "code" -> id Twitch (chargé par le bot, voir fetch_emotes)
        self.badges: dict[str, str] = {}       # "set_id/version" -> image (chargé par le bot, voir fetch_badges)
        self._fichier_derniers = self._chemin_derniers()
        self.derniers = self._lire_derniers()
        self.categories_dev = {c.strip().lower() for c in os.getenv("OVERLAY_CATEGORIES_DEV", CATEGORIES_DEV).split(",")
                               if c.strip()}
        self._dernier_univers = "gaming"

    def univers(self) -> str:
        """« dev » si la catégorie de la chaîne (ou du live) est une catégorie dev, sinon « gaming ».
        Catégorie neutre (Just Chatting) : l'univers d'avant est gardé."""
        live = getattr(self.bot, "live", None)
        cat = (getattr(self.bot, "categorie_chaine", "") or getattr(live, "category", "") or "").strip().lower()
        if cat in categories_neutres():
            return self._dernier_univers
        self._dernier_univers = "dev" if cat in self.categories_dev else "gaming"
        return self._dernier_univers

    def neutre(self) -> bool:
        """Vrai en catégorie neutre (Just Chatting) : pas de jeu en cours."""
        live = getattr(self.bot, "live", None)
        cat = (getattr(self.bot, "categorie_chaine", "") or getattr(live, "category", "") or "").strip().lower()
        return cat in categories_neutres()

    # --- scène DISCUSSION : derniers follow / sub / sub offert, chat ---

    def _chemin_derniers(self) -> Path | None:
        dossier = getattr(getattr(self.bot, "config", None), "data_dir", None)
        return Path(dossier) / "overlay_derniers.json" if dossier else None

    def _lire_derniers(self) -> dict:
        try:
            d = json.loads(self._fichier_derniers.read_text(encoding="utf-8")) if self._fichier_derniers else {}
            return {k: v for k, v in d.items() if k in ("follow", "sub", "cadeau") and isinstance(v, dict)}
        except (OSError, ValueError):
            return {}

    def noter_dernier(self, genre: str, nom: str, **details) -> None:
        """follow, sub (resub compris) ou cadeau : retenu, enregistré et envoyé aux pages."""
        cle = {"follow": "follow", "sub": "sub", "resub": "sub", "cadeau": "cadeau"}.get(genre)
        if not cle or not nom:
            return
        self.derniers[cle] = {"nom": str(nom)[:25], **{k: int(v) for k, v in details.items() if k in ("mois", "nombre")}}
        if self._fichier_derniers:
            try:
                self._fichier_derniers.write_text(json.dumps(self.derniers, ensure_ascii=False), encoding="utf-8")
            except OSError as exc:
                LOGGER.debug("Derniers non enregistrés : %s", exc)
        self.diffuser("derniers", derniers=self.derniers)

    async def _followers_twitch(self, tout: bool = False) -> list[dict] | None:
        """Followers de la chaîne, du plus récent au plus ancien (Helix /channels/followers, token streamer avec
        moderator:read:followers). tout=False : la première page (100) ; tout=True : toutes les pages."""
        store, cfg = getattr(self.bot, "token_store", None), getattr(self.bot, "config", None)
        token = ((store.get("streamer") or {}).get("access_token") if store else None)
        if not token or cfg is None:
            return None
        data, apres = [], None
        try:
            async with aiohttp.ClientSession() as session:
                while True:
                    params = {"broadcaster_id": cfg.owner_id, "first": 100}
                    if apres:
                        params["after"] = apres
                    async with session.get("https://api.twitch.tv/helix/channels/followers", params=params,
                                           headers={"Authorization": f"Bearer {token}", "Client-Id": cfg.twitch_client_id},
                                           timeout=aiohttp.ClientTimeout(total=8)) as resp:
                        if resp.status != 200:
                            LOGGER.info("Followers Twitch : HTTP %s", resp.status)
                            return None
                        page = await resp.json()
                    data += page.get("data") or []
                    apres = (page.get("pagination") or {}).get("cursor")
                    if not tout or not apres:
                        return data
        except Exception as exc:
            LOGGER.debug("Followers Twitch : %s", exc)
            return None

    async def dernier_follow_twitch(self) -> None:
        """Rattrape les follows arrivés pendant que le bot était coupé (« dernier follow » de l'overlay).
        Anti-refollow : avec la mémoire du bot, seul un VRAI nouveau follower (jamais vu) devient « dernier follow » ;
        au tout premier lancement, tous les followers actuels sont retenus. (Twitch ne donne pas de « dernier sub » :
        sub et sub offert viennent des événements, gardés dans overlay_derniers.json.)"""
        storage = getattr(self.bot, "storage", None)
        premier_remplissage = storage is not None and storage.follows_vus_vide()
        data = await self._followers_twitch(tout=premier_remplissage)
        if not data:
            return
        if storage is None:   # sans mémoire : comportement d'origine (le plus récent)
            nouveaux = data[:1]
        elif premier_remplissage:
            n = storage.noter_follows_vus(d.get("user_id") for d in data if d.get("user_id"))
            LOGGER.info("Anti-refollow : %d followers actuels retenus.", n)
            nouveaux = data[:1]
        else:
            nouveaux = nouveaux_follows(storage, data, time.time())
            storage.noter_follows_vus(d["user_id"] for d in nouveaux)
        nom = nouveaux[0].get("user_name") or nouveaux[0].get("user_login") if nouveaux else None
        if nom and (self.derniers.get("follow") or {}).get("nom") != nom:
            self.noter_dernier("follow", nom)
            LOGGER.info("Dernier follow (Twitch) : %s", nom)

    async def _boucle_follow(self) -> None:
        while True:
            await self.dernier_follow_twitch()
            await asyncio.sleep(600)

    def chat(self, id_: str, auteur_id: str, nom: str, couleur: str, morceaux: list[dict], source: str = "",
             badges=()) -> None:
        """Message du chat affiché dans la scène DISCUSSION. morceaux : [{"t": texte} | {"e": id d'emote}]
        source : chaîne d'origine d'un message du chat partagé (vide pour les messages de la chaîne).
        badges : ["set_id/version", ...] ; seuls ceux liés à la chaîne sont affichés (voir BADGES_CHAINE)."""
        m = {"id": id_, "auteur_id": auteur_id, "nom": str(nom)[:25], "couleur": couleur, "morceaux": morceaux[:60],
             "source": str(source)[:25], "badges": self.images_badges(badges), "recu": round(time.time())}
        self._chat.append(m)
        self.diffuser("chat", **m)

    def images_badges(self, badges) -> list[str]:
        """Badges liés à la chaîne (rôle, abonnement, bits…) -> images, dans l'ordre de Twitch, 3 au plus."""
        out = []
        for cle in badges or ():
            if str(cle).split("/")[0] in BADGES_CHAINE and (img := self.badges.get(str(cle))):
                out.append(img)
        return out[:3]

    def chat_recent(self, maintenant: float | None = None) -> list[dict]:
        """Messages rendus à une page (re)chargée : seulement ceux du live en cours (08/12 au soir : le panneau CHAT
        montrait les messages et le !raid du live du matin, gardés en mémoire par le bot lancé à 10 h).
        Pendant un live : depuis 15 min avant son début ; hors live (préparation) : les 3 dernières heures."""
        maintenant = time.time() if maintenant is None else maintenant
        depuis = maintenant - 3 * 3600
        debut = getattr(getattr(self.bot, "live", None), "started_at", None)
        if debut is not None:
            depuis = max(depuis, debut.timestamp() - 15 * 60) if maintenant - debut.timestamp() < 3 * 3600 \
                else debut.timestamp() - 15 * 60
        return [m for m in self._chat if m.get("recu", 0) >= depuis]

    def chat_retire(self, message_id: str = "", auteur_id: str = "", tout: bool = False) -> None:
        """Modération : un message supprimé, un viewer banni / exclu, ou le chat vidé disparaissent aussi de l'écran."""
        garder = [m for m in self._chat if not (tout or (message_id and m["id"] == message_id)
                                                or (auteur_id and m["auteur_id"] == auteur_id))]
        self._chat.clear()
        self._chat.extend(garder)
        self.diffuser("chat_retire", id=message_id, auteur_id=auteur_id, tout=tout)

    LOT_CHAT_S = 0.15

    def diffuser(self, type_: str, **donnees) -> None:
        """Envoie un événement à toutes les pages ouvertes (sans attendre).
        Les messages du chat partent groupés toutes les LOT_CHAT_S (15/12/2026 : plus de monde = chat qui s'emballe ;
        un envoi par salve au lieu d'un par message, pour chaque page). Tout autre événement fait d'abord partir le lot
        en attente : l'ordre est gardé (un message retiré par la modération arrive après le message lui-même)."""
        evt = {"type": type_, **donnees}
        if type_ == "chat":
            try:
                boucle = asyncio.get_running_loop()
            except RuntimeError:
                boucle = None
            if boucle is not None:
                self._lot_chat.append(evt)
                if self._envoi_lot is None:
                    self._envoi_lot = boucle.call_later(self.LOT_CHAT_S, self._vider_lot)
                return
        self._vider_lot()
        self._envoyer(evt)

    def _vider_lot(self) -> None:
        if self._envoi_lot is not None:
            self._envoi_lot.cancel()
            self._envoi_lot = None
        lot, self._lot_chat = self._lot_chat, []
        if len(lot) == 1:
            self._envoyer(lot[0])
        elif lot:
            self._envoyer({"type": "lot", "evenements": lot})

    def _envoyer(self, evt: dict) -> None:
        msg = json.dumps(evt, ensure_ascii=False)
        for q in list(self._abonnes):
            if q.qsize() < 50:
                q.put_nowait(msg)

    def tekia(self, etape: str, texte: str = "", **details) -> None:
        """Panneau privé de DanTek (/overlay/tekia, dock OBS, jamais sur le stream) : où en est Tekia après une
        question à la voix (13/12/2026 : le 10/12, 32 s sans rien voir, il a cru qu'elle avait planté).
        etape : ecoute, rien, reflechit, voix, parle, commande, erreur."""
        self.diffuser("tekia", etape=etape, texte=str(texte)[:300], **details)

    def fumee(self, auteur: str = "") -> None:
        """Fumée au-dessus de la tête du streamer (overlay/fumee.html)."""
        self.diffuser("fumee", auteur=str(auteur)[:25])

    def parle(self, texte: str, duree_s: float, mode: str = "", auteur: str = "", question: str = "",
              apercu: bool = False) -> None:
        """Fenêtre « Dantekos parle » (terminal en dev, boîte de dialogue RPG en gaming), au rythme de la voix.
        mode : repondre (question payée en points), lire (« Dantekos lit ton message »), oral (DanTek au micro)."""
        extra = {k: v for k, v in (("mode", mode), ("auteur", auteur), ("question", question[:200]), ("apercu", apercu)) if v}
        morceaux = self.morceaux_emotes(texte)
        if any("e" in m for m in morceaux):
            extra["morceaux"] = morceaux
        self.diffuser("parle", texte=texte, duree=round(max(0.5, duree_s), 2), **extra)

    def morceaux_emotes(self, texte: str) -> list[dict]:
        """Texte -> [{"t": texte} | {"e": id, "t": code}] : les codes d'emotes connus (mots entiers) deviennent des images
        dans la fenêtre de Tekia, comme dans le chat (08/12 : « dantekfLove » s'affichait en toutes lettres)."""
        out: list[dict] = []
        for bout in re.split(r"(\s+)", texte or ""):
            if not bout:
                continue
            if eid := self.emotes.get(bout):
                out.append({"e": eid, "t": bout})
            elif out and "e" not in out[-1]:
                out[-1]["t"] += bout
            else:
                out.append({"t": bout})
        return out

    GENRES = ("follow", "sub", "resub", "cadeau", "raid", "bits")

    def alerte(self, genre: str, nom: str, essai: bool = False, **details) -> None:
        """Alerte maison (follow, sub, resub, cadeau, raid, bits) : plaque EffectCraft + texte animé dans la page.
        essai : alerte de test (interface, /overlay/test) qui ne compte pas dans les « derniers »."""
        if genre in self.GENRES and nom:
            self.diffuser("alerte", genre=genre, nom=str(nom)[:25], **details)
            if not essai:
                self.noter_dernier(genre, nom, **details)

    # --- serveur web ---

    def app(self) -> web.Application:
        from dantek_bot_twitch.admin.api import Admin, filtre_ip

        app = web.Application(middlewares=[filtre_ip])
        app.router.add_get("/overlay", self._page)
        app.router.add_get("/overlay/", self._page)
        app.router.add_get("/overlay/evenements", self._evenements)
        app.router.add_get("/overlay/ws", self._ws)
        app.router.add_get("/overlay/liaison.js", self._liaison_js)
        app.router.add_get("/overlay/tout", self._page_tout)
        app.router.add_get("/overlay/disposition", self._disposition)
        app.router.add_get("/overlay/etat", self._etat)
        app.router.add_get("/overlay/test", self._test)
        app.router.add_get("/overlay/fumee", self._page_fumee)
        app.router.add_get("/overlay/tekia", self._page_tekia)
        app.router.add_post("/overlay/scene", self._scene)
        app.router.add_static("/overlay/media", MEDIA)
        Admin(self.bot, self).installer(app)  # interface de gestion : /admin
        return app

    @property
    def pages_ouvertes(self) -> int:
        """Nombre de pages connectées (sources OBS, aperçus de l'interface)."""
        return len(self._abonnes)

    @property
    def pages_ws(self) -> int:
        """Pages reliées en WebSocket : en live, toutes devraient l'être (sinon une page est repassée sur l'ancien flux)."""
        return len(self._pages_ws)

    @property
    def pages_fumee(self) -> int:
        """Nombre de sources « FUMEE » connectées (la récompense est remboursée s'il n'y en a aucune)."""
        return len(self._pages_fumee)

    def essai(self, p) -> str | None:
        """Alerte ou fenêtre d'essai (rien n'est envoyé au chat). Renvoie un message d'erreur, ou None si c'est parti."""
        genre = str(p.get("genre", "follow"))
        nom = str(p.get("nom") or "Viewer_Test")[:25]
        # aperçu seulement : seules les pages ouvertes avec ?apercu=1 (l'interface) l'affichent, pas OBS
        apercu = str(p.get("apercu", "")).lower() in ("1", "true", "oui")
        if genre in ("parle", "lire"):  # fenêtre « Dantekos parle » (terminal Kali / dialogue RPG), sans voix
            if genre == "lire":
                self.parle(str(p.get("texte") or "coucou le stream, bonne soirée à tous !"), 3.5, mode="lire", auteur=nom,
                           apercu=apercu)
            else:
                self.parle(str(p.get("texte") or "Ce soir c'est Sons of the Forest, en mode normal : on explore, on ne fait pas la course."),
                           5.0, mode="repondre", auteur=nom, question=str(p.get("question") or "c'est quoi le jeu ce soir ?"),
                           apercu=apercu)
            return None
        if genre == "fumee":  # fumée au-dessus de la tête, comme la récompense de points
            self.fumee(nom)
            return None
        if genre == "serie":  # série de visionnage lue par Dantekos (voix seulement, rien dans le chat)
            series = getattr(self.bot, "series", None)
            if series is None:
                return "séries de visionnage coupées (SERIES=0)"
            n = str(p.get("nombre", "") or "")
            t = asyncio.ensure_future(series.traiter(nom, int(n) if n.isdigit() else 15,
                                                     str(p.get("texte") or "Toujours là pour le live !")[:200],
                                                     essai=True))
            self._essais = getattr(self, "_essais", set())
            self._essais.add(t)
            t.add_done_callback(self._essais.discard)
            return None
        if genre not in self.GENRES:
            return f"genre parmi {', '.join(self.GENRES + ('parle', 'lire', 'fumee', 'serie'))}"
        details = {}
        for k in ("nombre", "mois"):
            v = str(p.get(k, "") or "")
            if v.isdigit():
                details[k] = min(int(v), 1_000_000)
        if apercu:
            details["apercu"] = True
        self.alerte(genre, nom, essai=True, **details)
        return None

    async def _test(self, request: web.Request) -> web.Response:
        """/overlay/test?genre=raid&nom=Moustik&nombre=42 : déclenche une alerte d'essai (rien n'est envoyé au chat)."""
        erreur = self.essai(request.query)
        if erreur:
            return web.json_response({"erreur": erreur}, status=400)
        return web.json_response({"ok": True, "genre": request.query.get("genre", "follow")})

    async def demarrer(self) -> None:
        # pas de journal d'accès : l'interface et les sources OBS interrogent sans arrêt, ça noierait le journal du bot
        self._runner = web.AppRunner(self.app(), access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, self.hote, self.port).start()
        LOGGER.info("Overlay prêt : http://%s:%d/overlay", self.hote, self.port)
        self._tache_follow = asyncio.create_task(self._boucle_follow())

    async def arreter(self) -> None:
        if self._tache_follow is not None:
            self._tache_follow.cancel()
        if self._runner is not None:
            await self._runner.cleanup()

    async def _page(self, request: web.Request) -> web.Response:
        return web.Response(text=PAGE.read_text(encoding="utf-8"), content_type="text/html",
                            headers={"Cache-Control": "no-store"})

    async def _scene(self, request: web.Request) -> web.Response:
        """Changement de scène signalé par la page d'overlay ouverte dans OBS (pub lancée à la pause)."""
        try:
            nom = str((await request.json()).get("nom") or "")[:100]
        except Exception:
            return web.json_response({"erreur": "JSON attendu : {\"nom\": \"PAUSE\"}"}, status=400)
        if nom:
            self.bot.scene_obs = nom  # pas de relance du chat sur la pause ni la fin (modules/relance.py)
        pubs = getattr(self.bot, "pubs", None)
        if pubs is not None and nom:
            pubs.scene(nom)
        return web.json_response({"ok": True})

    async def _page_tekia(self, request: web.Request) -> web.Response:
        return web.Response(text=TEKIA.read_text(encoding="utf-8"), content_type="text/html",
                            headers={"Cache-Control": "no-store"})

    async def _page_fumee(self, request: web.Request) -> web.Response:
        return web.Response(text=FUMEE.read_text(encoding="utf-8"), content_type="text/html",
                            headers={"Cache-Control": "no-store"})

    async def _etat(self, request: web.Request) -> web.Response:
        sondages = getattr(self.bot, "sondages", None)
        sondage = sondages.etat_overlay() if sondages is not None else None
        return web.json_response({"univers": self.univers(), "derniers": self.derniers, "chat": self.chat_recent(),
                                  "sondage": sondage if sondage and sondage.get("etat") == "en_cours" else None})

    async def _page_tout(self, request: web.Request) -> web.Response:
        return web.Response(text=TOUT.read_text(encoding="utf-8"), content_type="text/html",
                            headers={"Cache-Control": "no-store"})

    async def _disposition(self, request: web.Request) -> web.Response:
        return web.json_response(self.disposition(), headers={"Cache-Control": "no-store"})

    # --- disposition des éléments, scène par scène (page assemblée /overlay/tout) ---
    # Le relevé d'OBS (disposition.json, dans le code) sert de base ; ce que DanTek change dans le panneau du bot
    # (onglet Scènes) est gardé à part, dans le dossier de données, pour ne jamais toucher au code déployé.

    def _disposition_perso(self) -> Path | None:
        dossier = getattr(getattr(self.bot, "config", None), "data_dir", None)
        return Path(dossier) / "disposition_overlay.json" if dossier else None

    def disposition(self) -> dict:
        try:
            base = json.loads(DISPOSITION.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            base = {}
        perso = self._disposition_perso()
        if perso is not None and perso.exists():
            try:
                scenes = json.loads(perso.read_text(encoding="utf-8")).get("scenes")
                if isinstance(scenes, dict):
                    return {**base, "scenes": scenes, "modifiee": True}
            except (OSError, ValueError):
                LOGGER.warning("disposition_overlay.json illisible : relevé d'OBS utilisé")
        return {**base, "modifiee": False}

    def enregistrer_disposition(self, scenes) -> str | None:
        """Nouvelle place des éléments (onglet Scènes du panneau). Renvoie un message d'erreur, ou None."""
        elements = self.disposition().get("elements", {})
        if not isinstance(scenes, dict) or len(scenes) > 40:
            return "scènes attendues : {\"NOM\": [{\"nom\", \"x\", \"y\", \"sx\", \"sy\"}, ...]}"
        propre = {}
        for scene, liste in scenes.items():
            if not isinstance(scene, str) or not scene or len(scene) > 100 or not isinstance(liste, list):
                return f"scène invalide : {scene!r}"
            vus, sortie = set(), []
            for e in liste[:20]:
                if not isinstance(e, dict) or e.get("nom") not in elements or e["nom"] in vus:
                    return f"{scene} : élément inconnu ou en double ({e.get('nom') if isinstance(e, dict) else e!r})"
                try:
                    x, y, sx, sy = (float(e[k]) for k in ("x", "y", "sx", "sy"))
                except (KeyError, TypeError, ValueError):
                    return f"{scene} / {e['nom']} : position ou échelle manquante"
                if not (-4000 <= x <= 6000 and -4000 <= y <= 6000 and 0.05 <= abs(sx) <= 5 and 0.05 <= abs(sy) <= 5):
                    return f"{scene} / {e['nom']} : position ou échelle hors limites"
                vus.add(e["nom"])
                sortie.append({"nom": e["nom"], "x": round(x, 1), "y": round(y, 1), "sx": round(sx, 5), "sy": round(sy, 5)})
            if sortie:
                propre[scene] = sortie
        perso = self._disposition_perso()
        if perso is None:
            return "dossier de données du bot inconnu"
        perso.parent.mkdir(parents=True, exist_ok=True)
        tmp = perso.with_suffix(".tmp")
        tmp.write_text(json.dumps({"modifie": time.strftime("%Y-%m-%d %H:%M"), "scenes": propre}, ensure_ascii=False,
                                  indent=2), encoding="utf-8")
        tmp.replace(perso)
        self.diffuser("disposition")  # la page assemblée relit la disposition et replace tout, sans se recharger
        return None

    def reinitialiser_disposition(self) -> None:
        """Retour au relevé d'OBS."""
        perso = self._disposition_perso()
        if perso is not None and perso.exists():
            perso.unlink()
        self.diffuser("disposition")

    async def _liaison_js(self, request: web.Request) -> web.Response:
        return web.Response(text=LIAISON.read_text(encoding="utf-8"), content_type="application/javascript",
                            headers={"Cache-Control": "no-store"})

    async def _ws(self, request: web.Request) -> web.WebSocketResponse:
        """Même flux que /overlay/evenements, mais en WebSocket (15/12/2026). Le navigateur d'OBS n'ouvre que 6 connexions
        HTTP par adresse, toutes sources confondues : chaque flux SSE en occupait une en permanence (chat disparu les 01/12
        et 14/12). Les WebSockets ne comptent pas dans cette limite. Un « ping » toutes les 15 s, comme pour le SSE."""
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=4096)
        await ws.prepare(request)
        q: asyncio.Queue = asyncio.Queue()
        self._abonnes.add(q)
        self._pages_ws.add(q)
        if request.query.get("page") == "fumee":
            self._pages_fumee.add(q)

        async def envoyer() -> None:
            while not ws.closed:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    msg = '{"type": "ping"}'
                await ws.send_str(msg)

        envoi = asyncio.create_task(envoyer())
        try:
            async for _ in ws:  # la page n'envoie rien : on lit seulement pour voir la fermeture
                pass
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            envoi.cancel()
            self._pages_ws.discard(q)
            self._abonnes.discard(q)
            self._pages_fumee.discard(q)
        return ws

    async def _evenements(self, request: web.Request) -> web.StreamResponse:
        rep = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
        await rep.prepare(request)
        q: asyncio.Queue = asyncio.Queue()
        self._abonnes.add(q)
        if request.query.get("page") == "fumee":
            self._pages_fumee.add(q)
        try:
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    await rep.write(f"data: {msg}\n\n".encode())
                except asyncio.TimeoutError:
                    # événement nommé (pas un commentaire) : la page le voit et sait que la connexion est vivante
                    await rep.write(b"event: ping\ndata: \n\n")
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            self._abonnes.discard(q)
            self._pages_fumee.discard(q)
        return rep
