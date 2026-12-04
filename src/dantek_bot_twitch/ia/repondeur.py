"""Réponses de l'IA au format prompt v1 (le format sur lequel le modèle a été entraîné).

Construit les blocs à partir de config/chaine.toml, du contexte du live (Twitch) et de la base du bot,
applique les plafonds en tokens, neutralise les jetons de contrôle écrits par les viewers, puis appelle Ollama.
"""

import logging
import re
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import aiohttp

from dantek_bot_twitch.ia.chaine import (
    DESCRIPTION_MAX_TOKENS, ConfigChaine, LiveContext, truncate_tokens,
)
from dantek_bot_twitch.ia.prompt_v1 import (
    ChatMessage, PromptInputs, ViewerProfile, apply_limits, build_messages, format_status, to_paris,
)

LOGGER = logging.getLogger("IA")

# Historique hors live : on ne remonte pas plus loin (« les historiques longs n'existent que pendant un live »)
HISTORY_OFFLINE = timedelta(hours=1)
HISTORY_MAX_ROWS = 80                  # le plafond en tokens (1 300) coupe de toute façon les plus anciens
# Réponses du bot gardées dans l'historique : seulement celles à l'auteur du message, des dernières minutes.
# Sinon le modèle recopie ses anciennes réponses à d'autres viewers, erreurs comprises (03/12 : « DanTek a
# mentionné que la V2 arrive demain… », une blague d un viewer, répétée à un autre).
BOT_REPLY_WINDOW = timedelta(minutes=5)
FOLLOW_TTL_FOLLOWER = 24 * 3600        # cache de la date de follow
FOLLOW_TTL_NON_FOLLOWER = 3600         # un non-follower peut follow pendant le live
OLLAMA_OPTIONS = {"num_predict": 150, "num_ctx": 4096}  # mêmes réglages que l'éval
# Réponse identique à une réponse du bot déjà dans l'historique (« encore un stp » du 04/12) : une seule nouvelle
# tentative, avec un peu de hasard. La température 0 donne sinon toujours la même phrase.
TEMPERATURE_REPRISE = 0.8
_REPONSE_BOT = re.compile(r"^\[\d\d:\d\d\] .+? \(bot\) : (?:@\S+\s+)?(.*)$", re.M)
RESUME_MAX_CHARS = 360  # une à deux phrases + faits récents datés : le bloc des profils est plafonné à 600 tokens

# Jetons de contrôle (Ministral / Mistral, Gemma, Qwen) : écrits en toutes lettres dans un message, ils
# deviendraient de vrais jetons pour le tokenizer. On casse la séquence avec une espace.
_CONTROL_BRACKET = re.compile(r"\[(\s*/?\s*)(INST|SYSTEM_PROMPT|AVAILABLE_TOOLS|TOOL_RESULTS|TOOL_CALLS|TOOL_CONTENT|"
                              r"IMG(?:_BREAK|_END)?|THINK|ARGS|CALL_ID)", re.IGNORECASE)
_CONTROL_ANGLE = re.compile(r"<(\s*/?\s*)(s|unk|pad|bos|eos|SPECIAL_\d+|start_of_turn|end_of_turn|start_of_image|"
                            r"end_of_image|think|\|im_start\||\|im_end\||\|endoftext\|)(\s*)>", re.IGNORECASE)
MENTION_RE = re.compile(r"@(\w{2,25})")
CITES_DEPUIS = timedelta(days=90)   # viewers vus dans le chat depuis : candidats à « cité sans @ »
SUITE_CITES = 180                   # s : une question sans nom (« c'était son anniversaire ? ») reprend les
                                    # viewers cités par le même auteur dans sa question précédente


def neutralize(text: str) -> str:
    text = _CONTROL_BRACKET.sub(lambda m: "[ " + m.group(1) + m.group(2), text)
    return _CONTROL_ANGLE.sub(lambda m: "< " + m.group(1) + m.group(2) + m.group(3) + ">", text)


def roles_label(roles: set[str], sub_months: int = 0) -> str:
    return format_status(set(roles), sub_months)


def clean_answer(raw: str, bot_name: str) -> str:
    """Une ligne, sans balise de réflexion ni préfixe « Nom : », 450 caractères max (limite Twitch 500)."""
    text = re.sub(r"<\s*think\s*>.*?<\s*/\s*think\s*>", "", raw or "", flags=re.IGNORECASE | re.DOTALL)
    text = " ".join(text.split())
    text = re.sub(rf"^(?:{re.escape(bot_name)}|Bot|Assistant)\s*:\s*", "", text, flags=re.IGNORECASE)
    return text[:450].strip()


