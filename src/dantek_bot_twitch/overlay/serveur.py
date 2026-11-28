"""Page d'overlay servie par le bot, affichée dans OBS en source navigateur.

Activé par OVERLAY=1 dans .env :
  OVERLAY_HOTE=0.0.0.0   OVERLAY_PORT=8790
Dans OBS (PC fixe) : source navigateur 1920x1080, URL http://<IP du portable>:8790/overlay?univers=gaming
  ?univers=gaming|dev    accent or ou bleu (le gamedev utilise la scène dev), fond vert profond
  ?classement=toujours   le panneau des correcteurs reste affiché (sinon : à chaque correction/vote et toutes les 10 min)
  ?elements=alertes,carte,classement   ce que la source affiche (tout par défaut) ; ?son=0 : alertes muettes
  ?demo=1 (image figée) ou ?demo=anime (boucle) pour régler la source ; /overlay/test?genre=raid&nom=X&nombre=42
Le bot pousse les événements en direct (Server-Sent Events) : la page n'a rien à interroger.
Réseau local seulement : ne jamais ouvrir ce port sur Internet.
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from aiohttp import web

LOGGER = logging.getLogger("Overlay")
PAGE = Path(__file__).with_name("page.html")
MEDIA = Path(__file__).with_name("media")  # GSAP, plaques d'alerte EffectCraft (WebM alpha), bruitages
PARIS = ZoneInfo("Europe/Paris")


def debut_semaine(maintenant: datetime | None = None) -> int:
    """Lundi 00:00 (heure de Paris) de la semaine en cours, en horodatage Unix : le classement repart à zéro."""
    m = (maintenant or datetime.now(PARIS)).astimezone(PARIS)
    lundi = (m - timedelta(days=m.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(lundi.timestamp())


class Overlay:
    def __init__(self, bot, hote: str = "0.0.0.0", port: int = 8790):
        self.bot = bot
        self.hote, self.port = hote, int(port)
        self._abonnes: set[asyncio.Queue] = set()
        self._runner: web.AppRunner | None = None

    def classement(self) -> dict:
        storage = getattr(self.bot, "storage", None)
        if storage is None:
            return {"corrections": 0, "top": []}
        try:
            return storage.classement_correcteurs(debut_semaine(), 3)
        except Exception as exc:
            LOGGER.debug("Classement indisponible : %s", exc)
            return {"corrections": 0, "top": []}

    def diffuser(self, type_: str, **donnees) -> None:
        """Envoie un événement à toutes les pages ouvertes (sans attendre)."""
        msg = json.dumps({"type": type_, **donnees}, ensure_ascii=False)
        for q in list(self._abonnes):
            if q.qsize() < 50:
                q.put_nowait(msg)

    def parle(self, texte: str, duree_s: float, mode: str = "", auteur: str = "", question: str = "") -> None:
        """Fenêtre « Dantekos parle » (terminal en dev, boîte de dialogue RPG en gaming), au rythme de la voix.
        mode : repondre (question payée en points), lire (« Dantekos lit ton message »), oral (DanTek au micro)."""
        extra = {k: v for k, v in (("mode", mode), ("auteur", auteur), ("question", question[:200])) if v}
        self.diffuser("parle", texte=texte, duree=round(max(0.5, duree_s), 2), **extra)

    def classement_change(self, **extra) -> None:
        self.diffuser("classement", classement=self.classement(), **extra)

    GENRES = ("follow", "sub", "resub", "cadeau", "raid", "bits")

    def alerte(self, genre: str, nom: str, **details) -> None:
        """Alerte maison (follow, sub, resub, cadeau, raid, bits) : plaque EffectCraft + texte animé dans la page."""
        if genre in self.GENRES and nom:
            self.diffuser("alerte", genre=genre, nom=str(nom)[:25], **details)

    # --- serveur web ---

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/overlay", self._page)
        app.router.add_get("/overlay/", self._page)
        app.router.add_get("/overlay/evenements", self._evenements)
        app.router.add_get("/overlay/etat", self._etat)
        app.router.add_get("/overlay/test", self._test)
        app.router.add_static("/overlay/media", MEDIA)
        return app

    async def _test(self, request: web.Request) -> web.Response:
        """/overlay/test?genre=raid&nom=Moustik&nombre=42 : déclenche une alerte d'essai (rien n'est envoyé au chat)."""
        q = request.query
        genre = q.get("genre", "follow")
        if genre in ("parle", "lire"):  # fenêtre « Dantekos parle » (terminal Kali / dialogue RPG), sans voix
            nom = q.get("nom", "Viewer_Test")
            if genre == "lire":
                self.parle(q.get("texte", "coucou le stream, bonne soirée à tous !"), 3.5, mode="lire", auteur=nom)
            else:
                self.parle(q.get("texte", "Ce soir c'est Sons of the Forest, en mode normal : on explore, on ne fait pas la course."),
                           5.0, mode="repondre", auteur=nom, question=q.get("question", "c'est quoi le jeu ce soir ?"))
            return web.json_response({"ok": True, "genre": genre})
        if genre not in self.GENRES:
            return web.json_response({"erreur": f"genre parmi {', '.join(self.GENRES)}"}, status=400)
        details = {k: int(q[k]) for k in ("nombre", "mois") if q.get(k, "").isdigit()}
        self.alerte(genre, q.get("nom", "Viewer_Test"), **details)
        return web.json_response({"ok": True, "genre": genre})

    async def demarrer(self) -> None:
        self._runner = web.AppRunner(self.app())
        await self._runner.setup()
        await web.TCPSite(self._runner, self.hote, self.port).start()
        LOGGER.info("Overlay prêt : http://%s:%d/overlay", self.hote, self.port)

    async def arreter(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()

    async def _page(self, request: web.Request) -> web.Response:
        return web.Response(text=PAGE.read_text(encoding="utf-8"), content_type="text/html",
                            headers={"Cache-Control": "no-store"})

    async def _etat(self, request: web.Request) -> web.Response:
        return web.json_response({"classement": self.classement()})

    async def _evenements(self, request: web.Request) -> web.StreamResponse:
        rep = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-store"})
        await rep.prepare(request)
        q: asyncio.Queue = asyncio.Queue()
        self._abonnes.add(q)
        try:
            debut = json.dumps({"type": "classement", "classement": self.classement()}, ensure_ascii=False)
            await rep.write(f"data: {debut}\n\n".encode())
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    await rep.write(f"data: {msg}\n\n".encode())
                except asyncio.TimeoutError:
                    await rep.write(b": ping\n\n")  # garde la connexion ouverte
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            self._abonnes.discard(q)
        return rep
