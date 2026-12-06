"""Commande !raid : chaînes suivies en live, même univers d'abord."""

from dantek_bot_twitch.modules import ban_partage, raid

DEV = {"software and game development", "science & technology"}
STREAMS = [
    {"user_name": "Gros_Jeu", "game_name": "Elden Ring", "viewer_count": 300},
    {"user_name": "Petit_Dev", "game_name": "Software and Game Development", "viewer_count": 4},
    {"user_name": "Moyen_Dev", "game_name": "Science & Technology", "viewer_count": 40},
    {"user_name": "Un_Seul", "game_name": "", "viewer_count": 1},
]


def test_ordre_selon_l_univers():
    assert [s["user_name"] for s in raid.propositions(STREAMS, "dev", DEV, 5)] == ["Moyen_Dev", "Petit_Dev", "Gros_Jeu", "Un_Seul"]
    assert [s["user_name"] for s in raid.propositions(STREAMS, "gaming", DEV, 2)] == ["Gros_Jeu", "Un_Seul"]


def test_texte():
    assert raid.texte([]) == "Aucune chaîne suivie n'est en live en ce moment."
    assert raid.texte(STREAMS[1:2] + STREAMS[3:]) == ("En live parmi les chaînes suivies : Petit_Dev (Software and Game "
                                                     "Development, 4 viewers) · Un_Seul (1 viewer)")


def test_scope_dans_le_lien():
    assert "user:read:follows" in ban_partage.lien_autorisation()
