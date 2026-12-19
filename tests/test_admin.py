"""Interface web de gestion : accès limité au PC de DanTek, état, essais, Dantekos, corrections, journal sans secrets."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from dantek_bot_twitch.admin.api import ip_autorisee, masquer
from dantek_bot_twitch.modules.storage import Database
from dantek_bot_twitch.overlay.serveur import Overlay


def faux_bot(tmp_path, repondeur=None, oral=None):
    db = Database(tmp_path / "bot.db")
    return SimpleNamespace(storage=db, config=SimpleNamespace(owner_id="1", bot_id="9", twitch_client_id="c",
                                                              ia_prompt="v1", ollama_model="dantek-gemma4-v0-q5"),
                           bot_chat_token="x", live=SimpleNamespace(started_at=None, title="", category=None),
                           repondeur=repondeur, oral=oral, recompense=None,
                           token_store=SimpleNamespace(get=lambda r: {}))


async def client_pour(bot):
    ov = Overlay(bot)
    c = TestClient(TestServer(ov.app()))
    await c.start_server()
    return ov, c


async def prochain(flux, n=1):
    """Lit n événements (en sautant les lignes vides et les pings)."""
    out = []
    while len(out) < n:
        ligne = (await asyncio.wait_for(flux.content.readline(), 3)).decode().strip()
        if ligne.startswith("data: "):
            out.append(json.loads(ligne[6:]))
    return out


def test_ip_autorisee(monkeypatch):
    monkeypatch.setenv("ADMIN_IPS", "127.0.0.1,192.168.1.39")
    assert ip_autorisee("192.168.1.39") and ip_autorisee("::ffff:192.168.1.39") and ip_autorisee("127.0.0.1")
    assert not ip_autorisee("192.168.1.50") and not ip_autorisee(None) and not ip_autorisee("n'importe quoi")


@pytest.mark.asyncio
async def test_voix_eteinte_signalee(tmp_path, monkeypatch):
    """Module de voix activé mais serveur TTS éteint : l'état doit le dire (plus de faux « Active »)."""
    from dantek_bot_twitch.admin.api import joignable

    monkeypatch.delenv("ADMIN_IPS", raising=False)
    assert not await joignable("") and not await joignable("http://127.0.0.1:1")
    oral = SimpleNamespace(cfg=SimpleNamespace(tts="http", tts_url="http://127.0.0.1:1", stt="whisper",
                                               whisper_url="http://127.0.0.1:1"),
                           tts=SimpleNamespace(nom="http"), stt=SimpleNamespace(nom="whisper"))
    bot = faux_bot(tmp_path, oral=oral)
    bot.config.ollama_url = "http://127.0.0.1:1"
    _, c = await client_pour(bot)
    try:
        assert await joignable(str(c.make_url("/")))  # un serveur qui tourne est bien vu
        e = await (await c.get("/admin/api/etat")).json()
        assert e["voix"]["actif"] and not e["voix"]["tts_ok"] and not e["voix"]["stt_ok"]
        assert not e["ia"]["joignable"]
    finally:
        await c.close()


def test_journal_utf16_de_powershell(tmp_path):
    from dantek_bot_twitch.admin.api import lire_fin

    p = tmp_path / "bot.log"
    p.write_bytes("﻿[INFO] Overlay prêt\r\n[INFO] Bot: [OK] AutoBot prêt.\r\n".encode("utf-16-le"))
    assert lire_fin(p) == ["[INFO] Overlay prêt", "[INFO] Bot: [OK] AutoBot prêt."]
    fin = lire_fin(p, octets=31)[-1]  # coupe au milieu d'une ligne : le morceau reste lisible
    assert fin.endswith("AutoBot prêt.") and "\x00" not in fin


def test_masquer_les_secrets():
    assert "abc123" not in masquer("refresh ok access_token=abc123 fin")
    assert "zzz" not in masquer("Authorization: Bearer zzz")
    assert masquer("Overlay prêt : http://0.0.0.0:8790/overlay") == "Overlay prêt : http://0.0.0.0:8790/overlay"


