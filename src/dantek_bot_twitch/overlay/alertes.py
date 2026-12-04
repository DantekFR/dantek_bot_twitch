"""Alertes maison : traduit les événements Twitch (EventSub) en alertes de l'overlay.

Activé par OVERLAY_ALERTES=1 (en plus de OVERLAY=1). Tant que StreamElements affiche encore ses alertes, laisser à 0
pour éviter les doublons. Droits : `moderator:read:followers` (follows, déjà présent) ; abonnements, cadeaux et raids
arrivent par la notification du chat (`user:read:chat` du bot) ; les bits par les messages du chat.
"""

import logging

LOGGER = logging.getLogger("Alertes")


def _nom(user, defaut: str = "Quelqu'un") -> str:
    if user is None:
        return defaut
    return getattr(user, "display_name", None) or getattr(user, "name", None) or defaut


def depuis_notification(p) -> tuple[str, str, dict] | None:
    """Notification du chat (channel.chat.notification) -> (genre, nom, détails), ou None si ce n'est pas une alerte."""
    type_ = getattr(p, "notice_type", "") or ""
    nom = "Anonyme" if getattr(p, "anonymous", False) else _nom(getattr(p, "chatter", None))
    if type_ == "sub" and p.sub is not None:
        return "sub", nom, {"mois": int(getattr(p.sub, "months", 1) or 1)}
    if type_ == "resub" and p.resub is not None:
        return "resub", nom, {"mois": int(getattr(p.resub, "cumulative_months", 0) or getattr(p.resub, "months", 1))}
    if type_ == "community_sub_gift" and p.community_sub_gift is not None:
        return "cadeau", nom, {"nombre": int(p.community_sub_gift.total)}
    if type_ == "sub_gift" and p.sub_gift is not None:
        # les cadeaux groupés arrivent aussi un par un : seule l'annonce groupée fait une alerte
        if getattr(p.sub_gift, "community_gift_id", None):
            return None
        return "cadeau", nom, {"nombre": 1}
    if type_ == "raid" and p.raid is not None:
        return "raid", _nom(getattr(p.raid, "user", None), nom), {"nombre": int(p.raid.viewer_count)}
    return None


async def abonner(bot) -> None:
    """Abonnements EventSub nécessaires aux alertes (déjà actifs : sans gravité)."""
    from twitchio import eventsub

    owner, bot_id = str(bot.config.owner_id), str(getattr(bot, "bot_id", "") or bot.config.bot_id)
    for sub in (eventsub.ChannelFollowSubscription(broadcaster_user_id=owner, moderator_user_id=owner),
                eventsub.ChatNotificationSubscription(broadcaster_user_id=owner, user_id=bot_id)):
        try:
            await bot.multi_subscribe([sub])
        except Exception as exc:
            LOGGER.info("Abonnement %s : %s", type(sub).__name__, exc)
    LOGGER.info("Alertes maison actives (follow, sub, cadeaux, raid, bits).")


async def abonner_moderation(bot) -> None:
    """Suppressions de messages, bans / exclusions, chat vidé : le chat de la scène DISCUSSION suit la modération,
    et les échanges supprimés par les modos sont marqués (un échec est donc signalé en avertissement)."""
    from twitchio import eventsub

    owner, bot_id = str(bot.config.owner_id), str(getattr(bot, "bot_id", "") or bot.config.bot_id)
    for cls in (eventsub.ChatMessageDeleteSubscription, eventsub.ChatClearUserMessagesSubscription,
                eventsub.ChatClearSubscription):
        try:
            res = await bot.multi_subscribe([cls(broadcaster_user_id=owner, user_id=bot_id)])
            from dantek_bot_twitch.modules.ban_partage import erreurs
            if refus := erreurs(res):  # twitchio range les refus dans le résultat au lieu de lever une exception
                raise RuntimeError("; ".join(refus))
        except Exception as exc:
            LOGGER.warning("Abonnement %s (suivi de la modération) : %s", cls.__name__, exc)


def morceaux(payload) -> list[dict]:
    """Message du chat -> morceaux affichables : texte, ou emote (id Twitch, image servie par le CDN de Twitch)."""
    out = []
    for f in getattr(payload, "fragments", None) or []:
        emote = getattr(f, "emote", None)
        if getattr(f, "type", "") == "emote" and emote is not None and getattr(emote, "id", None):
            out.append({"e": str(emote.id), "t": getattr(f, "text", "")})
        elif getattr(f, "text", ""):
            out.append({"t": f.text})
    return out or [{"t": getattr(payload, "text", "") or ""}]
