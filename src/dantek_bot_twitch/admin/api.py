"""Interface web de gestion du bot, façon Streamlabs / WizeBot : http://<IP du portable>:8790/admin

Servie par le serveur de l'overlay (OVERLAY=1). Accès limité aux adresses de ADMIN_IPS (par défaut : le portable
lui-même et le PC fixe 192.168.1.39), comme les essais /overlay/test. Ne jamais ouvrir ce port sur Internet.

Ce qu'elle permet : état du bot et du live, aperçu de l'overlay (gaming / dev), essai de chaque alerte et de la
fenêtre « Dantekos parle », faire parler Dantekos ou lui poser une question, corrections de la semaine,
récompenses de points (activer, mettre en pause, coût), réglages (lecture seule, sans secrets) et journal.
Bouton « Lancer / Arrêter la voix » : la voix tourne sur le PC fixe (4070) ; le bot passe par l'agent du PC
(outils/bot/agent_voix.py, joint par un tunnel SSH sur 127.0.0.1:8180, AGENT_VOIX_URL).
"""

import asyncio
import ipaddress
import logging
import os
import re
import time
from pathlib import Path

import aiohttp
from aiohttp import web

LOGGER = logging.getLogger("Admin")
PAGE = Path(__file__).with_name("page.html")
HELIX_RECOMPENSES = "https://api.twitch.tv/helix/channel_points/custom_rewards"

# Réglages montrés dans l'interface (lecture seule). Jamais de secret : pas de token, mot de passe ni clé.
REGLAGES = ("IA_PROMPT", "OLLAMA_URL", "OLLAMA_MODEL", "IA_TEMPERATURE", "VOIX", "VOIX_STT", "VOIX_TTS", "VOIX_MODE",
            "VOIX_CHAT", "WHISPER_URL", "TTS_URL", "RECOMPENSE_VOIX", "RECOMPENSE_COUT", "RECOMPENSE_LIRE_COUT",
            "RECOMPENSE_COOLDOWN", "RECOMPENSE_MAX_CARACTERES", "RECOMPENSE_FILTRE", "RECOMPENSE_CHAT", "COMMANDES_PERSO",
            "COMMANDE_PERSO_TITRE", "COMMANDE_PERSO_COUT", "COMMANDE_PERSO_JOURS", "COMMANDE_PERSO_DELAI", "OVERLAY",
            "OVERLAY_PORT", "OVERLAY_ALERTES", "CORRIGE_DELAI", "ADMIN_IPS", "PUBS", "PUB_SCENE",
            "PUB_AVANCE", "PUB_DUREE", "RELANCE", "RELANCE_MINUTES", "RELANCE_VOIX",
            "RELANCE_SCENES", "SERIES", "SERIES_MAX_CARACTERES")
AGENT_VOIX = os.getenv("AGENT_VOIX_URL", "http://127.0.0.1:8180")
SECRET = re.compile(r"(?i)(access_token|refresh_token|client_secret|password|mot de passe|oauth:|bearer)\S*[\s=:\"']*\S+")


def ips_autorisees() -> set[str]:
    return {i.strip() for i in os.getenv("ADMIN_IPS", "127.0.0.1,::1,192.168.1.39").split(",") if i.strip()}


def ip_autorisee(remote: str | None) -> bool:
    if not remote:
        return False
    try:
        ip = ipaddress.ip_address(remote)
        if ip.version == 6 and ip.ipv4_mapped:  # ::ffff:192.168.1.39
            remote = str(ip.ipv4_mapped)
    except ValueError:
        return False
    return remote in ips_autorisees()


@web.middleware
async def filtre_ip(request: web.Request, handler):
    """L'interface et les essais ne répondent qu'aux machines autorisées (OBS, lui, lit /overlay librement)."""
    if (request.path.startswith(("/admin", "/overlay/test", "/overlay/scene"))) and not ip_autorisee(request.remote):
        LOGGER.warning("Accès refusé à %s depuis %s", request.path, request.remote)
        return web.json_response({"erreur": "accès réservé au PC de DanTek (ADMIN_IPS)"}, status=403)
    return await handler(request)