def _cle_reponse(texte: str) -> str:
    """Réponse ramenée à ses mots (sans casse, ponctuation ni mention) pour repérer une répétition."""
    texte = re.sub(r"^@\S+\s+", "", texte.strip())
    return " ".join(re.findall(r"\w+", texte.casefold()))


def deja_repondu(answer: str, messages: list[dict]) -> bool:
    """La réponse reprend mot pour mot une réponse du bot présente dans l'historique du prompt."""
    cle = _cle_reponse(answer)
    if not cle or not messages:
        return False
    return any(_cle_reponse(m) == cle for m in _REPONSE_BOT.findall(messages[-1].get("content", "")))


def keep_bot_reply(text: str, created_at: int, author: str, now: datetime) -> bool:
    """Réponse du bot « @pseudo … » : gardée si elle s'adresse à l'auteur du message et date de moins de
    BOT_REPLY_WINDOW. Les messages du bot qui ne visent personne (annonces, commandes) restent."""
    text = text.strip()
    if not text.startswith("@"):
        return True
    cible = text[1:].split(maxsplit=1)[0].rstrip(",:;.!?") if len(text) > 1 else ""
    if not author or cible.casefold() != author.lstrip("@").casefold():
        return False
    return now.timestamp() - created_at <= BOT_REPLY_WINDOW.total_seconds()


@dataclass
class Auteur:
    viewer_id: str
    name: str            # nom affiché
    roles: set[str]      # rôles Twitch en anglais (broadcaster, moderator, vip, subscriber)
    sub_months: int = 0


