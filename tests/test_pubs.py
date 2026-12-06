"""Pubs Twitch : lancées à la scène de pause, alerte avant une pub automatique."""

import asyncio
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.admin.api import ip_autorisee
from dantek_bot_twitch.modules import ban_partage, pubs


def test_instant_formats():
    assert pubs.instant("") is None and pubs.instant(None) is None and pubs.instant("0") is None
    assert pubs.instant("1700000000") == 1700000000.0
    assert pubs.instant("2026-12-06T12:00:00+00:00") == datetime(2026, 12, 6, 12, tzinfo=timezone.utc).timestamp()
    assert pubs.instant("2026-12-06T12:00:00Z") == datetime(2026, 12, 6, 12, tzinfo=timezone.utc).timestamp()


def test_duree(monkeypatch):
    monkeypatch.delenv("PUB_DUREE", raising=False)
    assert pubs.duree_pub(None) == 90
    assert pubs.duree_pub({"duration": 120}) == 120
    assert pubs.duree_pub({"duration": 600}) == 180
    monkeypatch.setenv("PUB_DUREE", "60")
    assert pubs.duree_pub({"duration": 120}) == 60
    assert pubs.texte_duree(90) == "1 min 30" and pubs.texte_duree(120) == "2 min" and pubs.texte_duree(30) == "30 s"


def test_a_prevenir_une_seule_fois():
    t = 1_000_000.0
    plan = {"next_ad_at": str(int(t + 240))}
    assert pubs.a_prevenir(plan, t, 300, None) == t + 240
    assert pubs.a_prevenir(plan, t, 300, t + 240) is None        # déjà prévenu pour cette pub
    assert pubs.a_prevenir({"next_ad_at": str(int(t + 900))}, t, 300, None) is None   # trop tôt
    assert pubs.a_prevenir({"next_ad_at": ""}, t, 300, None) is None                 # rien de prévu
    assert pubs.a_prevenir({"next_ad_at": str(int(t - 10))}, t, 300, None) is None   # déjà passée


def test_scopes_dans_le_lien():
    lien = ban_partage.lien_autorisation()
    assert "channel:edit:commercial" in lien and "channel:read:ads" in lien and "channel:manage:redemptions" in lien


class FauxPubs(pubs.Pubs):
    def __init__(self, live=True, ok=True):
        bot = SimpleNamespace(live=SimpleNamespace(started_at=object() if live else None))
        super().__init__(bot)
        self.ok = ok
        self.lancees: list[int] = []
        self.messages: list[str] = []
        self.plan = {"duration": 90, "next_ad_at": ""}

    async def planning(self):
        return self.plan

    async def lancer(self, duree):
        self.lancees.append(duree)
        return (True, pubs.texte_duree(duree)) if self.ok else (False, "refus")

    async def _chat(self, texte):
        self.messages.append(texte)


def test_scene_pause_lance_une_fois(monkeypatch):
    monkeypatch.delenv("PUB_SCENE", raising=False)
    monkeypatch.delenv("PUB_DUREE", raising=False)
    p = FauxPubs()
    assert asyncio.run(p.traiter_scene("GAMEPLAY")) == "ignore"
    assert asyncio.run(p.traiter_scene("Pause")) == "lancee"
    assert p.lancees == [90] and "1 min 30" in p.messages[0]
    assert asyncio.run(p.traiter_scene("PAUSE")) == "deja"   # deuxième signal du même passage
    assert p.lancees == [90]


def test_scene_hors_live_et_echec():
    assert asyncio.run(FauxPubs(live=False).traiter_scene("PAUSE")) == "hors_live"
    p = FauxPubs(ok=False)
    assert asyncio.run(p.traiter_scene("PAUSE")) == "echec"
    assert p.derniere == 0.0 and not p.messages   # on pourra réessayer


def test_verifier_previent():
    p = FauxPubs()
    p.plan = {"next_ad_at": str(int(time.time() + 270))}
    assert asyncio.run(p.verifier()) == "prevenu"
    assert "dans 4 min" in p.messages[0] or "dans 5 min" in p.messages[0]
    assert asyncio.run(p.verifier()) is None
    assert len(p.messages) == 1


def test_route_scene_reservee(monkeypatch):
    monkeypatch.setenv("ADMIN_IPS", "192.168.1.20")
    assert ip_autorisee("192.168.1.20") and not ip_autorisee("192.168.1.99")


@pytest.mark.asyncio
async def test_route_scene(monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer

    from dantek_bot_twitch.overlay.serveur import Overlay

    monkeypatch.setenv("ADMIN_IPS", "127.0.0.1,::1")
    recu = []
    bot = SimpleNamespace(pubs=SimpleNamespace(scene=recu.append))
    client = TestClient(TestServer(Overlay(bot).app()))
    await client.start_server()
    try:
        r = await client.post("/overlay/scene", json={"nom": "PAUSE"})
        assert r.status == 200 and recu == ["PAUSE"]
        r = await client.post("/overlay/scene", data="pas du json")
        assert r.status == 400
    finally:
        await client.close()
