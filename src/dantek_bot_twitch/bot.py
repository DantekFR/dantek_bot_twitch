import asyncio
import logging
import os
import time
from typing import Any

import aiohttp
from twitchio import eventsub
from twitchio.ext import commands

from dantek_bot_twitch.auth.token_store import TokenStore, refresh_twitch_token, validate_twitch_token
from dantek_bot_twitch.config import Config
from dantek_bot_twitch.ia.chaine import LiveContext, check_limits, fetch_badges, fetch_emote_codes, fetch_emotes, fetch_live, load_chaine
from dantek_bot_twitch.ia.repondeur import RepondeurV1
from dantek_bot_twitch.ia.tokens import load_counter
from dantek_bot_twitch.modules.commands import ChatCommands
from dantek_bot_twitch.modules.storage import Database

LOGGER = logging.getLogger("Bot")


def _already_exists(err) -> bool:
    s = str(err)
    if "already exists" in s or "409" in s:
        return True
    inner = getattr(err, "error", None)
    if inner is not None:
        si = str(inner)
        if "already exists" in si or "409" in si:
            return True
    return False


class Bot(commands.AutoBot):
    async def event_message(self, payload) -> None:
        # chat partagé : les messages des autres chaînes ne déclenchent pas les commandes (!discord…)
        from dantek_bot_twitch.modules.commands import hors_chaine
        if hors_chaine(payload):
            return
        await super().event_message(payload)

    def __init__(self, config: Config) -> None:
        super().__init__(
            client_id=config.twitch_client_id,
            client_secret=config.twitch_client_secret,
            bot_id=config.bot_id,
            owner_id=config.owner_id,
            prefix="!",
            force_subscribe=True,
        )
        self.config = config
        self.bot_chat_token = None
        self.token_store = TokenStore(config.data_dir / "tokens.json")
        self._streamer_restored = False
        self._refresh_task = None
        self._stream_context_task = None
        self._oauth_required: set[str] = set()
        self._token_fail_cooldown: dict[str, int] = {}

        self.storage = None
        try:
            self.storage = Database(config.data_dir / "dantek_bot.db")
            LOGGER.info("Mémoire activée : %s", self.storage.path)
        except Exception as e:
            LOGGER.warning("Init storage échouée (%s), mémoire désactivée.", e)

        # IA au format prompt v1 (modèle entraîné) : IA_PROMPT=v1 dans .env
        self.live = LiveContext()
        self.repondeur = None
        if config.ia_prompt in ("v1", "v2") and self.storage is not None:
            count, exact = load_counter(config.data_dir)
            chaine = load_chaine(config.chaine_path)
            for w in check_limits(chaine, count):
                LOGGER.warning("chaine.toml : %s", w)
            self.repondeur = RepondeurV1(self, chaine, count, url=config.ollama_url, model=config.ollama_model,
                                         temperature=config.ia_temperature, version=config.ia_prompt)
            LOGGER.info(f"IA prompt {config.ia_prompt} : " + "modèle %s, %d faits, %d emotes, tokens %s", config.ollama_model,
                        len(chaine.faits), len(chaine.emotes), "exacts" if exact else "estimés")
        else:
            LOGGER.info("IA : ancien prompt (IA_PROMPT=legacy), modèle %s", config.ollama_model)

    async def setup_hook(self) -> None:
        await self._restore_saved_tokens()
        # Jetons proches de l'expiration rafraîchis AVANT de démarrer les modules : les récompenses de points
        # (fumée, commandes perso, voix) n'interrogent Helix qu'une fois au démarrage ; avec un jeton streamer
        # expiré elles recevaient un 401 et restaient désactivées jusqu'au redémarrage suivant (11/12).
        for role in ("bot", "streamer"):
            await self._verifier_token(role)
        self.commandes = ChatCommands(self)
        await self.add_component(self.commandes)
        if self._streamer_restored:
            await self._subscribe_chat(self.config.owner_id)
        self._refresh_task = asyncio.create_task(self._token_refresh_loop())
        self._stream_context_task = asyncio.create_task(self._stream_context_loop())
        # Page d'overlay pour OBS (OVERLAY=1) : carte « Dantekos parle », alertes, chat
        self.overlay = None
        if os.getenv("OVERLAY") == "1":
            from dantek_bot_twitch.overlay.serveur import Overlay
            try:
                self.overlay = Overlay(self, os.getenv("OVERLAY_HOTE", "0.0.0.0"), int(os.getenv("OVERLAY_PORT", "8790")))
                await self.overlay.demarrer()
                from dantek_bot_twitch.overlay.alertes import abonner_moderation
                await abonner_moderation(self)  # le chat affiché suit les suppressions / bans
                from dantek_bot_twitch.modules import ban_partage
                await ban_partage.abonner(self)  # bans faits chez la chaîne partenaire (chat partagé)
                if os.getenv("OVERLAY_ALERTES") == "1":  # alertes maison (sinon StreamElements garde la main)
                    from dantek_bot_twitch.overlay.alertes import abonner
                    await abonner(self)
            except Exception as exc:
                LOGGER.error("Overlay non démarré : %s", exc)
                self.overlay = None
        # Commandes texte créées par les viewers avec leurs points (COMMANDES_PERSO=0 pour couper)
        self.commandes_perso = None
        if self.storage is not None and os.getenv("COMMANDES_PERSO", "1") == "1":
            from dantek_bot_twitch.modules.commandes_perso import CommandesPerso
            try:
                self.commandes_perso = CommandesPerso(self)
                await self.commandes_perso.demarrer()
            except Exception as exc:
                LOGGER.error("Commandes perso non démarrées : %s", exc)
        # Fumée au-dessus de la tête : récompense de points (FUMEE=0 pour la couper)
        self.fumee = None
        if getattr(self, "overlay", None) is not None:
            from dantek_bot_twitch.modules import fumee
            if fumee.actif():
                try:
                    self.fumee = fumee.RecompenseFumee(self)
                    await self.fumee.demarrer()
                except Exception as exc:
                    LOGGER.error("Récompense fumée non démarrée : %s", exc)
        # Demandes orales du streamer (VOIX=1, nécessite IA_PROMPT=v1)
        self.oral = None
        if os.getenv("VOIX") == "1":
            if self.repondeur is None:
                LOGGER.warning("VOIX=1 ignoré : il faut IA_PROMPT=v1.")
            else:
                from dantek_bot_twitch.voix.oral import ConfigVoix, Oral
                self.oral = Oral(self, ConfigVoix.depuis_env())
                await self.oral.demarrer()
        # Récompense de points « Pose une question à Dantekos » (RECOMPENSE_VOIX=1, nécessite VOIX=1)
        self.recompense = None
        if os.getenv("RECOMPENSE_VOIX") == "1" and self.oral is not None:
            from dantek_bot_twitch.voix.recompense import RecompenseVoix
            self.recompense = RecompenseVoix(self, self.oral)
            await self.recompense.demarrer()
        # Pubs Twitch : lancées à la scène de pause d'OBS, alerte avant une pub automatique (PUBS=0 pour couper)
        self.pubs = None
        from dantek_bot_twitch.modules import pubs
        if pubs.actif():
            self.pubs = pubs.Pubs(self)
            self.pubs.demarrer()
        # Relance du chat muet en live gaming : Dantekos pose une question (RELANCE=0 pour couper)
        self.relance = None
        from dantek_bot_twitch.modules import relance
        if relance.actif():
            self.relance = relance.Relance(self)
            self.relance.demarrer()
        # Salut de Tekia au début du live, une fois par live (SALUT=0 pour couper)
        self.salut = None
        from dantek_bot_twitch.modules import salut
        if salut.actif():
            self.salut = salut.Salut(self)
        # Séries de visionnage partagées : Dantekos remercie à voix haute et lit le message (SERIES=0 pour couper)
        self.series = None
        from dantek_bot_twitch.modules import series
        if series.actif():
            self.series = series.Series(self)
        # Anniversaires de naissance (!anniv) et de follow, fêtés par Dantekos (ANNIVERSAIRES=0 pour couper)
        self.anniversaires = None
        from dantek_bot_twitch.modules import anniversaires
        if anniversaires.actif() and self.storage is not None:
            self.anniversaires = anniversaires.Anniversaires(self)
        # Prédictions Twitch (paris en points de chaîne) : !prediction et à la voix, Alt+C (PREDICTIONS=0 pour couper)
        self.predictions = None
        from dantek_bot_twitch.modules import prediction
        if prediction.actif():
            self.predictions = prediction.Predictions(self)
        # Sondages Twitch : !sondage et à l'oral (Alt+B), annoncés et lus par Dantekos (SONDAGES=0 pour couper)
        self.sondages = None
        from dantek_bot_twitch.modules import sondage
        if sondage.actif():
            self.sondages = sondage.Sondages(self)

    async def event_command_error(self, payload) -> None:
        """Commande inconnue de twitchio (ex. !capitaine, une commande perso des viewers) : pas une erreur."""
        if isinstance(getattr(payload, "exception", None), commands.CommandNotFound):
            return
        await super().event_command_error(payload)

    async def close(self, **options: Any) -> None:
        for task in (self._refresh_task, self._stream_context_task):
            if task is not None:
                task.cancel()
        if getattr(self, "recompense", None) is not None:
            self.recompense.arreter()
        if getattr(self, "fumee", None) is not None:
            self.fumee.arreter()
        if getattr(self, "pubs", None) is not None:
            self.pubs.arreter()
        if getattr(self, "relance", None) is not None:
            self.relance.arreter()
        if getattr(self, "series", None) is not None:
            self.series.arreter()
        if getattr(self, "anniversaires", None) is not None:
            self.anniversaires.arreter()
        if getattr(self, "sondages", None) is not None:
            self.sondages.arreter()
        if getattr(self, "predictions", None) is not None:
            self.predictions.arreter()
        if getattr(self, "oral", None) is not None:
            self.oral.arreter()
        if getattr(self, "commandes_perso", None) is not None:
            self.commandes_perso.arreter()
        if getattr(self, "overlay", None) is not None:
            await self.overlay.arreter()
        if self.storage is not None:
            self.storage.close()
        await super().close(**options)

    def _mark_oauth_required(self, role: str, reason: str) -> None:
        self._oauth_required.add(role)
        self._token_fail_cooldown[role] = int(time.time())
        if role == "bot":
            self.bot_chat_token = None
        LOGGER.error("OAuth requise pour %s : %s", role, reason)

    async def _inject(self, role: str, access_token: str, refresh_token: str) -> bool:
        try:
            await self.add_token(access_token, refresh_token)
        except Exception as e:
            self._mark_oauth_required(role, f"add_token échoué : {e}")
            return False

        if role == "bot":
            self.bot_chat_token = access_token
        else:
            self._streamer_restored = True

        self._oauth_required.discard(role)
        self._token_fail_cooldown.pop(role, None)
        return True

    async def _do_refresh(self, role: str, entry: dict, source: str) -> None:
        refresh_token = entry.get("refresh_token")
        if not refresh_token:
            self._mark_oauth_required(role, f"{source} : refresh absent")
            return

        try:
            new = await refresh_twitch_token(
                self.config.twitch_client_id,
                self.config.twitch_client_secret,
                str(refresh_token),
            )
        except Exception as e:
            self._mark_oauth_required(role, f"{source} échoué : {e}")
            return

        new_access = new.get("access_token")
        new_refresh = new.get("refresh_token", refresh_token)
        if not new_access:
            self._mark_oauth_required(role, f"{source} sans access_token")
            return

        self.token_store.set_token(
            role=role,
            access_token=new_access,
            refresh_token=new_refresh,
            expires_in=new.get("expires_in"),
            scopes=new.get("scope") or new.get("scopes"),
            user_id=entry.get("user_id"),
        )
        await self._inject(role, new_access, new_refresh)
        LOGGER.info("Token %s rafraichi (%s).", role, source)

    async def force_refresh_now(self, role: str) -> None:
        entry = self.token_store.get(role)
        if not entry:
            self._mark_oauth_required(role, "force_refresh : pas de token stocké")
            return
        await self._do_refresh(role, entry, "force_refresh")

    async def _restore_saved_tokens(self) -> None:
        for role in ("bot", "streamer"):
            entry = self.token_store.get(role)
            if not entry:
                self._mark_oauth_required(role, "aucun token stocké")
                continue
            access_token = entry.get("access_token")
            refresh_token = entry.get("refresh_token")
            if not access_token or not refresh_token:
                self._mark_oauth_required(role, "access_token ou refresh absent dans le fichier")
                continue

            if await self._inject(role, access_token, refresh_token):
                LOGGER.info("Token %s injecté.", role)

    async def _token_refresh_loop(self) -> None:
        LOGGER.info("Loop de refresh proactif démarrée.")
        first_tick = True
        while True:
            if not first_tick:
                await asyncio.sleep(60)
            first_tick = False
            for role in ("bot", "streamer"):
                await self._verifier_token(role)

    async def _verifier_token(self, role: str) -> None:
        """Valide le jeton s'il expire dans moins de 10 min, sinon le rafraîchit (démarrage et loop)."""
        now = int(time.time())
        if role in self._oauth_required:
            if now - self._token_fail_cooldown.get(role, 0) < 900:
                return
            self._oauth_required.discard(role)

        entry = self.token_store.get(role)
        if not entry:
            return

        access_token = entry.get("access_token")
        refresh_token = entry.get("refresh_token")
        if not access_token:
            self._mark_oauth_required(role, "access_token absent dans la loop")
            return

        expires_at = entry.get("expires_at")
        try:
            remaining = int(expires_at) - now if expires_at else -1
        except Exception:
            remaining = -1
        if remaining > 600:
            return

        state, data = await validate_twitch_token(access_token)
        data = data or {}
        if state == "valid" and int(data.get("expires_in") or 0) > 600:
            self.token_store.set_token(
                role=role,
                access_token=access_token,
                refresh_token=refresh_token,
                expires_in=data.get("expires_in"),
                scopes=data.get("scopes"),
                user_id=data.get("user_id"),
            )
            await self._inject(role, access_token, refresh_token or "")
            LOGGER.info("Token %s validé (loop), expires_at recalculé.", role)
            return
        if state == "error" and remaining > 0:
            LOGGER.warning("Token %s : validate en erreur réseau, on attend le prochain tick.", role)
            return

        if state == "error":
            LOGGER.warning("Token %s : validate muet et accès expiré (horloge locale) -> refresh tenté malgré tout.", role)

        await self._do_refresh(role, entry, "loop refresh")

    async def _refresh_stream_context(self) -> None:
        if self.storage is None:
            return

        token = self.bot_chat_token
        if not token:
            return

        # Prompt v1 : début, titre et catégorie du live en cours (Helix /streams)
        live = await fetch_live(self.config.twitch_client_id, token, self.config.owner_id)
        if live is not None:
            was_live = self.live.started_at is not None
            self.live = live
            if (live.started_at is not None) != was_live:
                LOGGER.info("Live %s", f"en cours depuis {live.started_at:%H:%M} UTC ({live.category})"
                            if live.started_at else "terminé / hors live")

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    "https://api.twitch.tv/helix/channels",
                    params={"broadcaster_id": self.config.owner_id},
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Client-Id": self.config.twitch_client_id,
                    },
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as resp:
                    if resp.status != 200:
                        LOGGER.warning("Helix channels HTTP %s (token bot pas encore frais ?)", resp.status)
                        return
                    data = await resp.json()
                    info = (data.get("data") or [{}])[0]
                    game_name = (info.get("game_name") or "").strip()
                    title = (info.get("title") or "").strip()
        except Exception as e:
            LOGGER.warning("Helix channels exception : %s", e)
            return

        if game_name:
            self.categorie_chaine = game_name   # l'overlay ?univers=auto en déduit gaming ou dev
            suivre = getattr(getattr(getattr(self, "oral", None), "tts", None), "suivre", None)
            if suivre is not None:   # voix selon le live : OmniVoice (PC) en dev, Qwen (Deck) en jeu
                await suivre(game_name)
            self.storage.upsert_fact("jeu_courant", game_name)
        if title:
            self.storage.upsert_fact("titre_stream", title)
        LOGGER.info("Contexte stream rafraichi : jeu=%s", game_name or "?")

    async def _stream_context_loop(self) -> None:
        LOGGER.info("Loop contexte stream démarrée.")
        await asyncio.sleep(5)
        emotes_checked = False
        while True:
            await self._refresh_stream_context()
            if getattr(self, "salut", None) is not None:
                try:
                    await self.salut.verifier()
                except Exception as exc:
                    LOGGER.warning("Salut du début de live : %s", exc)
            if self.overlay is not None and not self.overlay.badges and self.bot_chat_token:
                badges = await fetch_badges(self.config.twitch_client_id, self.bot_chat_token, self.config.owner_id)
                if badges:
                    self.overlay.badges = badges
                    LOGGER.info("Badges du chat chargés : %d images.", len(badges))
            if self.overlay is not None and not self.overlay.emotes and self.bot_chat_token:
                emotes = await fetch_emotes(self.config.twitch_client_id, self.bot_chat_token, self.config.owner_id)
                if emotes:
                    self.overlay.emotes = emotes
                    LOGGER.info("Emotes chargées pour la fenêtre de Tekia : %d.", len(emotes))
            if self.repondeur is not None and not emotes_checked and self.bot_chat_token:
                codes = await fetch_emote_codes(self.config.twitch_client_id, self.bot_chat_token, self.config.owner_id)
                if codes is not None:
                    emotes_checked = True
                    sans_sens = [c for c in codes if c not in self.repondeur.chaine.emotes]
                    inconnues = [c for c in self.repondeur.chaine.emotes if c not in codes]
                    if sans_sens:
                        LOGGER.warning("Emotes sans sens dans chaine.toml (non données à l'IA) : %s", ", ".join(sans_sens))
                    if inconnues:
                        # retirées du prompt : une emote qui n existe plus s afficherait en texte (dantekfHi, 16/12)
                        for c in inconnues:
                            self.repondeur.chaine.emotes.pop(c, None)
                        LOGGER.warning("Emotes de chaine.toml absentes de la chaîne (retirées du prompt) : %s",
                                       ", ".join(inconnues))
            if self.repondeur is not None:
                await self.repondeur.garder_charge()  # 1re réponse du live sans 13 s de chargement
            # plus fréquent en v1 : le début du live sert au bloc [MAINTENANT]
            await asyncio.sleep(120 if self.repondeur is not None else 300)

    async def _subscribe_chat(self, broadcaster_id: str) -> None:
        bot_id = str(getattr(self, "bot_id", "") or "")
        if not broadcaster_id or not bot_id:
            LOGGER.warning("Subscription impossible : owner_id ou bot_id manquant.")
            return
        subs = [eventsub.ChatMessageSubscription(broadcaster_user_id=broadcaster_id, user_id=bot_id)]
        try:
            resp = await self.multi_subscribe(subs)
            errors = getattr(resp, "errors", None)
            if not errors:
                LOGGER.info("Abonné au chat de %s", broadcaster_id)
                return
            if any(_already_exists(e) for e in errors):
                LOGGER.info("Souscription chat déjà active (409), rien à faire.")
            else:
                LOGGER.warning("Echec souscription chat : %s", errors)
        except Exception as e:
            if _already_exists(e):
                LOGGER.info("Souscription chat déjà active (409), rien à faire.")
            else:
                LOGGER.warning("Exception souscription chat : %s", e)

    async def event_oauth_authorized(self, payload) -> None:
        payload_user_id = str(getattr(payload, "user_id", "") or "")
        if not payload_user_id:
            LOGGER.error("OAuth reçue sans user_id : token ignoré, refaire l'autorisation.")
            return

        bot_id = str(getattr(self, "bot_id", "") or "")
        is_bot = payload_user_id == bot_id
        role = "bot" if is_bot else "streamer"

        self.token_store.set_token(
            role=role,
            access_token=payload.access_token,
            refresh_token=payload.refresh_token,
            expires_in=getattr(payload, "expires_in", None),
            scopes=getattr(payload, "scopes", None),
            user_id=payload_user_id,
        )

        if not await self._inject(role, payload.access_token, payload.refresh_token):
            LOGGER.error("add_token %s échoué malgré OAuth.", role)

        if is_bot:
            LOGGER.info("Token du bot ajouté et persisté.")
            return

        LOGGER.info("Token streamer ajouté et persisté.")
        await self._subscribe_chat(payload_user_id)
        from dantek_bot_twitch.modules import ban_partage
        await ban_partage.abonner(self)  # nouveaux scopes : pas besoin de relancer le bot

    async def event_ready(self) -> None:
        LOGGER.info("[OK] AutoBot prêt.")
