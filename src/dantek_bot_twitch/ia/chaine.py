"""Config de la chaîne pour l'IA (config/chaine.toml) et contexte du live lu sur Twitch."""

import logging
import tomllib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import aiohttp

from dantek_bot_twitch.ia.prompt_v1 import render_emotes, render_facts

LOGGER = logging.getLogger("Chaine")

FACTS_MAX_TOKENS = 600
EMOTES_MAX_TOKENS = 400  # 19/12 : 23 émotes ; en v2 ce bloc est en cache
DESCRIPTION_MAX_TOKENS = 150


@dataclass
class ConfigChaine:
    bot_name: str = "Tek_IA"
    faits: list[str] = field(default_factory=list)
    emotes: dict[str, str] = field(default_factory=dict)
    categories: dict[str, dict] = field(default_factory=dict)
    surnoms: dict[str, str] = field(default_factory=dict)   # {surnom dit ou écrit: pseudo Twitch}, config/surnoms.toml
    jeu_solo: dict[str, str] = field(default_factory=dict)  # [jeu_solo] : nom, fait, fait_autre_jeu
    planning: dict = field(default_factory=dict)            # [planning] : ligne « {planning} » et commande !planning

    def faits_du_live(self, categorie: str | None) -> list[str]:
        """Faits donnés au modèle : la ligne « {jeu_solo} » dépend du jeu du live.

        Hors live ou sur le jeu solo : « fait ». Sur un autre jeu : « fait_autre_jeu », qui dit que le jeu solo
        n'est pas celui du live (sinon le modèle prend le jeu solo pour le jeu en cours, vu le 30/11).
        Sans [jeu_solo] dans la config, la ligne est retirée.
        Catégorie qui n'est pas un jeu (fiche avec jeu = false, ex. les lives dev) : « fait_hors_jeu », sans « jeu en
        cours » (le 04/12, « Software and Game Development » donnait des « lives de gamedev »).
        """
        nom = (self.jeu_solo.get("nom") or "").strip()
        hors_jeu = bool(categorie) and self.categories.get(categorie, {}).get("jeu") is False
        if nom and hors_jeu and self.jeu_solo.get("fait_hors_jeu"):
            modele = self.jeu_solo["fait_hors_jeu"]
        elif nom and categorie and categorie.casefold() != nom.casefold():
            modele = self.jeu_solo.get("fait_autre_jeu") or ""
        else:
            modele = self.jeu_solo.get("fait") or "" if nom else ""
        ligne = modele.replace("{jeu}", nom).strip()
        out = []
        from dantek_bot_twitch.modules.planning import fait as fait_planning

        for fait in self.faits:
            if fait == "{jeu_solo}":
                if ligne:
                    out.append(ligne)
            elif fait == "{planning}":
                if p := fait_planning(self.planning):
                    out.append(p)
            else:
                out.append(fait)
        return out


def load_surnoms(path: Path) -> dict[str, str]:
    """config/surnoms.toml (non versionné, contient de vrais pseudos) : [surnoms] « Élisabeth » = "pseudo_twitch"."""
    if not path.exists():
        return {}
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        LOGGER.warning("%s illisible (%s) : pas de surnoms.", path, exc)
        return {}
    return {str(k).strip(): str(v).strip() for k, v in (data.get("surnoms") or {}).items() if str(k).strip() and str(v).strip()}


def load_chaine(path: Path) -> ConfigChaine:
    if not path.exists():
        LOGGER.warning("%s absent : aucun fait ni emote donné à l'IA.", path)
        return ConfigChaine(surnoms=load_surnoms(path.parent / "surnoms.toml"))
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    emotes = {str(k): str(v).strip() for k, v in (data.get("emotes") or {}).items() if str(v).strip()}
    return ConfigChaine(
        bot_name=str(data.get("bot_name") or "Tek_IA"),
        faits=[str(f).strip() for f in data.get("faits") or [] if str(f).strip()],
        emotes=emotes,
        categories=dict(data.get("categories") or {}),
        surnoms=load_surnoms(path.parent / "surnoms.toml"),
        jeu_solo={str(k): str(v) for k, v in (data.get("jeu_solo") or {}).items()},
        planning=dict(data.get("planning") or {}),
    )


def check_limits(cfg: ConfigChaine, count_tokens) -> list[str]:
    """Avertissements si les blocs fixes dépassent les plafonds du format (à réduire dans chaine.toml)."""
    warnings = []
    n = count_tokens(render_facts(cfg.faits_du_live("(autre jeu)")))  # la variante la plus longue
    if n > FACTS_MAX_TOKENS:
        warnings.append(f"faits : {n} tokens > {FACTS_MAX_TOKENS}, à raccourcir dans chaine.toml")
    n = count_tokens(render_emotes(cfg.emotes))
    if n > EMOTES_MAX_TOKENS:
        warnings.append(f"emotes : {n} tokens > {EMOTES_MAX_TOKENS}, à réduire dans chaine.toml")
    return warnings


