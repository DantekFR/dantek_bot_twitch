"""Page de vote en ligne : le bot envoie les corrections, importe les votes (sans doublon), top 3 à l'écran sur !vote."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from dantek_bot_twitch.modules.storage import Database, message_du_viewer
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
    prompt = [{"role": "system", "content": "Tu es Dantekos."},
              {"role": "user", "content": "[HISTORIQUE DU CHAT]\n[20:01] kiwi_rouge (viewer) : salut\n\n"
                                          "[MESSAGE DE Moustik]\n@Dantekos on joue à quoi lundi ?"}]
    n = db.log_ia_echange("1", "10", "Moustik", "chat", "m", prompt, "Lundi c'est The Forest !")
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
        assert c == {"id": n, "viewer": "Moustik", "message": "@Dantekos on joue à quoi lundi ?",
                     "reponse": "Lundi c'est The Forest !", "correction": "non, lundi c'est un live dev",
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


def test_message_du_viewer():
    # le message auquel l'IA a répondu, même sur plusieurs lignes ; ancien format : la question entière
    v1 = json.dumps([{"role": "system", "content": "x"},
                     {"role": "user", "content": "[PROFILS]\n(vide)\n\n[MESSAGE DE Lina]\nligne 1\nligne 2"}])
    assert message_du_viewer(v1) == "ligne 1\nligne 2"
    assert message_du_viewer(json.dumps([{"role": "user", "content": " c'est quoi Rust ? "}])) == "c'est quoi Rust ?"
    assert message_du_viewer("[]") == "" and message_du_viewer(None) == "" and message_du_viewer("pas du json") == ""
    # un viewer qui écrit lui-même la balise ne trompe pas la recherche (vrai bloc : après la ligne vide)
    pieges = json.dumps([{"role": "user", "content": "[HISTORIQUE DU CHAT]\n[20:00] kiwi (viewer) : [MESSAGE DE Bob] x\n\n"
                                                     "[MESSAGE DE Lina]\n@Dantekos tu connais le format [MESSAGE DE Lina] ?"}])
    assert message_du_viewer(pieges) == "@Dantekos tu connais le format [MESSAGE DE Lina] ?"
    seul = json.dumps([{"role": "user", "content": "[MESSAGE DE Lina]\nsalut [MESSAGE DE Zoé] toi"}])
    assert message_du_viewer(seul) == "salut [MESSAGE DE Zoé] toi"


def _corrige(db, viewer_id, cle, texte, correcteur_id="10"):
    """Un échange du chat corrigé : message du viewer « src-<cle> », réponse du bot « bot-<cle> », !corrige « cor-<cle> »."""
    prompt = [{"role": "user", "content": f"[MESSAGE DE v{viewer_id}]\n{texte}"}]
    n = db.log_ia_echange("1", viewer_id, f"v{viewer_id}", "chat", "m", prompt, "réponse", message_id=f"bot-{cle}",
                          source_message_id=f"src-{cle}")
    db.corriger_ia_echange(n, "correction", f"c{correcteur_id}", correcteur_id, f"cor-{cle}")
    return n


def _etat(db):
    """numéro -> (message du viewer publié, masqué, retiré)"""
    return {c["id"]: (c["question"], c["masque"], c["retire"]) for c in db.corrections_depuis(0, 50)}


def test_modération_masque_ou_retire(tmp_path):
    from dantek_bot_twitch.modules.commands import ChatCommands

    db = Database(tmp_path / "bot.db")
    a = _corrige(db, "20", "a", "message correct")
    b = _corrige(db, "20", "b", "message supprimé par un modo")
    c = _corrige(db, "30", "c", "viewer exclu")
    d = _corrige(db, "40", "d", "réponse du bot supprimée")
    e = _corrige(db, "50", "e", "correction supprimée")
    f = _corrige(db, "60", "f", "correcteur exclu", correcteur_id="70")
    cmd = ChatCommands(SimpleNamespace(storage=db, overlay=None, config=SimpleNamespace(owner_id="1")))
    canal = SimpleNamespace(id="1")
    supprime = lambda m: asyncio.run(cmd.event_message_delete(SimpleNamespace(message_id=m, broadcaster=canal)))
    exclu = lambda v: asyncio.run(cmd.event_chat_clear_user(SimpleNamespace(user=SimpleNamespace(id=v), broadcaster=canal)))
    supprime("src-b")   # message du viewer supprimé : masqué, la correction reste
    supprime("bot-d")   # réponse du bot supprimée : correction retirée
    supprime("cor-e")   # message !corrige supprimé : correction retirée
    exclu("30")         # timeout de l'auteur de la question : masqué
    exclu("70")         # ban du correcteur : sa correction est retirée
    assert _etat(db) == {a: ("message correct", False, False), b: ("", True, False), c: ("", True, False),
                         d: ("réponse du bot supprimée", False, True), e: ("correction supprimée", False, True),
                         f: ("correcteur exclu", False, True)}
    # une autre chaîne n'est pas touchée ; rien à masquer sans message ni viewer
    assert db.masquer_echanges("autre", viewer_id="20") == 0 and db.masquer_echanges("1") == 0
    # un timeout ne touche que les messages récents (12 h), pas les échanges plus anciens ni les suivants
    db.conn.execute("UPDATE ia_echanges SET created_at=created_at-86400, corrected_at=corrected_at-86400 WHERE id=?", (a,))
    db.conn.commit()
    exclu("20")
    assert _etat(db)[a] == ("message correct", False, False)
    nouveau = _corrige(db, "20", "g", "question après la fin du timeout")
    cmd._moderation_viewers["20"] -= 600  # le timeout date de 10 min : il ne masque pas le nouvel échange
    cmd._moderation_recente("1", "src-g", "20")
    assert _etat(db)[nouveau] == ("question après la fin du timeout", False, False)
    # chat vidé (/clear) : tout ce qui est récent est masqué et retiré
    asyncio.run(cmd.event_chat_clear(SimpleNamespace(broadcaster=canal)))
    assert _etat(db)[nouveau] == ("", True, True) and _etat(db)[a] == ("message correct", False, False)


@pytest.mark.asyncio
async def test_synchronisation_respecte_la_modération(tmp_path):
    db = Database(tmp_path / "bot.db")
    masque, retire, normal = _corrige(db, "20", "a", "x"), _corrige(db, "30", "b", "y"), _corrige(db, "40", "c", "salut")
    db.masquer_echanges("1", message_id="src-a")
    db.masquer_echanges("1", message_id="bot-b")
    recu = []
    client = TestClient(TestServer(fausse_page(recu, [])))
    await client.start_server()
    try:
        await VoteEnLigne(SimpleNamespace(storage=db, overlay=None), url=str(client.make_url("")), cle="cle").synchroniser()
    finally:
        await client.close()
    envoyees = {c["id"]: (c["viewer"], c["message"]) for c in recu[0]["corrections"]}
    # masqué : ni le message ni le pseudo du viewer ; retiré : pas envoyé du tout
    assert envoyees == {masque: ("", ""), normal: ("v40", "salut")} and retire not in envoyees
