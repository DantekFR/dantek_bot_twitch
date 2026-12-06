"""Séries de visionnage : Dantekos remercie à voix haute et lit le message du viewer."""

import asyncio
from types import SimpleNamespace

from dantek_bot_twitch.modules import series


def notif(type_="watch_streak", texte="  merci pour   les lives ! "):
    return SimpleNamespace(notice_type=type_, chatter=SimpleNamespace(display_name="Moustik", name="moustik"),
                           text=texte, watch_streak=SimpleNamespace(streak=15, points=450) if type_ == "watch_streak" else None)


def test_lecture_de_la_notification():
    assert series.depuis_notification(notif()) == ("Moustik", 15, "merci pour les lives !")
    assert series.depuis_notification(notif("sub")) is None
    assert series.phrase("Moustik", 15, "") == "Merci Moustik pour ta série de 15 lives d'affilée !"
    assert series.phrase("Moustik", 15, "salut").endswith("Moustik dit : salut")


class Bot:
    def __init__(self, voix=True):
        self.dits, self.envois = [], []
        self.config = SimpleNamespace(owner_id="1")
        self.oral = SimpleNamespace(parler=self._parler) if voix else None
        self.commandes = SimpleNamespace(_send_bot_message=self._envoi)

    async def _parler(self, texte, affiche=None, **ctx):
        self.dits.append((texte, affiche, ctx))
        return True

    async def _envoi(self, texte, cible):
        self.envois.append(texte)
        return True


def test_voix_puis_message():
    b = Bot()
    assert asyncio.run(series.Series(b).traiter("Moustik", 15, "salut le live")) == "voix"
    texte, affiche, ctx = b.dits[0]
    assert texte == "Merci Moustik pour ta série de 15 lives d'affilée ! Moustik dit : salut le live"
    assert affiche == "salut le live" and ctx == {"mode": "lire", "auteur": "Moustik"}
    assert not b.envois


def test_sans_voix_merci_dans_le_chat_sauf_essai():
    b = Bot(voix=False)
    assert asyncio.run(series.Series(b).traiter("Moustik", 15, "")) == "chat"
    assert b.envois == ["Merci @Moustik pour ta série de 15 lives d'affilée !"]
    b = Bot(voix=False)
    assert asyncio.run(series.Series(b).traiter("Moustik", 15, "", essai=True)) == "sans_voix"
    assert not b.envois


def test_recevoir_ignore_le_reste():
    async def go():
        s = series.Series(Bot())
        assert s.recevoir(notif("raid")) is False
        assert s.recevoir(notif()) is True
        await asyncio.sleep(0)
        await asyncio.gather(*s._taches)
        return s.bot.dits
    assert len(asyncio.run(go())) == 1
