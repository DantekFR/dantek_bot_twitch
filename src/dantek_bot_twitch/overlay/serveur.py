"""Page d'overlay servie par le bot, affichée dans OBS en source navigateur.

Activé par OVERLAY=1 dans .env :
  OVERLAY_HOTE=0.0.0.0   OVERLAY_PORT=8790
Dans OBS (PC fixe) : source navigateur 1920x1080, URL http://<IP du portable>:8790/overlay
  ?classement=toujours  le panneau des correcteurs reste affiché (sinon : à chaque correction/vote et toutes les 10 min)
  ?elements=carte        seulement la carte « Dantekos parle » (ou elements=classement)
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

    def parle(self, texte: str, duree_s: float) -> None:
        self.diffuser("parle", texte=texte, duree=round(max(0.5, duree_s), 2))

    def classement_change(self, **extra) -> None:
        self.diffuser("classement", classement=self.classement(), **extra)

    # --- serveur web ---

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/overlay", self._page)
        app.router.add_get("/overlay/", self._page)
        app.router.add_get("/overlay/evenements", self._evenements)
        app.router.add_get("/overlay/etat", self._etat)
        return app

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
