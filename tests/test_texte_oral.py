"""Texte lu par la voix du bot : plus de « bruit de bateau » (30/11), séries d'emotes imitées (02/12)."""

from dantek_bot_twitch.voix.texte_oral import texte_pour_la_voix as v


def test_lettres_repetees_30_11():
    assert v("Moustik dit : " + "a" * 104) == "Moustik dit : aaa"
    assert v("noooooon !!!!!!!") == "nooon !!!"


def test_serie_d_emotes_02_12():
    assert v("Moustik dit : " + " ".join(["PewPewPew"] * 28)) == "Moustik dit : Pew Pew Pew"
    assert v("pew pew pew pew pew attention") == "pew pew pew attention"


def test_motifs_colles():
    assert v("hahahahahahaha") == "ha ha ha"
    assert v("lol mdr lol mdr lol mdr lol mdr lol mdr") == "lol mdr lol mdr lol mdr"


def test_texte_normal_intact():
    for t in ("Bonne nuit les amis, à demain !", "coco et papa vont au bonbon", "Tu préfères une puff ou un cigare ?",
              "Il est 22h, on lance la partie", "1000000 de bits", "KEKW", "aaa", "ok ok ok"):
        assert v(t) == t


def test_tapage_au_clavier_coupe():
    assert len(v("qsdfghjklmazertyuiopwxcvbnqsdfghjklmazerty")) == 30
