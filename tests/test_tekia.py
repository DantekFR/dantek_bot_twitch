"""Passage du bot sur le compte Tek_IA (11/12/2026) : mentions, mots d appel oraux, récompenses renommées."""

from types import SimpleNamespace

import pytest

from dantek_bot_twitch.modules import sondage
from dantek_bot_twitch.modules.commands import extract_mention_question
from dantek_bot_twitch.voix import commandes_orales as co
from dantek_bot_twitch.voix import recompense as rc
from dantek_bot_twitch.voix.recompense import RecompenseVoix


@pytest.mark.parametrize("texte", ["@tek_ia salut", "@Tek_IA salut"])
def test_mention_tek_ia(texte):
    assert extract_mention_question(texte) == "salut"


def test_plus_de_reponse_a_l_ancien_nom():
    assert extract_mention_question("@dantekos_bot salut") is None


def test_pas_de_mention():
    assert extract_mention_question("@tek_iaaa salut") is None


@pytest.mark.parametrize("phrase", ["Tekia, envoie le Discord", "Tékia, le Discord dans le chat stp"])
def test_mot_d_appel_oral(phrase):
    assert co.reconnaitre(phrase, []) == co.Demande("discord")


def test_sondage_oral_avec_tekia():
    action, d = sondage.analyser_oral("Tekia, lance un sondage. Quel boss on fait ensuite ? Le dragon ou la forteresse")
    assert action == "lancer"


class Rep:
    def __init__(self, status, data=None):
        self.status, self._data = status, data or {}

    async def json(self):
        return self._data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


@pytest.mark.asyncio
async def test_recompenses_renommees_sans_en_creer(monkeypatch):
    appels = []

    class Session:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def get(self, url, params=None, headers=None):
            return Rep(200, {"data": [{"title": "Pose une question à Dantekos (vocal)", "id": "A"},
                                      {"title": "Dantekos lit ton message", "id": "B"}]})

        def patch(self, url, params=None, headers=None, json=None):
            appels.append(("patch", params["id"], json["title"]))
            return Rep(200)

        def post(self, *a, **k):
            appels.append(("post",))
            return Rep(200, {"data": [{"id": "N"}]})

    monkeypatch.setattr(rc.aiohttp, "ClientSession", Session)
    bot = SimpleNamespace(config=SimpleNamespace(owner_id="1", twitch_client_id="c"),
                          token_store=SimpleNamespace(get=lambda r: {"access_token": "t"}))
    rec = RecompenseVoix(bot, oral=None)
    modes = await rec._recompenses()
    assert modes == {"A": "repondre", "B": "lire"}
    assert appels == [("patch", "A", "Pose une question à Tekia (vocal)"), ("patch", "B", "Tekia lit ton message")]
