"""Fumée au-dessus de la tête : signal de l'overlay, essai, récompense de points (seul déclencheur)."""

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
    r.validation = 0   # 18/12 : validé après FUMEE_VALIDATION secondes (600 en vrai)
    assert r.recevoir(Echange("autre")) is False
    # aucune source FUMEE (OBS fermé, ou seulement l'overlay principal) : remboursé
    ov._abonnes.add(asyncio.Queue())
    e = Echange("abc")
    await r.traiter(e)
    assert e.rembourse and not e.fait
    # page ouverte : fumée envoyée, échange validé
    q = asyncio.Queue()
    ov._abonnes.add(q)
    ov._pages_fumee.add(q)
    e = Echange("abc")
    await r.traiter(e)
    assert e.fait and not e.rembourse
    assert json.loads(q.get_nowait())["type"] == "fumee"


@pytest.mark.asyncio
async def test_rembourse_la_derniere_fumee_en_attente():
    """18/12 : !rembourse rend les points de la dernière fumée tant qu'elle n'est pas validée (17/12 : file vide)."""
    ov = overlay()
    q = asyncio.Queue()
    ov._abonnes.add(q)
    ov._pages_fumee.add(q)
    bot = SimpleNamespace(config=SimpleNamespace(owner_id="1"), overlay=ov)
    r = fumee.RecompenseFumee(bot)
    r.reward_id, r.validation = "abc", 0.2
    assert "Aucune fumée" in await r.rembourser_derniere()
    e1, e2 = Echange("abc"), Echange("abc")
    e2.user = SimpleNamespace(display_name="Kiwi", name="kiwi")
    t1, t2 = asyncio.create_task(r.traiter(e1)), asyncio.create_task(r.traiter(e2))
    await asyncio.sleep(0.05)
    assert "Kiwi" in await r.rembourser_derniere()          # la dernière : Kiwi
    await asyncio.gather(t1, t2)
    assert e2.rembourse and not e2.fait                       # remboursée, jamais validée
    assert e1.fait and not e1.rembourse                       # l'autre validée après le délai
    assert "Aucune fumée" in await r.rembourser_derniere()


@pytest.mark.asyncio
async def test_page_et_essai(tmp_path, monkeypatch):
    from aiohttp.test_utils import TestClient, TestServer
    from test_admin import faux_bot

    monkeypatch.setenv("ADMIN_IPS", "127.0.0.1")
    ov = Overlay(faux_bot(tmp_path))
    client = TestClient(TestServer(ov.app()))
    await client.start_server()
    try:
        r = await client.get("/overlay/fumee")
        texte = await r.text()
        assert r.status == 200 and "volutes" in texte and "8791/tete" in texte
        # plus de déclenchement direct (DanTek ne veut pas de raccourci) : seulement l'essai protégé
        assert (await client.post("/overlay/fumee")).status == 405
        q = asyncio.Queue()
        ov._abonnes.add(q)
        r = await client.get("/overlay/test", params={"genre": "fumee"})
        assert r.status == 200
        assert json.loads(q.get_nowait()) == {"type": "fumee", "auteur": "Viewer_Test"}
        monkeypatch.setenv("ADMIN_IPS", "192.168.1.39")
        assert (await client.get("/overlay/test", params={"genre": "fumee"})).status == 403
    finally:
        await client.close()
