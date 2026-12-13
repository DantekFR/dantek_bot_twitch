"""Just Chatting garde l'univers du live (09/12 : relance « de jeu » et fenêtre jaune en plein live dev)."""
from collections import deque
from types import SimpleNamespace

from dantek_bot_twitch.modules.relance import Relance
from dantek_bot_twitch.overlay.serveur import Overlay, CATEGORIES_DEV


def _overlay(bot):
    o = Overlay.__new__(Overlay)
    o.bot = bot
    o.categories_dev = {c.strip().lower() for c in CATEGORIES_DEV.split(",")}
    o._dernier_univers = "gaming"
    o._chat = deque()
    return o


def test_just_chatting_garde_l_univers():
    bot = SimpleNamespace(categorie_chaine="Software and Game Development", live=None)
    o = _overlay(bot)
    assert o.univers() == "dev"
    bot.categorie_chaine = "Just Chatting"
    assert o.univers() == "dev" and o.neutre()
    bot.categorie_chaine = "Sons of the Forest"
    assert o.univers() == "gaming" and not o.neutre()
    bot.categorie_chaine = "Just Chatting"
    assert o.univers() == "gaming"


def test_pas_de_relance_en_just_chatting():
    bot = SimpleNamespace(categorie_chaine="Just Chatting", live=None)
    bot.overlay = _overlay(bot)
    assert Relance(bot)._gaming() is False
    bot.categorie_chaine = "Crimson Desert"
    assert Relance(bot)._gaming() is True