def truncate_tokens(text: str, max_tokens: int, count_tokens) -> str:
    """Coupe au dernier mot qui tient dans max_tokens (pour la description d'une catégorie)."""
    if count_tokens(text) <= max_tokens:
        return text
    words = text.split()
    lo, hi = 0, len(words)
    while lo < hi:  # recherche du plus long préfixe qui tient
        mid = (lo + hi + 1) // 2
        if count_tokens(" ".join(words[:mid]) + "…") <= max_tokens:
            lo = mid
        else:
            hi = mid - 1
    return " ".join(words[:lo]) + "…"


@dataclass
class LiveContext:
    """État du live lu sur Twitch (Helix /streams). started_at=None : pas de live en cours."""

    started_at: datetime | None = None
    title: str = ""
    category: str | None = None
    game_id: str = ""


async def fetch_live(client_id: str, token: str, broadcaster_id: str) -> LiveContext | None:
    """Helix GET /streams : None si l'appel échoue (on garde alors l'ancien contexte)."""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://api.twitch.tv/helix/streams",
                params={"user_id": broadcaster_id},
                headers={"Authorization": f"Bearer {token}", "Client-Id": client_id},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    LOGGER.warning("Helix streams HTTP %s", resp.status)
                    return None
                data = (await resp.json()).get("data") or []
    except Exception as exc:
        LOGGER.warning("Helix streams exception : %s", exc)
        return None
    if not data:
        return LiveContext()
    s = data[0]
    started = s.get("started_at")
    return LiveContext(
        started_at=datetime.fromisoformat(started.replace("Z", "+00:00")) if started else None,
        title=(s.get("title") or "").strip(),
        category=(s.get("game_name") or "").strip() or None,
        game_id=str(s.get("game_id") or ""),
    )


async def fetch_emote_codes(client_id: str, token: str, broadcaster_id: str) -> list[str] | None:
    """Codes des emotes de la chaîne (Helix /chat/emotes), pour signaler celles sans sens dans chaine.toml."""
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://api.twitch.tv/helix/chat/emotes",
                params={"broadcaster_id": broadcaster_id},
                headers={"Authorization": f"Bearer {token}", "Client-Id": client_id},
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    return None
                return [e["name"] for e in (await resp.json()).get("data") or [] if e.get("name")]
    except Exception:
        return None


async def fetch_emotes(client_id: str, token: str, broadcaster_id: str) -> dict[str, str] | None:
    """Emotes globales de Twitch et de la chaîne : {"code": id}. Sert à afficher l'image d'une emote dans la fenêtre
    de Tekia (le texte d'une réponse n'a pas les fragments du chat : on retrouve les emotes par leur code)."""
    out: dict[str, str] = {}
    try:
        async with aiohttp.ClientSession() as session:
            for url, params in (("https://api.twitch.tv/helix/chat/emotes/global", {}),
                                ("https://api.twitch.tv/helix/chat/emotes", {"broadcaster_id": broadcaster_id})):
                async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10),
                                       headers={"Authorization": f"Bearer {token}", "Client-Id": client_id}) as resp:
                    if resp.status != 200:
                        return None
                    for e in (await resp.json()).get("data") or []:
                        if e.get("name") and e.get("id"):
                            out[str(e["name"])] = str(e["id"])
    except Exception:
        return None
    return out


async def fetch_badges(client_id: str, token: str, broadcaster_id: str) -> dict[str, str] | None:
    """Images des badges du chat : {"set_id/version": url}. Ceux de la chaîne (abonné, bits…) remplacent les globaux."""
    out: dict[str, str] = {}
    try:
        async with aiohttp.ClientSession() as session:
            for url, params in (("https://api.twitch.tv/helix/chat/badges/global", {}),
                                ("https://api.twitch.tv/helix/chat/badges", {"broadcaster_id": broadcaster_id})):
                async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10),
                                       headers={"Authorization": f"Bearer {token}", "Client-Id": client_id}) as resp:
                    if resp.status != 200:
                        return None
                    for ens in (await resp.json()).get("data") or []:
                        for v in ens.get("versions") or []:
                            img = v.get("image_url_2x") or v.get("image_url_1x")
                            if img:
                                out[f"{ens.get('set_id')}/{v.get('id')}"] = img
    except Exception:
        return None
    return out

