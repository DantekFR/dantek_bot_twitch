"""Réponses du bot dans l'historique : seulement celles à l'auteur du message, récentes (03/12)."""

from datetime import datetime, timedelta, timezone

from dantek_bot_twitch.ia.repondeur import keep_bot_reply

NOW = datetime(2026, 12, 3, 10, 14, tzinfo=timezone.utc)
T = int(NOW.timestamp())


def test_reponse_a_un_autre_viewer_retiree():
    assert not keep_bot_reply("@Moustik DanTek a mentionné que la V2 arrive demain", T - 60, "Luna", NOW)


def test_reponse_au_meme_viewer_gardee_si_recente():
    assert keep_bot_reply("@Moustik Je te réponds : Go et Rust…", T - 60, "moustik", NOW)
    assert keep_bot_reply("@Moustik, oui", T - 300, "Moustik", NOW)


def test_reponse_ancienne_retiree():
    assert not keep_bot_reply("@Moustik Le chalumeau sert à…", T - 9 * 60, "Moustik", NOW)


def test_message_du_bot_sans_destinataire_garde():
    assert keep_bot_reply("Le vote est ouvert : !vote", T - 3600, "Luna", NOW)
