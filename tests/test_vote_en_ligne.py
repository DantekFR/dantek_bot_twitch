"""Page de vote en ligne : le bot envoie les corrections, importe les votes (sans doublon), top 3 à l'écran sur !vote."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from dantek_bot_twitch.modules.storage import Database
from dantek_bot_twitch.modules.vote_en_ligne import VoteEnLigne
from dantek_bot_twitch.overlay.serveur import Overlay


def fausse_page(recu, votes):
    async def corrections(request):
        if request.headers.get("X-Cle") != "cle":
            return web.json_response({"erreur": "clé"}, status=403)
        recu.append(await request.json())
        return web.json_response({"ok": True})

    async def donner(request):
        depuis = int(request.query.get("depuis", "0"))
        return web.json_response({"votes": [v for v in votes if v["id"] > depuis]})
    app = web.Application()
    app.router.add_post("/api/bot/corrections", corrections)
    app.router.add_get("/api/bot/votes", donner)
    return app


@pytest.mark.asyncio
async def test_synchronisation(tmp_path):
    db = Database(tmp_path / "bot.db")
    n = db.log_ia_echange("1", "10", "Moustik", "chat", "m", [], "Lundi c'est The Forest !")
    db.corriger_ia_echange(n, "non, lundi c'est un live dev", "Moustik", "10")
    db.voter_correction(n, "20", "kiwi_rouge")  # déjà voté dans le chat
    recu, votes = [], [{"id": 1, "correction_id": n, "votant_id": "20", "votant": "kiwi_rouge", "cree_le": 0},
                       {"id": 2, "correction_id": n, "votant_id": "30", "votant": "lulu", "cree_le": 0}]
    serveur = TestServer(fausse_page(recu, votes))
    client = TestClient(serveur)
    await client.start_server()
    try:
        bot = SimpleNamespace(storage=db, overlay=None)
        v = VoteEnLigne(bot, url=str(client.make_url("")), cle="cle")
        assert v.actif
        assert await v.synchroniser() == 1  # le vote de kiwi (déjà fait dans le chat) ne compte pas deux fois
        c = recu[0]["corrections"][0]
        assert c == {"id": n, "reponse": "Lundi c'est The Forest !", "correction": "non, lundi c'est un live dev",
                     "par": "Moustik", "par_id": "10", "corrige_le": c["corrige_le"]}
        assert db.classement_correcteurs(0, 3)["top"][0]["votes"] == 2
        assert await v.synchroniser() == 0 and v.dernier_vote == 2  # rien de nouveau
        mauvais = VoteEnLigne(bot, url=str(client.make_url("")), cle="pas-la-bonne")
        with pytest.raises(RuntimeError):
            await mauvais.synchroniser()
    finally:
        await client.close()
    assert not VoteEnLigne(SimpleNamespace(storage=db), url="", cle="").actif


@pytest.mark.asyncio
async def test_top3_a_l_ecran(tmp_path):
    db = Database(tmp_path / "bot.db")
    ov = Overlay(SimpleNamespace(storage=db))
    client = TestClient(TestServer(ov.app()))
    await client.start_server()
    try:
        flux = await client.get("/overlay/evenements")
        await flux.content.readline()
        await flux.content.readline()
        ov.top3(60)
        ligne = (await asyncio.wait_for(flux.content.readline(), 3)).decode()
        m = json.loads(ligne[6:])
        assert m["type"] == "classement" and m["evenement"] == "top3" and m["duree"] == 60
        flux.close()
    finally:
        await client.close()
