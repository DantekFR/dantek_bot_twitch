"""Chat partagé : un compte banni définitivement par la chaîne partenaire est banni aussi sur la chaîne de DanTek.

Origine : live du 30/11 au soir. Un bot de spam écrivait chez la chaîne partenaire, son message s'affichait chez DanTek
par le chat partagé ; banni là-bas, il ne l'était pas chez DanTek (« c'est bizarre que ça me le bannit pas »), qui a dû
le bannir à la main. Twitch ne le bloque que le temps de la session partagée : le bot rend le ban durable.

Garde-fous :
- seulement un ban définitif (pas les exclusions temporaires) fait par une AUTRE chaîne de la session ;
- jamais DanTek ni le bot ;
- un viewer connu de la chaîne (a déjà écrit dans le chat de DanTek, ou l'a suivi) n'est PAS banni automatiquement :
  le cas est signalé dans le journal et dans le fil de la page /admin, DanTek décide.
- BAN_PARTAGE=0 dans le .env coupe tout.

Twitch : abonnement channel.moderate v2 et ban par l'API, avec le jeton « streamer », qui doit avoir les scopes de SCOPES.
"""
import logging
import os
import time

LOGGER = logging.getLogger("BanPartage")

# channel.moderate v2 exige tous ces scopes (lecture) ; moderator:manage:banned_users sert aussi à bannir.
SCOPES = (
    "moderator:manage:banned_users",
    "moderator:read:blocked_terms",
    "moderator:read:chat_settings",
    "moderator:read:unban_requests",
    "moderator:read:chat_messages",
    "moderator:read:warnings",
    "moderator:read:moderators",
    "moderator:read:vips",
)
# scopes déjà donnés au jeton streamer, à garder dans le lien de réautorisation
SCOPES_EXISTANTS = ("channel:bot", "moderator:read:followers", "channel:manage:redemptions",
                    "channel:edit:commercial", "channel:read:ads",  # pubs (modules/pubs.py)
                    "channel:manage:ads",  # pub automatique repoussée pendant une rafale de Cheer (18/12)
                    "user:read:follows",  # !raid (modules/raid.py)
                    "channel:manage:polls",  # !sondage et sondages à l'oral (modules/sondage.py)
                    "channel:manage:predictions")  # !prediction et prédictions à l'oral (modules/prediction.py, 13/12)


def lien_autorisation() -> str:
    """Lien à ouvrir par DanTek (connecté avec son compte de streamer) pour donner les nouveaux scopes au bot."""
    return "http://localhost:4343/oauth?scopes=" + "%20".join(SCOPES_EXISTANTS + SCOPES) + "&force_verify=true"


def actif() -> bool:
    return os.getenv("BAN_PARTAGE", "1") != "0"


def decision(payload, owner_id: str, bot_id: str, viewer_connu) -> tuple[str, dict] | None:
    """Événement channel.moderate -> ("bannir" | "connu" | "ignore", infos), ou None si ce n'est pas un ban partagé.

    viewer_connu(user_id) -> bool : vrai si le compte a déjà écrit dans le chat de la chaîne ou l'a suivie."""
    if getattr(payload, "action", "") != "shared_chat_ban":
        return None
    ban = getattr(payload, "shared_chat_ban", None)
    user = getattr(ban, "user", None)
    uid = str(getattr(user, "id", "") or "")
    source = getattr(payload, "source_broadcaster", None)
    source_id = str(getattr(source, "id", "") or "")
    infos = {
        "user_id": uid,
        "nom": getattr(user, "display_name", None) or getattr(user, "name", "") or uid,
        "source": getattr(source, "display_name", None) or getattr(source, "name", "") or source_id,
        "raison": getattr(ban, "reason", None) or "",
    }
    if not uid or uid in (str(owner_id), str(bot_id)) or not source_id or source_id == str(owner_id):
        return "ignore", infos
    if viewer_connu(uid):
        return "connu", infos
    return "bannir", infos


def raison_ban(infos: dict) -> str:
    texte = f"Banni chez {infos['source']} pendant le chat partagé (ban repris par le bot)"
    if infos.get("raison"):
        texte += f" : {infos['raison']}"
    return texte[:500]  # limite de l'API Twitch


def viewer_connu_dans(storage):
    """Fonction viewer_connu() branchée sur la base du bot (sans base : personne n'est connu)."""
    def connu(uid: str) -> bool:
        if storage is None:
            return False
        try:
            return storage.last_seen_before(uid, int(time.time()) + 1) is not None or storage.follow_deja_vu(uid)
        except Exception as exc:
            LOGGER.debug("Viewer connu ? %s", exc)
            return False
    return connu


def erreurs(res) -> list[str]:
    """Refus d'un multi_subscribe de twitchio (il ne lève pas d'exception : les échecs sont dans res.errors).
    Un abonnement déjà existant (409, gardé par Twitch d'un démarrage à l'autre) n'est pas un refus."""
    out = []
    for e in getattr(res, "errors", None) or []:
        err = getattr(e, "error", e)
        if getattr(err, "status", None) == 409 or "already exists" in str(err):
            continue
        out.append(str(err))
    return out


async def abonner(bot) -> None:
    """Abonnement channel.moderate v2 sur la chaîne de DanTek (jeton streamer). Scopes manquants : avertissement."""
    if not actif():
        return
    from twitchio import eventsub

    owner = str(bot.config.owner_id)
    try:
        res = await bot.multi_subscribe([eventsub.ChannelModerateV2Subscription(broadcaster_user_id=owner,
                                                                                moderator_user_id=owner)])
        if refus := erreurs(res):  # twitchio ne lève pas d'exception : les refus sont dans le résultat
            raise RuntimeError("; ".join(refus))
        LOGGER.info("Bans du chat partagé suivis (un compte banni chez le partenaire sera banni ici aussi).")
    except Exception as exc:
        LOGGER.warning("Bans du chat partagé NON suivis (%s). Il manque sans doute des autorisations au jeton streamer :"
                       " ouvrir %s connecté avec le compte de la chaîne.", exc, lien_autorisation())


async def traiter(bot, payload) -> str | None:
    """Applique la décision. Renvoie ce qui a été fait (pour les tests et le journal)."""
    if not actif():
        return None
    owner = str(bot.config.owner_id)
    bot_id = str(getattr(bot, "bot_id", "") or getattr(bot.config, "bot_id", "") or "")
    res = decision(payload, owner, bot_id, viewer_connu_dans(getattr(bot, "storage", None)))
    if res is None:
        return None
    quoi, infos = res
    overlay = getattr(bot, "overlay", None)
    if quoi == "ignore":
        return quoi
    if quoi == "connu":
        LOGGER.warning("Ban partagé NON repris : %s, banni chez %s, est un viewer connu de la chaîne (à décider).",
                       infos["nom"], infos["source"])
        if overlay is not None:
            overlay.diffuser("ban_partage", statut="connu", nom=infos["nom"], source=infos["source"])
        return quoi
    try:
        await bot.create_partialuser(owner).ban_user(moderator=owner, user=infos["user_id"], reason=raison_ban(infos))
    except Exception as exc:
        LOGGER.warning("Ban partagé de %s (banni chez %s) impossible : %s", infos["nom"], infos["source"], exc)
        if overlay is not None:
            overlay.diffuser("ban_partage", statut="echec", nom=infos["nom"], source=infos["source"])
        return "echec"
    LOGGER.info("Ban partagé repris : %s, banni chez %s, est banni ici aussi.", infos["nom"], infos["source"])
    if overlay is not None:
        overlay.diffuser("ban_partage", statut="banni", nom=infos["nom"], source=infos["source"])
    return "banni"
