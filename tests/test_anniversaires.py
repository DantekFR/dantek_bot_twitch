"""Anniversaires de naissance (!anniv) et de follow fêtés par Dantekos."""

import asyncio
from datetime import date
from types import SimpleNamespace

from dantek_bot_twitch.modules import anniversaires as a
from dantek_bot_twitch.modules.storage import Database


def test_lecture_des_dates():
    assert a.lire_date("12/03") == (12, 3)
    assert a.lire_date(" 1 - 9 ") == (1, 9)
    assert a.lire_date("12.03") == (12, 3)
    assert a.lire_date("1er mars") == (1, 3)
    assert a.lire_date("15 aout") == (15, 8)
    assert a.lire_date("15 déc") == (15, 12)
    assert a.lire_date("29/02") == (29, 2)
    assert a.lire_date("31/04") is None
    assert a.lire_date("12/03/1990") is None   # jamais l'année
    assert a.lire_date("15 ju") is None        # juin ou juillet ?
    assert a.lire_date("coucou") is None
    assert a.en_clair(1, 3) == "1er mars"


def test_jour_j():
    assert a.est_son_anniversaire(12, 3, date(2027, 3, 12))
    assert not a.est_son_anniversaire(12, 3, date(2027, 3, 13))
    assert a.est_son_anniversaire(29, 2, date(2027, 2, 28))      # année non bissextile
    assert not a.est_son_anniversaire(29, 2, date(2028, 2, 28))  # bissextile : le 29


def test_paliers_de_follow():
    f = date(2026, 11, 30)
    assert a.palier_follow(f, date(2026, 12, 29)) is None
    assert a.palier_follow(f, date(2026, 12, 30)) == ("1mois", "1 mois")
    assert a.palier_follow(f, date(2027, 1, 6)) == ("1mois", "1 mois")      # 7 jours de retard : encore fêté
    assert a.palier_follow(f, date(2027, 1, 7)) is None
    assert a.palier_follow(f, date(2027, 1, 20)) is None                    # 2 mois : pas un palier
    assert a.palier_follow(f, date(2027, 3, 2)) == ("3mois", "3 mois")      # 30/02 n'existe pas : le 28
    assert a.palier_follow(f, date(2027, 5, 30)) == ("6mois", "6 mois")
    assert a.palier_follow(f, date(2027, 11, 30)) == ("1an", "1 an")
    assert a.palier_follow(f, date(2028, 12, 3)) == ("2an", "2 ans")
    assert a.palier_follow(date(2026, 1, 31), date(2026, 2, 28)) == ("1mois", "1 mois")
    assert a.palier_follow(f, date(2026, 11, 30)) is None                   # le jour du follow


class Bot:
    def __init__(self, tmp_path, follow=None, voix=True):
        self.storage = Database(tmp_path / "bot.db")
        self.config = SimpleNamespace(owner_id="1")
        self.envois, self.dits = [], []
        self.commandes = SimpleNamespace(_send_bot_message=self._envoi)
        self.oral = SimpleNamespace(parler=self._parler) if voix else None
        self.repondeur = SimpleNamespace(_followed_at=self._follow)
        self._date_follow = follow

    async def _envoi(self, texte, cible):
        self.envois.append((texte, cible))
        return True

    async def _parler(self, texte, **ctx):
        self.dits.append(texte)
        return True

    async def _follow(self, viewer_id):
        return self._date_follow


def test_commande_anniv(tmp_path):
    b = Bot(tmp_path)
    an = a.Anniversaires(b)
    assert "!anniv 12/03" in an.commande("42", "Moustik", "")
    assert an.commande("42", "Moustik", "12/03") == "C'est noté Moustik : je te le souhaiterai le 12 mars 🎂"
    assert "12 mars" in an.commande("42", "Moustik", "")
    assert "pas compris" in an.commande("42", "Moustik", "12/03/1990")
    assert b.storage.anniversaire("42") == (12, 3)
    assert "effacé" in an.commande("42", "Moustik", "oubli")
    assert b.storage.anniversaire("42") is None
    assert "n'avais pas" in an.commande("42", "Moustik", "oubli")


def test_fete_une_seule_fois(tmp_path):
    b = Bot(tmp_path, follow=date(2026, 6, 12))
    an = a.Anniversaires(b)
    b.storage.noter_anniversaire("42", "Moustik", 12, 12)
    fetes = asyncio.run(an._verifier("42", "Moustik", "1", ajd=date(2026, 12, 12)))
    assert fetes == [a.phrase_naissance("Moustik"), a.phrase_follow("Moustik", "6 mois")]
    assert [t for t, _ in b.envois] == fetes and b.dits == fetes
    assert asyncio.run(an._verifier("42", "Moustik", "1", ajd=date(2026, 12, 12))) == []   # 2e message
    assert asyncio.run(an._verifier("42", "Moustik", "1", ajd=date(2026, 12, 14))) == []   # même palier
    assert len(b.envois) == 2


def test_non_follower_et_voix_absente(tmp_path):
    b = Bot(tmp_path, follow=None, voix=False)
    an = a.Anniversaires(b)
    assert asyncio.run(an._verifier("7", "Kiwi_Rouge", "1", ajd=date(2026, 12, 12))) == []
    b.storage.noter_anniversaire("7", "Kiwi_Rouge", 12, 12)
    assert asyncio.run(an._verifier("7", "Kiwi_Rouge", "1", ajd=date(2026, 12, 12))) == [a.phrase_naissance("Kiwi_Rouge")]
    assert b.dits == [] and len(b.envois) == 1


def test_streamer_ignore(tmp_path):
    b = Bot(tmp_path)
    an = a.Anniversaires(b)
    an.au_message("1", "DanTek", "1", {"broadcaster"})
    assert not an._taches