@pytest.mark.asyncio
async def test_acces_refuse_hors_du_pc(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_IPS", "192.168.1.39")  # le client de test vient de 127.0.0.1
    _, c = await client_pour(faux_bot(tmp_path))
    try:
        assert (await c.get("/admin")).status == 403
        assert (await c.get("/overlay/test?genre=follow")).status == 403
        assert (await c.get("/overlay")).status == 200  # OBS lit toujours la page
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_page_etat_et_essais(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_IPS", raising=False)
    ov, c = await client_pour(faux_bot(tmp_path))
    try:
        page = await c.get("/admin")
        assert page.status == 200 and "DANTEKOS" in await page.text()
        e = await (await c.get("/admin/api/etat")).json()
        assert e["bot"]["twitch"] and e["ia"]["modele"] == "dantek-gemma4-v0-q5" and not e["live"]["en_live"]
        assert e["overlay"]["pages"] == 0 and e["corrections"] == 0 and "vote" not in e and "classement" not in e

        flux = await c.get("/overlay/evenements")
        assert (await c.post("/admin/api/test", json={"genre": "raid", "nom": "Pixel_Nomade", "nombre": "42", "apercu": True})).status == 200
        assert (await prochain(flux))[0] == {"type": "alerte", "genre": "raid", "nom": "Pixel_Nomade", "nombre": 42, "apercu": True}
        assert (await c.post("/admin/api/test", json={"genre": "parle", "nom": "Moustik"})).status == 200
        m = (await prochain(flux))[0]
        assert m["type"] == "parle" and m["mode"] == "repondre" and m["auteur"] == "Moustik" and "apercu" not in m
        assert (await c.post("/admin/api/test", json={"genre": "pizza"})).status == 400
        flux.close()
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_dire_sans_voix_montre_la_fenetre(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_IPS", raising=False)
    _, c = await client_pour(faux_bot(tmp_path))
    try:
        flux = await c.get("/overlay/evenements")
        r = await (await c.post("/admin/api/dire", json={"texte": "Bonsoir le chat"})).json()
        assert r == {"ok": True, "voix": False}
        m = (await prochain(flux))[0]
        assert m["type"] == "parle" and m["texte"] == "Bonsoir le chat" and m["mode"] == "oral"
        assert (await c.post("/admin/api/dire", json={"texte": "  "})).status == 400
        flux.close()
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_dire_avec_voix(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_IPS", raising=False)
    dit = []

    async def parler(t, **k):
        dit.append((t, k))
        return True
    _, c = await client_pour(faux_bot(tmp_path, oral=SimpleNamespace(parler=parler)))
    try:
        r = await (await c.post("/admin/api/dire", json={"texte": "Salut"})).json()
        assert r == {"ok": True, "voix": True}
        await asyncio.sleep(0.05)
        assert dit == [("Salut", {"mode": "oral", "auteur": "DanTek"})]
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_demander(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_IPS", raising=False)
    journal = []

    async def build_inputs(*a):
        return "inputs"

    async def ask(msgs, priorite=2):
        return "Ce soir c'est un live dev."
    rep = SimpleNamespace(chaine=SimpleNamespace(bot_name="Dantekos_Bot"), build_inputs=build_inputs,
                          messages=lambda i: [{"role": "user", "content": "q"}], ask=ask,
                          journaliser=lambda *a, **k: journal.append(a))
    _, c = await client_pour(faux_bot(tmp_path, repondeur=rep))
    try:
        r = await (await c.post("/admin/api/demander", json={"question": "c'est quoi le live ?"})).json()
        assert r["reponse"] == "Ce soir c'est un live dev." and journal and journal[0][3] == "admin"
        assert (await c.post("/admin/api/demander", json={"question": ""})).status == 400
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_corrections_echanges_reglages_journal(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_IPS", raising=False)
    log = tmp_path / "bot.log"
    log.write_text("ligne normale\nrefresh access_token=abc123secret\nOverlay prêt\n", encoding="utf-8")
    monkeypatch.setenv("BOT_LOG", str(log))
    monkeypatch.setenv("TWITCH_CLIENT_SECRET", "ne-doit-pas-sortir")
    bot = faux_bot(tmp_path)
    n = bot.storage.log_ia_echange("1", "10", "Moustik", "chat", "m", [], "faux")
    bot.storage.corriger_ia_echange(n, "la bonne", "Moustik", "10")
    _, c = await client_pour(bot)
    try:
        cl = await (await c.get("/admin/api/corrections")).json()
        assert cl["corrections"][0]["correction"] == "la bonne" and "votes" not in cl["corrections"][0]
        assert (await c.get("/admin/api/classement")).status == 404
        ech = await (await c.get("/admin/api/echanges")).json()
        assert ech["echanges"][0]["correction"] == "la bonne" and "messages" not in ech["echanges"][0]
        reg = await (await c.get("/admin/api/reglages")).text()
        assert "ne-doit-pas-sortir" not in reg and "OVERLAY_ALERTES" in reg
        j = await (await c.get("/admin/api/journal")).json()
        assert len(j["lignes"]) == 3 and "abc123secret" not in json.dumps(j)
        assert (await c.get("/admin/api/recompenses")).status == 409  # pas de token streamer dans le faux bot
        bot.storage.creer_commande("capitaine", "Mon capitaine", "Capitaine_Pixel", "42", 86400)
        cmds = await (await c.get("/admin/api/commandes")).json()
        assert cmds["commandes"][0]["nom"] == "capitaine"
        assert (await c.post("/admin/api/commandes/capitaine", json={"action": "supprimer"})).status == 200
        assert bot.storage.commande_active("capitaine") is None
        assert (await c.post("/admin/api/commandes/capitaine", json={"action": "prolonger", "jours": 7})).status == 200
        assert bot.storage.commande_active("capitaine") is not None
        assert (await c.post("/admin/api/commandes/inconnue", json={"action": "supprimer"})).status == 404
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_websocket_meme_flux_que_le_sse(tmp_path, monkeypatch):
    """15/12/2026 : les pages passent par /overlay/ws (une connexion qui ne compte pas dans la limite de 6 d'OBS)."""
    monkeypatch.delenv("ADMIN_IPS", raising=False)
    ov, c = await client_pour(faux_bot(tmp_path))
    try:
        js = await c.get("/overlay/liaison.js")
        assert js.status == 200 and "window.Liaison" in await js.text()
        ws = await c.ws_connect("/overlay/ws?page=fumee")
        for _ in range(50):  # le serveur enregistre la page juste après la poignée de main
            if ov.pages_ouvertes == 1:
                break
            await asyncio.sleep(0.01)
        assert ov.pages_ouvertes == 1 and ov.pages_fumee == 1 and ov.pages_ws == 1
        assert (await c.post("/admin/api/test", json={"genre": "raid", "nom": "Pixel_Nomade", "nombre": "42"})).status == 200
        m = json.loads((await ws.receive(timeout=2)).data)
        assert m["type"] == "alerte" and m["genre"] == "raid" and m["nom"] == "Pixel_Nomade"
        await ws.close()
        for _ in range(50):  # page fermée : sa place est libérée
            if ov.pages_ouvertes == 0:
                break
            await asyncio.sleep(0.01)
        assert ov.pages_ouvertes == 0 and ov.pages_fumee == 0 and ov.pages_ws == 0
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_chat_groupe_et_ordre_garde(tmp_path, monkeypatch):
    """15/12/2026 : messages du chat groupés ; un autre événement fait partir le lot avant lui."""
    monkeypatch.delenv("ADMIN_IPS", raising=False)
    ov, c = await client_pour(faux_bot(tmp_path))
    try:
        ws = await c.ws_connect("/overlay/ws")
        for _ in range(50):
            if ov.pages_ouvertes == 1:
                break
            await asyncio.sleep(0.01)
        ov.diffuser("chat", id="1", texte="a")
        m = json.loads((await ws.receive(timeout=2)).data)
        assert m["type"] == "chat" and m["id"] == "1"          # seul : envoyé tel quel
        ov.diffuser("chat", id="2", texte="b")
        ov.diffuser("chat", id="3", texte="c")
        ov.diffuser("chat_retire", id="2")
        m = json.loads((await ws.receive(timeout=2)).data)
        assert m["type"] == "lot" and [e["id"] for e in m["evenements"]] == ["2", "3"]
        m = json.loads((await ws.receive(timeout=2)).data)
        assert m == {"type": "chat_retire", "id": "2"}
        page = await c.get("/overlay/tout")
        assert page.status == 200 and "LiaisonCommune_creer" in await page.text()
        assert (await c.get("/overlay/disposition")).status == 200
        await ws.close()
    finally:
        await c.close()


@pytest.mark.asyncio
async def test_disposition_modifiable_dans_le_panneau(tmp_path, monkeypatch):
    """15/12/2026 : onglet Scènes, les positions changées sont gardées dans le dossier de données."""
    monkeypatch.delenv("ADMIN_IPS", raising=False)
    bot = faux_bot(tmp_path)
    bot.config.data_dir = tmp_path
    ov, c = await client_pour(bot)
    try:
        d = await (await c.get("/admin/api/disposition")).json()
        assert d["modifiee"] is False and "CHAT" in d["elements"]
        ws = await c.ws_connect("/overlay/ws")
        for _ in range(50):
            if ov.pages_ouvertes == 1:
                break
            await asyncio.sleep(0.01)
        r = await c.post("/admin/api/disposition", json={"scenes": {"INTERNET": [{"nom": "CHAT", "x": 100, "y": 50, "sx": -1.2, "sy": 1.2}]}})
        assert r.status == 200
        assert json.loads((await ws.receive(timeout=2)).data) == {"type": "disposition"}
        d = await (await c.get("/overlay/disposition")).json()
        assert d["modifiee"] and d["scenes"] == {"INTERNET": [{"nom": "CHAT", "x": 100.0, "y": 50.0, "sx": -1.2, "sy": 1.2}]}
        assert (tmp_path / "disposition_overlay.json").exists()
        mauvais = [{"nom": "PIZZA", "x": 0, "y": 0, "sx": 1, "sy": 1}], [{"nom": "CHAT", "x": 0, "y": 0, "sx": 40, "sy": 1}]
        for m in mauvais:
            assert (await c.post("/admin/api/disposition", json={"scenes": {"X": m}})).status == 400
        r = await (await c.post("/admin/api/disposition", json={"reinitialiser": True})).json()
        assert r["modifiee"] is False and not (tmp_path / "disposition_overlay.json").exists()
        await ws.close()
    finally:
        await c.close()
