"""Réponse identique à une réponse déjà donnée : repérée, puis régénérée une fois (« encore un stp », 04/12)."""

import asyncio
from types import SimpleNamespace

from dantek_bot_twitch.ia.chaine import ConfigChaine
from dantek_bot_twitch.ia.repondeur import RepondeurV1, deja_repondu

HISTO = ("[HISTORIQUE DU CHAT]\n[14:15] DanTekFR (streamer) : @dantekos_bot un message d'amour\n"
         "[14:16] Dantekos_Bot (bot) : @DanTekFR Salut DanTek, je te renvoie tout mon amour dantekfLove\n\n"
         "[MESSAGE DE DanTekFR]\n@dantekos_bot encore un stp")
MSGS = [{"role": "system", "content": "x"}, {"role": "user", "content": HISTO}]


def test_repetition_reperee():
    assert deja_repondu("Salut DanTek, je te renvoie tout mon amour dantekfLove", MSGS)
    assert deja_repondu("salut dantek je te renvoie tout mon amour dantekfLove !", MSGS)
    assert not deja_repondu("Je t'aime plus que le Rust dantekfLove", MSGS)
    assert not deja_repondu("Salut", [{"role": "user", "content": "[MESSAGE DE X]\nsalut"}])


def test_nouvelle_tentative_une_seule_fois():
    rep = RepondeurV1(SimpleNamespace(), ConfigChaine(), len, url="http://x", model="m")
    appels = []

    async def faux(messages, temperature):
        appels.append(temperature)
        return "Salut DanTek, je te renvoie tout mon amour dantekfLove" if len(appels) == 1 else "Un autre mot doux dantekfLove"

    rep._ask = faux
    assert asyncio.run(rep.ask(MSGS)) == "Un autre mot doux dantekfLove"
    assert appels == [0.0, 0.8]
