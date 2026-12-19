"""Deux touches à l'oral : Alt+B (flux BotMic) = question à l'IA, Alt+C (flux BotCmd) = commande, jamais envoyée à l'IA."""

import asyncio
import time
from types import SimpleNamespace

from dantek_bot_twitch.voix import oral


class Sondages:
    def __init__(self):
        self.vus = []

    async def oral(self, texte, strict=True):
        self.vus.append((texte, strict))
        return "sondage" in texte.lower()


class IA:
    """L'IA : y toucher fait échouer le test."""

    def __getattr__(self, nom):
        raise AssertionError(f"l'IA a été appelée ({nom})")


def bot_factice(sondages):
    return SimpleNamespace(sondages=sondages, repondeur=IA(),
                           config=SimpleNamespace(owner_id=1, ollama_url="http://127.0.0.1:9"),
                           storage=SimpleNamespace(display_name=lambda i: "DanTek"))


def oral_factice(bot, entendu, dits, cfg=None):
    o = oral.Oral(bot, cfg or oral.ConfigVoix())

    async def transcrire(wav, vocabulaire=""):
        return entendu.pop(0), 0.1

    async def parler(texte, affiche=None, **contexte):
        dits.append((texte, contexte))
        return True
    o.stt = SimpleNamespace(transcrire=transcrire, nom="faux")
    o.parler = parler
    return o


def test_touche_des_commandes_jamais_envoyee_a_l_ia():
    s, dits = Sondages(), []
    o = oral_factice(bot_factice(s), ["Sondage : quel boss ? Le dragon ou la forteresse, 3 minutes", "Mets une musique"], dits)

    async def scenario():
        return await o.echange(b"", 2.0, commande=True), await o.echange(b"", 1.0, commande=True)
    a, b = asyncio.run(scenario())
    assert a["commande"] == "sondage" and b["commande"] is None
    assert s.vus == [("Sondage : quel boss ? Le dragon ou la forteresse, 3 minutes", False), ("Mets une musique", False)]
    assert dits == [(oral.PAS_COMPRIS, {"mode": "commande", "auteur": "DanTek", "question": "Mets une musique"})]


def test_touche_des_questions_garde_le_filet_des_sondages():
    s, dits = Sondages(), []
    o = oral_factice(bot_factice(s), ["Dantekos, fin du sondage"], dits)
    m = asyncio.run(o.echange(b"", 1.0))
    assert m["commande"] == "sondage" and s.vus == [("Dantekos, fin du sondage", True)] and dits == []


def test_deux_flux_deux_prises(monkeypatch):
    flux = {}

    async def ecouter(stream, on_audio=None, **k):
        flux.clear()
        flux.update(stream)
        return SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(oral.vban, "ecouter", ecouter)

    async def demarrer(o):
        await o.demarrer()
        o.arreter()
    o = oral.Oral(bot_factice(Sondages()), oral.ConfigVoix())
    asyncio.run(demarrer(o))
    assert sorted(flux) == ["BotCmd", "BotMic"]
    une_seconde = b"\x10\x00" * 16000
    flux["BotCmd"](une_seconde, 16000, 1)
    o._verifier(time.monotonic() + 1)
    pcm, rate, commande = o.file.get_nowait()
    assert commande is True and rate == 16000 and pcm == une_seconde and o.file.empty()
    flux["BotMic"](une_seconde, 16000, 1)
    o._verifier(time.monotonic() + 1)
    assert o.file.get_nowait()[2] is False
    # VOIX_VBAN_COMMANDE vide : pas de touche des commandes, seul le flux des questions est écouté
    monkeypatch.setenv("VOIX_VBAN_COMMANDE", "")
    asyncio.run(demarrer(oral.Oral(bot_factice(Sondages()), oral.ConfigVoix.depuis_env())))
    assert list(flux) == ["BotMic"]
