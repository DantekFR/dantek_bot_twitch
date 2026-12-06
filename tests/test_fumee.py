"""Fumée au-dessus de la tête : signal de l'overlay, déclenchement par le PC, récompense de points."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.modules import fumee
from dantek_bot_twitch.overlay.serveur import Overlay


def overlay():
    return Overlay(SimpleNamespace())


def test_definition_sans_texte_et_desactivee(monkeypatch):
    monkeypatch.setenv("FUMEE_COUT", "800")
    monkeypatch.setenv("FUMEE_COOLDOWN", "0")
    d = fumee.definition()
    assert d["is_user_input_required"] is False and d["is_enabled"] is False
    assert d["cost"] == 800 and d["is_global_cooldown_enabled"] is False
    assert d["title"] == "Fais chauffer la tête de DanTek"


def test_signal_diffuse():
    ov = overlay()
    q = asyncio.Queue()
    ov._abonnes.add(q)
    ov.fumee("Moustik")
    assert json.loads(q.get_nowait()) == {"type": "fumee", "auteur": "Moustik"}


class Echange:
    def __init__(self, rid):
        self.reward = SimpleNamespace(id=rid)
        self.user = SimpleNamespace(display_name="Moustik", name="moustik")
        self.fait = self.rembourse = False

    async def fulfill(self, token_for):
        self.fait = True

    async def refund(self, token_for):
        self.rembourse = True


@pytest.mark.asyncio
async def test_recompense_declenche_ou_rembourse():
    ov = overlay()
    bot = SimpleNamespace(config=SimpleNamespace(owner_id="1"), overlay=ov)
    r = fumee.RecompenseFumee(bot)
    r.reward_id = "abc"
    assert r.recevoir(Echange("autre")) is False
    # aucune page ouverte (OBS fermé) : remboursé
    e = Echange("abc")
    await r.traiter(e)
    assert e.rembourse and not e.fait
    # page ouverte : fumée envoyée, échange validé
    q = asyncio.Queue()
    ov._abonnes.add(q)
    e = Echange("abc")
    await r.traiter(e)
    assert e.fait and not e.rembourse
    assert json.loads(q.get_nowait())["type"] == "fumee"


@pytest.mark.asyncio
async def test_routes_page_et_declenchement(tmp_path, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from test_admin import faux_bot

    monkeypatch.setenv("ADMIN_IPS", "127.0.0.1")
    ov = Overlay(faux_bot(tmp_path))
    client = TestClient(TestServer(ov.app()))
    await client.start_server()
    try:
        r = await client.get("/overlay/fumee")
        assert r.status == 200 and "volutes" in await r.text()
        q = asyncio.Queue()
        ov._abonnes.add(q)
        r = await client.post("/overlay/fumee")
        assert r.status == 200
        assert json.loads(q.get_nowait())["type"] == "fumee"
        # une autre machine ne peut pas déclencher
        monkeypatch.setenv("ADMIN_IPS", "192.168.1.39")
        assert (await client.post("/overlay/fumee")).status == 403
    finally:
        await client.close()