def lire_fin(chemin: Path, octets: int = 400_000) -> list[str]:
    """Fin d'un journal texte. Sous Windows, la redirection de PowerShell l'écrit en UTF-16 : on le détecte."""
    with open(chemin, "rb") as f:
        debut = f.read(2)
        f.seek(0, 2)
        taille = f.tell()
        utf16 = debut in (b"\xff\xfe", b"\xfe\xff")
        if not utf16:  # UTF-16 sans BOM : beaucoup d'octets nuls
            f.seek(max(0, taille - 2000))
            ech = f.read()
            utf16 = ech.count(b"\x00") > len(ech) // 4
        pos = max(2 if utf16 else 0, taille - octets)
        if utf16 and pos % 2:
            pos += 1  # rester aligné sur les caractères de 2 octets
        f.seek(pos)
        brut = f.read()
    texte = brut.decode("utf-16-be" if debut == b"\xfe\xff" else "utf-16-le" if utf16 else "utf-8", errors="replace")
    return [l.rstrip("\r") for l in texte.splitlines() if l.strip("\x00 ")]


async def joignable(url: str, delai: float = 1.5) -> bool:
    """Le serveur derrière cette adresse accepte-t-il une connexion ? (voix, Whisper, Ollama du Deck)"""
    from urllib.parse import urlparse

    if not url:
        return False
    u = urlparse(url if "://" in url else f"http://{url}")
    if not u.hostname:
        return False
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(u.hostname, u.port or (443 if u.scheme == "https" else 80)), delai)
        w.close()
        return True
    except Exception:
        return False


async def _faux() -> bool:
    return False


def masquer(ligne: str) -> str:
    return SECRET.sub(lambda m: m.group(1) + " ***", ligne)


