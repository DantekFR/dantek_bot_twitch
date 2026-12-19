"""Salut de Tekia au début du live (19/12) : une seule fois par live, dans les 5 premières minutes."""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from dantek_bot_twitch.modules.salut import SECOURS, Salut, texte_valable


def faux_bot(tmp_path, debut, reponse="Bienvenue à tous dans le chat !", repondeur=True):
    envoyes, histo = [], []

    async def envoyer(t, ch):
        envoyes.append(t)
        return True

    async def ask(msgs, priorite=2):
        return reponse

    async def build_inputs(auteur, message, ch):
        return message

    rep = SimpleNamespace(chaine=SimpleNamespace(bot_name="Tek_IA"), ask=ask, build_inputs=build_inputs,
                          messages=lambda i: [{"role": "user", "content": i}]) if repondeur else None
    bot = SimpleNamespace(config=SimpleNamespace(owner_id="1", bot_id="9", data_dir=str(tmp_path)),
                          live=SimpleNamespace(started_at=debut, title="On démarre", category="Baldur's Gate 3"),
                          categorie_chaine="Baldur's Gate 3", commandes=SimpleNamespace(_send_bot_message=envoyer),
                          repondeur=rep, storage=SimpleNamespace(display_name=lambda v: "DanTek",
                                                                 log_chat_message_v1=lambda *a: histo.append(a)))
    return bot, envoyes, histo


def debut_il_y_a(secondes):
    return datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() - secondes, timezone.utc)


def test_salue_une_seule_fois_et_garde_dans_l_historique(tmp_path):
    bot, envoyes, histo = faux_bot(tmp_path, debut_il_y_a(60))
    s = Salut(bot)
    asyncio.run(s.verifier())
    asyncio.run(s.verifier())
    assert envoyes == ["Bienvenue à tous dans le chat !"]
    assert histo and histo[0][3] == "Bienvenue à tous dans le chat !" and histo[0][6] is True
    # bot redémarré pendant le même live : pas de deuxième salut
    asyncio.run(Salut(bot).verifier())
    assert len(envoyes) == 1


def test_rien_hors_live_ni_si_le_live_a_commence_depuis_longtemps(tmp_path):
    bot, envoyes, _ = faux_bot(tmp_path, None)
    asyncio.run(Salut(bot).verifier())
    bot.live.started_at = debut_il_y_a(20 * 60)   # bot démarré en plein live
    asyncio.run(Salut(bot).verifier())
    assert envoyes == []


def test_nouveau_live_nouveau_salut(tmp_path):
    bot, envoyes, _ = faux_bot(tmp_path, debut_il_y_a(240))
    s = Salut(bot)
    asyncio.run(s.verifier())
    bot.live.started_at = debut_il_y_a(10)        # live suivant (heure de début différente)
    asyncio.run(s.verifier())
    assert len(envoyes) == 2


def test_phrase_toute_faite_si_l_ia_repond_mal(tmp_path):
    bot, envoyes, _ = faux_bot(tmp_path, debut_il_y_a(30), reponse="@DanTek je ne sais pas")
    asyncio.run(Salut(bot).verifier())
    assert envoyes and envoyes[0] in SECOURS
    bot2, envoyes2, _ = faux_bot(tmp_path / "b", debut_il_y_a(30), repondeur=False)
    (tmp_path / "b").mkdir()
    asyncio.run(Salut(bot2).verifier())
    assert envoyes2 and envoyes2[0] in SECOURS


def test_texte_valable():
    assert texte_valable("Bon, on lance Baldur's Gate 3, bienvenue à tous dans le chat dantekfHype")
    assert not texte_valable("") and not texte_valable(None) and not texte_valable("@DanTek salut")
    assert not texte_valable("Je n'ai rien capté, redemande-moi.") and not texte_valable("x" * 300)