class RepondeurV1:
    def __init__(self, bot, chaine: ConfigChaine, count_tokens, *, url: str, model: str, temperature: float = 0.0):
        self.bot = bot
        self.chaine = chaine
        self.count = count_tokens
        self.url = url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self._scope_warned = False
        self._derniers_cites: dict[str, tuple[float, list[tuple[str, str]]]] = {}   # auteur -> (quand, cités)

    # --- Données ---

    async def _followed_at(self, viewer_id: str) -> date | None:
        """Date de follow (Helix /channels/followers, token streamer avec moderator:read:followers), en cache."""
        storage = self.bot.storage
        cached = storage.get_follow(viewer_id)
        now = int(time.time())
        if cached is not None:
            followed, checked = cached
            ttl = FOLLOW_TTL_FOLLOWER if followed else FOLLOW_TTL_NON_FOLLOWER
            if now - checked < ttl:
                return date.fromisoformat(followed[:10]) if followed else None
        entry = self.bot.token_store.get("streamer") or {}
        token = entry.get("access_token")
        if not token:
            return date.fromisoformat(cached[0][:10]) if cached and cached[0] else None
        cfg = self.bot.config
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    "https://api.twitch.tv/helix/channels/followers",
                    params={"broadcaster_id": cfg.owner_id, "user_id": viewer_id},
                    headers={"Authorization": f"Bearer {token}", "Client-Id": cfg.twitch_client_id},
                    timeout=aiohttp.ClientTimeout(total=8),
                ) as resp:
                    if resp.status in (401, 403):
                        if not self._scope_warned:
                            LOGGER.warning("Date de follow inaccessible (HTTP %s) : refaire l'OAuth streamer avec "
                                           "moderator:read:followers. Profils vides en attendant.", resp.status)
                            self._scope_warned = True
                        return None
                    if resp.status != 200:
                        return date.fromisoformat(cached[0][:10]) if cached and cached[0] else None
                    data = (await resp.json()).get("data") or []
        except Exception as exc:
            LOGGER.debug("followers exception : %s", exc)
            return date.fromisoformat(cached[0][:10]) if cached and cached[0] else None
        followed = data[0].get("followed_at") if data else None
        storage.set_follow(viewer_id, followed)
        return date.fromisoformat(followed[:10]) if followed else None

    def _last_seen(self, viewer_id: str, live: LiveContext, now: datetime) -> date | None:
        """Dernier live où le viewer a écrit, live en cours exclu (hors live : avant les 6 dernières heures)."""
        before = live.started_at or (now - timedelta(hours=6))
        ts = self.bot.storage.last_seen_before(viewer_id, int(before.timestamp()))
        return to_paris(datetime.fromtimestamp(ts, timezone.utc)).date() if ts else None

    async def _profile(self, viewer_id: str, name: str, roles: set[str], sub_months: int,
                       live: LiveContext, now: datetime) -> ViewerProfile | None:
        """Profil d'un follower ; un non-follower (et le streamer lui-même) n'a pas de profil."""
        if "broadcaster" in roles:
            return None
        followed = await self._followed_at(viewer_id)
        if followed is None:
            return None
        return ViewerProfile(
            name=name,
            status=roles_label(roles | {"follower"}, sub_months),
            followed_at=followed,
            last_seen=self._last_seen(viewer_id, live, now),
            summary=self._resume(viewer_id),
        )

    def _resume(self, viewer_id: str) -> str:
        """Résumé de fin de live (viewer_memory, écrit par scripts/appliquer_resumes.py) ; vide = « (aucun souvenir) »."""
        texte = " ".join((self.bot.storage.get_viewer_facts(viewer_id) or "").split())
        return neutralize(texte)[:RESUME_MAX_CHARS]

    def _history(self, channel_id: str, live: LiveContext, now: datetime, author: str = "") -> list[ChatMessage]:
        since = live.started_at or (now - HISTORY_OFFLINE)
        rows = self.bot.storage.history_rows(channel_id, int(since.timestamp()), HISTORY_MAX_ROWS)
        out = []
        for r in rows:
            if r["is_bot"] and not keep_bot_reply(r["text"] or "", r["created_at"], author, now):
                continue
            roles = {"bot"} if r["is_bot"] else set(filter(None, (r["roles"] or "").split(",")))
            out.append(ChatMessage(
                author=r["viewer"] or "viewer",
                status=roles_label(roles, r["sub_months"] or 0),
                text=neutralize(r["text"] or ""),
                sent_at=datetime.fromtimestamp(r["created_at"], timezone.utc),
            ))
        return out

    async def build_inputs(self, auteur: Auteur, message: str, channel_id: str) -> PromptInputs:
        """À appeler AVANT d'enregistrer le message courant (il ne doit pas être dans l'historique)."""
        live: LiveContext = getattr(self.bot, "live", None) or LiveContext()
        now = datetime.now(timezone.utc)
        profiles = []
        p = await self._profile(auteur.viewer_id, auteur.name, auteur.roles, auteur.sub_months, live, now)
        if p:
            profiles.append(p)
        seen = {auteur.name.lower(), self.chaine.bot_name.lower()}
        for login in MENTION_RE.findall(message):
            if login.lower() in seen:
                continue
            seen.add(login.lower())
            vid = self.bot.storage.viewer_id_by_name(login)
            if not vid:
                continue
            name = self.bot.storage.display_name(vid) or login
            roles, months = self.bot.storage.last_roles(vid)
            mp = await self._profile(vid, name, roles, months, live, now)
            if mp:
                profiles.append(mp)
        # viewers cités SANS @ : pseudo écrit, dit au micro (« Pixel Nomade TV ») ou surnom (config/surnoms.toml)
        from dantek_bot_twitch.ia.viewers_cites import viewers_cites
        cfg = getattr(self.bot, "config", None)
        exclus = {str(auteur.viewer_id), str(getattr(cfg, "owner_id", "") or "")}
        connus = self.bot.storage.viewers_connus(channel_id, int((now - CITES_DEPUIS).timestamp()))
        cites = viewers_cites(message, connus, self.chaine.surnoms, exclus)
        mentions = [m for m in MENTION_RE.findall(message) if m.lower() not in seen]
        cle, maintenant = str(auteur.viewer_id), time.time()
        if cites or mentions:
            self._derniers_cites[cle] = (maintenant, cites)
        else:
            # question enchaînée sans nom (« il me semblait que c'était son anniversaire ») : mêmes viewers
            quand, avant = self._derniers_cites.get(cle, (0.0, []))
            if maintenant - quand <= SUITE_CITES:
                cites = avant
                self._derniers_cites[cle] = (maintenant, avant)
        for vid, login in cites:
            if login.lower() in seen:
                continue
            seen.add(login.lower())
            name = self.bot.storage.display_name(vid) or login
            roles, months = self.bot.storage.last_roles(vid)
            mp = await self._profile(vid, name, roles, months, live, now)
            if mp:
                profiles.append(mp)
        fiche = self.chaine.categories.get(live.category or "", {}) if live.category else {}
        description = fiche.get("description")
        if description:
            description = truncate_tokens(str(description), DESCRIPTION_MAX_TOKENS, self.count)
        return PromptInputs(
            bot_name=self.chaine.bot_name,
            facts=self.chaine.faits_du_live(live.category if live.started_at else None),
            emotes=self.chaine.emotes,
            now=now,
            profiles=profiles,
            history=self._history(channel_id, live, now, auteur.name),
            author=auteur.name,
            message=neutralize(message),
            category=live.category if live.started_at else None,
            genres=list(fiche.get("genres") or []) or None,
            description=description or None,
            stream_start=live.started_at,
            title=live.title,
        )

    def messages(self, inputs: PromptInputs) -> list[dict]:
        return build_messages(apply_limits(inputs, self.count))

    # --- Modèle ---

    async def ask(self, messages: list[dict]) -> str | None:
        answer = await self._ask(messages, self.temperature)
        if answer and deja_repondu(answer, messages):
            LOGGER.info("IA : réponse déjà donnée, nouvelle tentative")
            autre = await self._ask(messages, TEMPERATURE_REPRISE)
            if autre and not deja_repondu(autre, messages):
                return autre
        return answer

    async def garder_charge(self) -> None:
        """Recharge le modèle s'il n'est plus en mémoire sur le serveur Ollama (le Deck).

        keep_alive=-1 ne suffit pas : le 04/12, le modèle était déchargé et la 1re réponse a pris 25 s (13 s de
        chargement + 12 s de prompt). Appelé toutes les 2 min par la boucle de contexte du bot."""
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{self.url}/api/ps", timeout=aiohttp.ClientTimeout(total=5)) as r:
                    charges = [m.get("name", "") for m in (await r.json()).get("models", [])] if r.status == 200 else None
                if charges is None or any(n.split(":")[0] == self.model.split(":")[0] for n in charges):
                    return
                t = time.time()
                async with session.post(f"{self.url}/api/generate", json={"model": self.model, "keep_alive": -1},
                                        timeout=aiohttp.ClientTimeout(total=60)) as r:
                    await r.read()
                LOGGER.info("IA : modèle %s rechargé sur le serveur (%.1f s)", self.model, time.time() - t)
        except Exception as exc:
            LOGGER.debug("Préchargement du modèle : %s", exc)

    async def _ask(self, messages: list[dict], temperature: float) -> str | None:
        payload = {"model": self.model, "messages": messages, "stream": False,
                   "options": {**OLLAMA_OPTIONS, "temperature": temperature}, "keep_alive": -1}
        if any(k in self.model.lower() for k in ("qwen", "gemma")):
            payload["think"] = False  # modèles à réflexion : désactivée (comme au banc)
        t = time.time()
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(f"{self.url}/api/chat", json=payload,
                                        timeout=aiohttp.ClientTimeout(total=40)) as resp:
                    if resp.status != 200:
                        LOGGER.error("Ollama HTTP %s : %s", resp.status, (await resp.text())[:300])
                        return None
                    data = await resp.json()
        except Exception as exc:
            LOGGER.error("Ollama injoignable : %s", exc)
            return None
        answer = clean_answer((data.get("message") or {}).get("content", ""), self.chaine.bot_name)
        self.derniere_latence_ms = int((time.time() - t) * 1000)
        LOGGER.info("IA %s : %.1f s, prompt %s tokens, réponse %s tokens", self.model, time.time() - t,
                    data.get("prompt_eval_count"), data.get("eval_count"))
        return answer or None

    def journaliser(self, channel_id: str, viewer_id: str, viewer: str, source: str, messages: list[dict],
                    answer: str, message_id: str | None = None, source_message_id: str | None = None) -> int | None:
        """Garde le prompt exact et la réponse (boucle d'apprentissage) ; une erreur ici ne bloque jamais le bot.

        message_id : le message envoyé par le bot ; source_message_id : celui du viewer (suivi de la modération).
        Renvoie le numéro de l'échange (None en cas d'erreur)."""
        try:
            return self.bot.storage.log_ia_echange(channel_id, viewer_id, viewer, source, self.model, messages, answer,
                                                   getattr(self, "derniere_latence_ms", None),
                                                   message_id if isinstance(message_id, str) else None,
                                                   source_message_id if isinstance(source_message_id, str) else None)
        except Exception as exc:
            LOGGER.warning("Journal des échanges : %s", exc)
            return None
