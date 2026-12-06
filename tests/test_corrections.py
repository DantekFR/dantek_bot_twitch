"""Corrections (!corrige) relues par DanTek pour le dataset : délais anti-spam, semaine, overlay."""

import asyncio
import json
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.modules.commands import ChatCommands
from dantek_bot_twitch.modules.storage import Database
from dantek_bot_twitch.overlay.serveur import PARIS, Overlay, debut_semaine
from dantek_bot_twitch.utils.ratelimit import Delai, en_clair


class Horloge:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_delai_modos_compris_streamer_exempte():
    h = Horloge()
    d = Delai(300, horloge=h)
    assert d.essayer("1", {"moderator"}) == (True, False)
    assert d.essayer("1", {"moderator"}) == (False, True)   # premier refus : on prévient
    assert d.essayer("1", {"moderator"}) == (False, False)  # ensuite : silence (pas de spam du bot)
    h.t += 301
    assert d.essayer("1", {"moderator"}) == (True, False)
    for _ in range(3):
        assert d.essayer("2", {"broadcaster"}) == (True, False)
    assert en_clair(65) == "1 min 05 s" and en_clair(4.2) == "5 s"


def test_debut_semaine_lundi_minuit_paris():
    jeudi = datetime(2026, 12, 3, 15, 30, tzinfo=PARIS)
    assert datetime.fromtimestamp(debut_semaine(jeudi), PARIS) == datetime(2026, 11, 30, 0, 0, tzinfo=PARIS)


def chat(tmp_path):
    db = Database(tmp_path / "bot.db")
    evenements = []
    bot = SimpleNamespace(storage=db, overlay=SimpleNamespace(diffuser=lambda t, **e: evenements.append((t, e))))
    return ChatCommands(bot), db, evenements


def viewer(vid, nom):
    return SimpleNamespace(id=vid, name=nom.lower(), display_name=nom)


def echange(db, viewer_id="10"):
    return db.log_ia_echange("c", viewer_id, "Moustik", "chat", "m", [{"role": "user", "content": "q"}], "faux")


def test_correction_enregistree_sans_vote(tmp_path):
    cmd, db, evts = chat(tmp_path)
    n1, n2 = echange(db), echange(db)
    rep = cmd._corriger({"id": n1, "viewer_id": "10"}, viewer("10", "Moustik"), set(), "Moustik", "la bonne réponse")
    assert rep == "noté, merci ! Je m'en servirai pour m'entraîner." and "vote" not in rep
    assert evts[-1] == ("correction", {"numero": n1, "nom": "Moustik"})
    # deuxième correction tout de suite : refusée une fois avec message, puis en silence
    e2 = {"id": n2, "viewer_id": "10"}
    assert "réessaie" in cmd._corriger(e2, viewer("10", "Moustik"), set(), "Moustik", "autre")
    assert cmd._corriger(e2, viewer("10", "Moustik"), set(), "Moustik", "autre") is None
    assert db.nombre_corrections(debut_semaine()) == 1
    assert db.corrections_depuis(debut_semaine())[0]["correction"] == "la bonne réponse"
    # plus de commandes de vote ni de classement
    assert not hasattr(cmd, "_voter") and not hasattr(cmd, "cmd_vote") and not hasattr(cmd, "cmd_classement")


def test_nombre_corrections_par_semaine(tmp_path):
    db = Database(tmp_path / "bot.db")
    ids = [echange(db) for _ in range(3)]
    db.corriger_ia_echange(ids[0], "a", "Alice", "A")
    db.corriger_ia_echange(ids[2], "c", "Bob", "B")
    assert db.nombre_corrections(0) == 2
    assert db.nombre_corrections(int(time.time()) + 10) == 0   # semaine suivante : repart à zéro


def test_alertes_depuis_notification():
    from dantek_bot_twitch.overlay.alertes import depuis_notification

    u = SimpleNamespace(display_name="Moustik", name="moustik")
    base = dict(chatter=u, anonymous=False, sub=None, resub=None, community_sub_gift=None, sub_gift=None, raid=None)
    n = lambda **k: SimpleNamespace(**{**base, **k})
    assert depuis_notification(n(notice_type="sub", sub=SimpleNamespace(months=1))) == ("sub", "Moustik", {"mois": 1})
    assert depuis_notification(n(notice_type="resub", resub=SimpleNamespace(cumulative_months=14, months=1))) == \
        ("resub", "Moustik", {"mois": 14})
    assert depuis_notification(n(notice_type="community_sub_gift", anonymous=True,
                                 community_sub_gift=SimpleNamespace(total=5))) == ("cadeau", "Anonyme", {"nombre": 5})
    # cadeau individuel d'un lot : pas d'alerte en double
    assert depuis_notification(n(notice_type="sub_gift", sub_gift=SimpleNamespace(community_gift_id="7"))) is None
    raid = SimpleNamespace(user=SimpleNamespace(display_name="Kiwi_Rouge"), viewer_count=42)
    assert depuis_notification(n(notice_type="raid", raid=raid)) == ("raid", "Kiwi_Rouge", {"nombre": 42})
    assert depuis_notification(n(notice_type="announcement")) is None