class Admin:
    def __init__(self, bot, overlay):
        self.bot = bot
        self.overlay = overlay
        self._taches: set[asyncio.Task] = set()
        self.demarre = time.time()

    def installer(self, app: web.Application) -> None:
        r = app.router
        r.add_get("/admin", self._page)
        r.add_get("/admin/", self._page)
        r.add_get("/admin/api/etat", self.etat)
        r.add_post("/admin/api/test", self.test)
        r.add_post("/admin/api/dire", self.dire)
        r.add_post("/admin/api/demander", self.demander)
        r.add_get("/admin/api/voix", self.voix_serveur)
        r.add_post("/admin/api/voix", self.voix_serveur)
        r.add_get("/admin/api/corrections", self.corrections)
        r.add_get("/admin/api/echanges", self.echanges)
        r.add_get("/admin/api/recompenses", self.recompenses)
        r.add_post("/admin/api/recompenses/{rid}", self.modifier_recompense)
        r.add_get("/admin/api/commandes", self.commandes)
        r.add_post("/admin/api/commandes/{nom}", self.modifier_commande)
        r.add_get("/admin/api/reglages", self.reglages)
        r.add_get("/admin/api/journal", self.journal)
        r.add_get("/admin/api/disposition", self.disposition)
        r.add_post("/admin/api/disposition", self.disposition)

    def _tache(self, coro) -> None:
        t = asyncio.create_task(coro)
        self._taches.add(t)
        t.add_done_callback(self._taches.discard)

    async def _page(self, request: web.Request) -> web.Response:
        return web.Response(text=PAGE.read_text(encoding="utf-8"), content_type="text/html",
                            headers={"Cache-Control": "no-store"})

    # --- état ---

    async def etat(self, request: web.Request) -> web.Response:
        b, cfg = self.bot, getattr(self.bot, "config", None)
        live = getattr(b, "live", None)
        oral = getattr(b, "oral", None)
        rec = getattr(b, "recompense", None)
        en_live = bool(live is not None and getattr(live, "started_at", None))
        # module activé ≠ serveur allumé : on vérifie que la voix (TTS), l'écoute (STT) et l'IA du Deck répondent
        vcfg = getattr(oral, "cfg", None)
        ollama = getattr(cfg, "ollama_url", "")
        stt = getattr(vcfg, "stt", "")
        url_tts = getattr(vcfg, "tts_url", "") if getattr(vcfg, "tts", "aucun") == "http" else ""
        url_stt = getattr(vcfg, "whisper_url", "") if stt == "whisper" else ollama
        ia_ok, tts_ok, stt_ok = await asyncio.gather(
            joignable(ollama), joignable(url_tts) if oral is not None else _faux(),
            joignable(url_stt) if oral is not None else _faux())
        return web.json_response({
            "bot": {"twitch": bool(getattr(b, "bot_chat_token", None)), "depuis": int(self.demarre)},
            "live": {"en_live": en_live, "titre": getattr(live, "title", "") or "",
                     "categorie": getattr(live, "category", "") or "",
                     "debut": live.started_at.isoformat() if en_live else None},
            "ia": {"prompt": getattr(cfg, "ia_prompt", ""), "modele": getattr(cfg, "ollama_model", ""),
                   "actif": getattr(b, "repondeur", None) is not None, "joignable": ia_ok},
            "voix": {"actif": oral is not None, "tts": getattr(getattr(oral, "tts", None), "nom", ""),
                     "stt": getattr(getattr(oral, "stt", None), "nom", ""), "tts_ok": tts_ok, "stt_ok": stt_ok},
            "recompenses": {"actif": rec is not None, "modes": sorted(set((getattr(rec, "modes", {}) or {}).values())),
                            "dans_le_chat": bool(rec.dans_le_chat) if rec is not None else None},
            "overlay": {"pages": self.overlay.pages_ouvertes, "ws": self.overlay.pages_ws, "alertes": os.getenv("OVERLAY_ALERTES") == "1"},
            "corrections": self._nombre_corrections(),
        })

    async def voix_serveur(self, request: web.Request) -> web.Response:
        """GET : état du serveur de voix du PC ; POST {"action": "lancer"|"arreter"} : le lance ou l'arrête."""
        action = ""
        if request.method == "POST":
            action = str((await self._json(request)).get("action", ""))
            if action not in ("lancer", "arreter"):
                return web.json_response({"erreur": "action : lancer ou arreter"}, status=400)
        try:
            async with aiohttp.ClientSession() as s:
                if action:
                    async with s.post(f"{AGENT_VOIX}/{action}", timeout=aiohttp.ClientTimeout(total=5)) as r:
                        data = await r.json(content_type=None)
                        if r.status >= 400:
                            return web.json_response({"erreur": data.get("erreur", f"HTTP {r.status}")}, status=409)
                    LOGGER.info("Interface : %s la voix (PC)", "lance" if action == "lancer" else "arrête")
                async with s.get(f"{AGENT_VOIX}/etat", timeout=aiohttp.ClientTimeout(total=5)) as r:
                    return web.json_response({"agent": True, **(await r.json(content_type=None))})
        except Exception:
            return web.json_response({"agent": False, "erreur": "agent du PC injoignable (PC éteint, ou agent_voix.py "
                                                                 "pas lancé)"}, status=200 if not action else 502)

    # --- essais d'alertes et de fenêtres ---

    async def test(self, request: web.Request) -> web.Response:
        p = await self._json(request)
        erreur = self.overlay.essai(p)
        if erreur:
            return web.json_response({"erreur": erreur}, status=400)
        return web.json_response({"ok": True})

    # --- Dantekos ---

    async def dire(self, request: web.Request) -> web.Response:
        """Fait dire un texte à Dantekos avec sa voix (et la fenêtre à l'écran)."""
        texte = " ".join(str((await self._json(request)).get("texte", "")).split())[:300]
        if not texte:
            return web.json_response({"erreur": "texte vide"}, status=400)
        oral = getattr(self.bot, "oral", None)
        if oral is None:
            # pas de voix : on montre quand même la fenêtre (durée estimée à la lecture)
            self.overlay.parle(texte, max(2.0, len(texte) / 14), mode="oral", auteur="DanTek")
            return web.json_response({"ok": True, "voix": False})

        async def parler():
            try:
                if not await oral.parler(texte, mode="oral", auteur="DanTek"):
                    LOGGER.warning("Interface : voix indisponible pour « %s »", texte)
            except Exception as exc:
                LOGGER.warning("Interface : erreur de voix (%s)", exc)
        self._tache(parler())
        return web.json_response({"ok": True, "voix": True})

    async def demander(self, request: web.Request) -> web.Response:
        """Pose une question à Dantekos comme si DanTek la lui posait ; réponse renvoyée (et dite si voix=true)."""
        p = await self._json(request)
        question = " ".join(str(p.get("question", "")).split())[:300]
        if not question:
            return web.json_response({"erreur": "question vide"}, status=400)
        rep = getattr(self.bot, "repondeur", None)
        if rep is None:
            return web.json_response({"erreur": "IA du modèle entraîné inactive (IA_PROMPT=v1)"}, status=409)
        from dantek_bot_twitch.ia.repondeur import Auteur

        owner = str(self.bot.config.owner_id)
        nom = self.bot.storage.display_name(owner) or "DanTek"
        t0 = time.time()
        try:
            inputs = await rep.build_inputs(Auteur(owner, nom, {"broadcaster"}), f"@{rep.chaine.bot_name} {question}", owner)
            msgs = rep.messages(inputs)
            reponse = await rep.ask(msgs, 0)   # le streamer depuis son panneau : priorité maximale
        except Exception as exc:
            LOGGER.warning("Interface : question en erreur (%s)", exc)
            return web.json_response({"erreur": f"IA injoignable ({exc.__class__.__name__})"}, status=502)
        if not reponse:
            return web.json_response({"erreur": "pas de réponse de l'IA (Steam Deck éteint ?)"}, status=502)
        rep.journaliser(owner, owner, nom, "admin", msgs, reponse)
        oral = getattr(self.bot, "oral", None)
        if p.get("voix") and oral is not None:
            async def parler():
                try:
                    await oral.parler(reponse, mode="oral", auteur=nom, question=question)
                except Exception as exc:
                    LOGGER.warning("Interface : erreur de voix (%s)", exc)
            self._tache(parler())
        elif p.get("fenetre"):
            self.overlay.parle(reponse, max(2.0, len(reponse) / 14), mode="oral", auteur=nom, question=question)
        return web.json_response({"reponse": reponse, "secondes": round(time.time() - t0, 1)})

    # --- corrections et échanges ---

    def _nombre_corrections(self) -> int:
        from dantek_bot_twitch.overlay.serveur import debut_semaine

        storage = getattr(self.bot, "storage", None)
        try:
            return storage.nombre_corrections(debut_semaine()) if storage is not None else 0
        except Exception:
            return 0

    async def corrections(self, request: web.Request) -> web.Response:
        """Corrections de la semaine (!correction), à relire par DanTek pour le dataset d'entraînement."""
        from dantek_bot_twitch.overlay.serveur import debut_semaine

        storage = getattr(self.bot, "storage", None)
        corrections = storage.corrections_depuis(debut_semaine(), 100) if storage is not None else []
        return web.json_response({"corrections": corrections, "debut_semaine": debut_semaine()})

    async def echanges(self, request: web.Request) -> web.Response:
        storage = getattr(self.bot, "storage", None)
        n = min(int(request.query.get("n", "30") or 30), 200)
        return web.json_response({"echanges": storage.echanges_recents(n) if storage is not None else []})

    # --- récompenses de points (Helix) ---

    def _helix(self):
        store = getattr(self.bot, "token_store", None)
        token = ((store.get("streamer") if store is not None else None) or {}).get("access_token")
        cfg = self.bot.config
        if not token:
            return None
        return {"Authorization": f"Bearer {token}", "Client-Id": cfg.twitch_client_id, "Content-Type": "application/json"}

    @staticmethod
    def _recompense(rw: dict) -> dict:
        return {"id": rw["id"], "titre": rw.get("title", ""), "cout": rw.get("cost", 0), "actif": rw.get("is_enabled"),
                "pause": rw.get("is_paused"), "couleur": rw.get("background_color"),
                "cooldown": (rw.get("global_cooldown_setting") or {}).get("global_cooldown_seconds", 0),
                "texte_requis": rw.get("is_user_input_required")}

    async def recompenses(self, request: web.Request) -> web.Response:
        h = self._helix()
        if h is None:
            return web.json_response({"erreur": "pas de token streamer"}, status=409)
        params = {"broadcaster_id": self.bot.config.owner_id, "only_manageable_rewards": "true"}
        async with aiohttp.ClientSession() as s:
            async with s.get(HELIX_RECOMPENSES, params=params, headers=h, timeout=aiohttp.ClientTimeout(total=10)) as r:
                data = await r.json()
                if r.status != 200:
                    return web.json_response({"erreur": f"Twitch HTTP {r.status}"}, status=502)
        return web.json_response({"recompenses": [self._recompense(rw) for rw in data.get("data") or []]})

    async def modifier_recompense(self, request: web.Request) -> web.Response:
        """Active / met en pause / change le coût d'une récompense créée par le bot."""
        h = self._helix()
        if h is None:
            return web.json_response({"erreur": "pas de token streamer"}, status=409)
        p = await self._json(request)
        corps = {}
        if "actif" in p:
            corps["is_enabled"] = bool(p["actif"])
        if "pause" in p:
            corps["is_paused"] = bool(p["pause"])
        if "cout" in p:
            cout = int(p["cout"])
            if not 1 <= cout <= 1_000_000:
                return web.json_response({"erreur": "coût entre 1 et 1 000 000"}, status=400)
            corps["cost"] = cout
        if not corps:
            return web.json_response({"erreur": "rien à changer"}, status=400)
        params = {"broadcaster_id": self.bot.config.owner_id, "id": request.match_info["rid"]}
        async with aiohttp.ClientSession() as s:
            async with s.patch(HELIX_RECOMPENSES, params=params, headers=h, json=corps,
                               timeout=aiohttp.ClientTimeout(total=10)) as r:
                data = await r.json()
                if r.status != 200:
                    return web.json_response({"erreur": f"Twitch HTTP {r.status} : {str(data.get('message', ''))[:120]}"},
                                             status=502)
        LOGGER.info("Interface : récompense %s modifiée %s", params["id"], corps)
        return web.json_response({"recompense": self._recompense((data.get("data") or [{}])[0])})

    # --- commandes texte des viewers ---

    async def commandes(self, request: web.Request) -> web.Response:
        storage = getattr(self.bot, "storage", None)
        perso = getattr(self.bot, "commandes_perso", None)
        return web.json_response({
            "commandes": storage.liste_commandes(toutes=True)[:200] if storage is not None else [],
            "maintenant": int(time.time()),
            "actif": perso is not None, "recompense": bool(getattr(perso, "reward_id", None)),
            "jours": getattr(perso, "jours", 7), "delai_s": getattr(getattr(perso, "delai", None), "secondes", 3600)})

    async def modifier_commande(self, request: web.Request) -> web.Response:
        """supprimer : la désactive tout de suite ; prolonger : +N jours (réactive une commande expirée)."""
        storage = getattr(self.bot, "storage", None)
        if storage is None:
            return web.json_response({"erreur": "mémoire du bot indisponible"}, status=409)
        nom, p = request.match_info["nom"].lower(), await self._json(request)
        action = p.get("action")
        if action in ("accepter", "refuser"):
            perso = getattr(self.bot, "commandes_perso", None)
            if perso is None:
                return web.json_response({"erreur": "commandes perso coupées"}, status=409)
            erreur = await (perso.accepter(nom) if action == "accepter" else perso.refuser(nom))
            if erreur:
                return web.json_response({"erreur": erreur}, status=404)
            LOGGER.info("Interface : commande perso !%s : %s", nom, action)
            return web.json_response({"ok": True})
        if action == "supprimer":
            ok = storage.supprimer_commande(nom)
        elif action == "prolonger":
            ok = storage.prolonger_commande(nom, int(p.get("jours", 7)) * 86400)
        else:
            return web.json_response({"erreur": "action : supprimer ou prolonger"}, status=400)
        if not ok:
            return web.json_response({"erreur": f"!{nom} introuvable (ou déjà inactive)"}, status=404)
        LOGGER.info("Interface : commande perso !%s : %s", nom, action)
        return web.json_response({"ok": True})

    # --- réglages et journal ---

    async def reglages(self, request: web.Request) -> web.Response:
        return web.json_response({"reglages": [{"cle": k, "valeur": os.getenv(k, "")} for k in REGLAGES]})

    async def journal(self, request: web.Request) -> web.Response:
        chemin = Path(os.getenv("BOT_LOG", str(Path.cwd().parent / "logs" / "bot.log")))
        n = min(int(request.query.get("n", "200") or 200), 2000)
        if not chemin.exists():
            return web.json_response({"lignes": [], "fichier": str(chemin), "erreur": "journal introuvable (BOT_LOG)"})
        lignes = lire_fin(chemin)[-n:]
        return web.json_response({"lignes": [masquer(l) for l in lignes], "fichier": str(chemin)})

    # --- disposition des éléments de l'overlay, scène par scène (onglet Scènes) ---

    async def disposition(self, request: web.Request) -> web.Response:
        if request.method == "POST":
            p = await self._json(request)
            if p.get("reinitialiser"):
                self.overlay.reinitialiser_disposition()
            else:
                erreur = self.overlay.enregistrer_disposition(p.get("scenes"))
                if erreur:
                    return web.json_response({"erreur": erreur}, status=400)
        d = self.overlay.disposition()
        d["scene_obs"] = getattr(self.bot, "scene_obs", "") or ""
        return web.json_response(d)

    @staticmethod
    async def _json(request: web.Request) -> dict:
        try:
            d = await request.json()
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
