"""!pub et « lance la pub » (Alt+C) : pub tout de suite (09/12 : pub automatique tombée en plein code)."""
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.modules import pubs
from dantek_bot_twitch.voix import commandes_orales as co


def test_reconnue_a_la_voix():
    for t in ("Lance la pub.", "Tekia, lance la pub s'il te plaît", "pub", "Mets la pub maintenant",
              # 17/12 : ce que Whisper a écrit en live
              "Poubelle.", "Elle lance la pub", "Tekia, poubelle", "Lance la poubelle"):
        d = co.reconnaitre(t)
        assert d is not None and d.commande == "pub", t
    for t in ("La pub tombe quand ?", "pas de pub", "c'est quoi cette pub ?",
              # 17/12 (un viewer) : « poubelle » dans une conversation ne lance jamais rien
              "Vide la poubelle", "Sors la poubelle stp", "La poubelle est pleine", "Pas la poubelle",
              "Elle est où la poubelle ?"):
        d = co.reconnaitre(t)
        assert d is None or d.commande != "pub", t


def _pubs(live=True):
    envoyes = []
    bot = SimpleNamespace(live=SimpleNamespace(started_at=datetime.now(timezone.utc) if live else None),
                          config=SimpleNamespace(owner_id="1"))
    p = pubs.Pubs.__new__(pubs.Pubs)
    p.bot, p.derniere = bot, 0.0

    async def lancer(duree):
        return True, "3 minutes"

    async def planning():
        return None

    async def chat(t):
        envoyes.append(t)

    p.lancer, p.planning, p._chat = lancer, planning, chat
    return p, envoyes


@pytest.mark.asyncio
async def test_lancee_puis_refusee_8_min():
    p, envoyes = _pubs()
    assert await p.maintenant() == (True, "")
    assert envoyes and "3 minutes" in envoyes[0]
    ok, phrase = await p.maintenant()
    assert not ok and "8 minutes" in phrase


@pytest.mark.asyncio
async def test_hors_live():
    p, envoyes = _pubs(live=False)
    ok, phrase = await p.maintenant()
    assert not ok and envoyes == []


def _avec_pub_dans(p, secondes, rafale):
    """18/12 : pub automatique dans N secondes ; rafale = un viewer enchaîne les Cheer."""
    repousses = []

    async def planning():
        return {"next_ad_at": str(int(time.time() + secondes))}

    async def repousser():
        repousses.append(1)
        return True, "reports restants : 2"

    p.planning, p.repousser, p.avance, p.prevenu = planning, repousser, 300, None
    p.bot.commandes = SimpleNamespace(_rafale=SimpleNamespace(groupes={"1": object()} if rafale else {}))
    return repousses


def test_pub_repoussee_pendant_une_rafale_de_cheer():
    import asyncio
    p, envoyes = _pubs()
    repousses = _avec_pub_dans(p, 90, rafale=True)
    assert asyncio.run(p.verifier()) == "repoussee" and repousses == [1] and envoyes == []


def test_pub_pas_repoussee_sans_rafale_ni_trop_tot():
    import asyncio
    p, envoyes = _pubs()
    repousses = _avec_pub_dans(p, 90, rafale=False)
    assert asyncio.run(p.verifier()) == "prevenu" and repousses == []
    p, envoyes = _pubs()
    repousses = _avec_pub_dans(p, 250, rafale=True)   # encore loin : on prévient seulement
    assert asyncio.run(p.verifier()) == "prevenu" and repousses == []
