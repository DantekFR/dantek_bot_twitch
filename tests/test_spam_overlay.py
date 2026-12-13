"""Pubs de vendeurs de viewers : jamais affichées dans l'overlay (08/12 au soir)."""
from dantek_bot_twitch.modules.commands import spam_overlay


def test_pubs_reconnues():
    for m in ("Best viewers twitch .ad (no space)", "best viewers on streamboo .com", "Cheap followers here",
              "Best viewers on dogehype . com", "viewers on xyz.shop"):
        assert spam_overlay(m), m


def test_messages_normaux_affiches():
    for m in ("salut DanTek ! ça parle de quoi ce soir ?", "t'as vu les viewers ce soir ?", "trop bien ce boss",
              "le site est sur dantek.fr", "ad vitam aeternam", "j'ai pas d'espace dans mon inventaire",
              "lol c'est fou", "il y a combien de viewers ?"):
        assert not spam_overlay(m), m