@pytest.mark.asyncio
async def test_overlay_pousse_les_evenements(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer

    db = Database(tmp_path / "bot.db")
    ov = Overlay(SimpleNamespace(storage=db))
    client = TestClient(TestServer(ov.app()))
    await client.start_server()
    try:
        page = await client.get("/overlay")
        assert "DANTEKOS" in await page.text()
        flux = await client.get("/overlay/evenements")
        ov.parle("Salut le chat", 1.5)
        ligne = await asyncio.wait_for(flux.content.readline(), 3)
        assert json.loads(ligne.decode()[6:]) == {"type": "parle", "texte": "Salut le chat", "duree": 1.5}
        await flux.content.readline()
        essai = await client.get("/overlay/test?genre=raid&nom=Moustik&nombre=42")
        assert essai.status == 200
        ligne = await asyncio.wait_for(flux.content.readline(), 3)
        assert json.loads(ligne.decode()[6:]) == {"type": "alerte", "genre": "raid", "nom": "Moustik", "nombre": 42}
        assert (await client.get("/overlay/test?genre=pizza")).status == 400
        flux.close()
        for media in ("gsap.min.js", "pop.ogg", "whoosh.ogg", "succes.ogg", "impact.ogg", "tambours.ogg", "boom.ogg", "montee.ogg", "coin.ogg", "ding.ogg",
                      "vie.ogg", "levelup.ogg", "suspense.ogg", "exploit.ogg", "invasion.ogg", "coup.ogg",
                      "coup_final.ogg", "clavier1.ogg", "clavier2.ogg", "clavier3.ogg", "clavier4.ogg", "clavier5.ogg", "clavier6.ogg", "clavier7.ogg", "transfert.ogg", "modem.ogg", "conteneur.ogg", "deploy.ogg"):
            assert (await client.get(f"/overlay/media/{media}")).status == 200, media
    finally:
        await client.close()


def test_overlay_univers_auto(tmp_path):
    from types import SimpleNamespace
    from dantek_bot_twitch.overlay.serveur import Overlay
    ov = Overlay(SimpleNamespace(categorie_chaine="Software and Game Development"))
    assert ov.univers() == "dev"
    ov.bot.categorie_chaine = "The Forest"
    assert ov.univers() == "gaming"
    ov = Overlay(SimpleNamespace(live=SimpleNamespace(category="Science & Technology")))
    assert ov.univers() == "dev"
    assert Overlay(SimpleNamespace()).univers() == "gaming"


def test_overlay_derniers_et_chat(tmp_path):
    from types import SimpleNamespace
    from dantek_bot_twitch.overlay.serveur import Overlay
    ov = Overlay(SimpleNamespace(config=SimpleNamespace(data_dir=tmp_path)))
    ov.alerte("follow", "Kiwi_Rouge")
    ov.alerte("resub", "Moustik", mois=14)
    ov.alerte("cadeau", "LaCanardeuse", nombre=5)
    ov.alerte("raid", "Pixel_Nomade", nombre=42)            # pas un « dernier »
    ov.alerte("follow", "Viewer_Test", essai=True)     # alerte d'essai : ignorée
    attendu = {"follow": {"nom": "Kiwi_Rouge"}, "sub": {"nom": "Moustik", "mois": 14},
               "cadeau": {"nom": "LaCanardeuse", "nombre": 5}}
    assert ov.derniers == attendu
    # relu après un redémarrage du bot
    assert Overlay(SimpleNamespace(config=SimpleNamespace(data_dir=tmp_path))).derniers == attendu
    ov.chat("m1", "u1", "Moustik", "#FF4500", [{"t": "salut"}])
    ov.chat("m2", "u2", "Kiwi", "", [{"t": "yo "}, {"e": "25", "t": "Kappa"}])
    ov.chat("m3", "u1", "Moustik", "#FF4500", [{"t": "spam"}])
    ov.chat_retire(auteur_id="u1")
    assert [m["id"] for m in ov._chat] == ["m2"]
    ov.chat_retire(tout=True)
    assert not ov._chat


def test_morceaux_emotes():
    from types import SimpleNamespace as N
    from dantek_bot_twitch.overlay.alertes import morceaux
    p = N(text="yo Kappa", fragments=[N(type="text", text="yo ", emote=None),
                                      N(type="emote", text="Kappa", emote=N(id="25"))])
    assert morceaux(p) == [{"t": "yo "}, {"e": "25", "t": "Kappa"}]
    assert morceaux(N(text="brut", fragments=[])) == [{"t": "brut"}]


def test_dernier_follow_twitch(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from dantek_bot_twitch.overlay import serveur

    class Rep:
        status = 200
        async def json(self):
            return {"data": [{"user_name": "Zephyr_Gamer", "user_login": "zephyr_gamer"}]}
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False

    class Session:
        def get(self, url, **kw):
            assert kw["params"]["first"] == 100   # une page : rattrapage anti-refollow
            return Rep()
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(serveur.aiohttp, "ClientSession", Session)
    bot = SimpleNamespace(config=SimpleNamespace(data_dir=tmp_path, owner_id="1", twitch_client_id="c"),
                          token_store=SimpleNamespace(get=lambda r: {"access_token": "x"}))
    ov = serveur.Overlay(bot)
    ov.derniers = {"sub": {"nom": "Lulu_Live"}}
    asyncio.run(ov.dernier_follow_twitch())
    assert ov.derniers == {"sub": {"nom": "Lulu_Live"}, "follow": {"nom": "Zephyr_Gamer"}}


def test_nom_de_la_commande():
    """!correction (06/12) ; !corrige reste accepté."""
    from dantek_bot_twitch.modules import commandes_perso
    from dantek_bot_twitch.modules.commands import PREFIXES_CORRECTION, ChatCommands

    cmd = ChatCommands.__dict__["cmd_correction"]
    assert cmd.name == "correction" and cmd.aliases == ["corrige"]
    assert PREFIXES_CORRECTION[0] == "!correction" and "!corrige" in PREFIXES_CORRECTION
    assert {"correction", "corrige"} <= commandes_perso.RESERVEES
