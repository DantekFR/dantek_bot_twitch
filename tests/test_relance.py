"""Relance du chat muet en live gaming."""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.modules import relance

T0 = datetime(2026, 12, 6, 20, tzinfo=timezone.utc).timestamp()


def test_doit_relancer():
    s = 1200
    assert not relance.doit_relancer(T0 + 600, T0, 0, 0, s)          # live trop récent
    assert relance.doit_relancer(T0 + 1200, T0, 0, 0, s)             # 20 min sans rien
    assert not relance.doit_relancer(T0 + 1500, T0, T0 + 600, 0, s)  # message il y a 15 min
    assert not relance.doit_relancer(T0 + 2000, T0, 0, T0 + 1200, s) # relance il y a 13 min
    assert relance.doit_relancer(T0 + 2400, T0, 0, T0 + 1200, s)


def test_question_avec_ou_sans_jeu():
    assert "Sons of the Forest" in relance.question(1, "Sons of the Forest")
    assert "{jeu}" not in relance.question(1, "")
    assert len({relance.question(i, "X") for i in range(len(relance.QUESTIONS))}) == len(relance.QUESTIONS)


class Faux:
    def __init__(self, univers="gaming", scene="GAMEPLAY SOTF", voix=True):
        self.envois, self.dits = [], []
        commandes = SimpleNamespace(_send_bot_message=self._envoi)
        oral = SimpleNamespace(parler=self._parler) if voix else None
        self.bot = SimpleNamespace(
            live=SimpleNamespace(started_at=datetime.fromtimestamp(T0, timezone.utc), category="Sons of the Forest"),
            categorie_chaine="Sons of the Forest", overlay=SimpleNamespace(univers=lambda: univers),
            scene_obs=scene, dernier_chat=0.0, commandes=commandes, oral=oral, config=SimpleNamespace(owner_id="1"))

    async def _envoi(self, texte, cible):
        self.envois.append(texte)
        return True

    async def _parler(self, texte):
        self.dits.append(texte)
        return True


def test_relance_chat_et_voix(monkeypatch):
    monkeypatch.delenv("RELANCE_MINUTES", raising=False)
    f = Faux()
    r = relance.Relance(f.bot)
    assert asyncio.run(r.verifier(T0 + 600)) is None
    texte = asyncio.run(r.verifier(T0 + 1210))
    assert texte and f.envois == [texte] and f.dits == [texte]
    assert asyncio.run(r.verifier(T0 + 1300)) is None   # pas deux relances de suite


def test_pas_en_dev_ni_en_pause_ni_hors_live():
    for f in (Faux(univers="dev"), Faux(scene="Pause"), Faux(scene="FIN STREAM")):
        assert asyncio.run(relance.Relance(f.bot).verifier(T0 + 5000)) is None
    f = Faux()
    f.bot.live.started_at = None
    assert asyncio.run(relance.Relance(f.bot).verifier(T0 + 5000)) is None


def test_chat_seul(monkeypatch):
    monkeypatch.setenv("RELANCE_VOIX", "0")
    f = Faux()
    assert asyncio.run(relance.Relance(f.bot).verifier(T0 + 1300))
    assert f.envois and not f.dits


def test_moment_selon_l_heure():
    # 10/12 : « il joue comment DanTek ce soir ? » à 11 h ; les lives du matin vont de 10 h à 14 h 30
    i = next(k for k, q in enumerate(relance.QUESTIONS) if "{moment}" in q)
    assert relance.question(i, "X", heure=11).endswith("aujourd'hui ?")
    assert relance.question(i, "X", heure=14).endswith("aujourd'hui ?")
    assert relance.question(i, "X", heure=21).endswith("ce soir ?")
    assert relance.question(i, "X", heure=1).endswith("ce soir ?")


@pytest.mark.asyncio
async def test_sub_resub_raid_comptent_comme_activite():
    # 10/12 : resub d un viewer avec un message, puis « le chat est bien calme… » 78 s après
    from dantek_bot_twitch.modules.commands import ChatCommands
    bot = SimpleNamespace(dernier_chat=0.0, series=None, overlay=None)
    c = ChatCommands(bot)
    await c.event_chat_notification(SimpleNamespace())
    assert bot.dernier_chat > 0


def test_sans_remise_et_jamais_deux_fois_de_suite():
    deja2 = []
    tirees = []
    for _ in range(len(relance.QUESTIONS)):
        i = relance.choisir(deja2, "X")
        deja2.append(i)
        tirees.append(i)
    assert sorted(tirees) == list(range(len(relance.QUESTIONS)))   # toutes, une seule fois
    suivante = relance.choisir(deja2, "X")
    assert suivante != tirees[-1] and deja2 == []                    # on repart, sans redire la dernière


def test_sans_jeu_les_questions_du_jeu_sont_sautees():
    deja = []
    for _ in range(30):
        i = relance.choisir(deja, "")
        assert "{jeu}" not in relance.QUESTIONS[i]
        deja.append(i)


def test_attente_qui_s_allonge_puis_s_arrete(monkeypatch):
    monkeypatch.delenv("RELANCE_MINUTES", raising=False)
    f = Faux()
    r = relance.Relance(f.bot)
    t = T0
    instants = []
    for _ in range(400):           # 200 min de chat muet, un tour toutes les 30 s
        t += 30
        if asyncio.run(r.verifier(t)):
            instants.append(round((t - T0) / 60))
    assert instants == [20, 60, 120, 180]   # 20, +40, +60, +60, puis plus rien (4 sans réponse)
    assert len(set(f.envois)) == 4
    f.bot.dernier_chat = t                  # le chat répond : on revient à 20 min
    assert asyncio.run(r.verifier(t + 19 * 60)) is None
    assert asyncio.run(r.verifier(t + 20 * 60 + 30))


def test_etat_garde_apres_redemarrage(tmp_path, monkeypatch):
    monkeypatch.delenv("RELANCE_MINUTES", raising=False)
    f = Faux()
    f.bot.config.data_dir = tmp_path
    r = relance.Relance(f.bot)
    premiere = asyncio.run(r.verifier(T0 + 1210))
    r2 = relance.Relance(f.bot)                     # le bot redémarre pendant le live
    assert asyncio.run(r2.verifier(T0 + 1300)) is None and r2.sans_reponse == 1
    f.bot.dernier_chat = T0 + 1400
    seconde = asyncio.run(r2.verifier(T0 + 1400 + 1210))
    assert seconde and seconde != premiere
    f.bot.live.started_at = datetime.fromtimestamp(T0 + 86400, timezone.utc)   # live suivant : tout repart
    r3 = relance.Relance(f.bot)
    r3._suivre_live(T0 + 86400)
    assert r3.deja == [] and r3.sans_reponse == 0
