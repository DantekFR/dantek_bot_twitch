"""Panneau privé de DanTek (/overlay/tekia, 13/12/2026) : chaque étape d'une question à la voix."""
import json
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from dantek_bot_twitch.modules.storage import Database
from dantek_bot_twitch.overlay.serveur import Overlay


@pytest.mark.asyncio
async def test_page_du_panneau(tmp_path):
    ov = Overlay(SimpleNamespace(storage=Database(tmp_path / "bot.db")))
    client = TestClient(TestServer(ov.app()))
    await client.start_server()
    try:
        page = await client.get("/overlay/tekia")
        assert page.status == 200 and "Elle réfléchit" in await page.text()
    finally:
        await client.close()


def test_etape_diffusee(tmp_path):
    ov = Overlay(SimpleNamespace(storage=Database(tmp_path / "bot.db")))
    envois = []
    ov.diffuser = lambda type_, **d: envois.append(json.loads(json.dumps({"type": type_, **d})))
    ov.tekia("reflechit", "c'est quoi le jeu ?", stt_s=1.2)
    assert envois == [{"type": "tekia", "etape": "reflechit", "texte": "c'est quoi le jeu ?", "stt_s": 1.2}]
