"""Récompense de points vocale : tri des échanges, refus remboursé, réponse dite puis validée."""

import asyncio
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.voix.recompense import RecompenseVoix


class FauxPaiement:
    def __init__(self, texte, reward_id="R1"):
        self.user_input = texte
        self.reward = SimpleNamespace(id=reward_id)
        self.user = SimpleNamespace(id="42", name="moustik", display_name="Moustik")
        self.etat = None

    async def refund(self, token_for):
        self.etat = "rembourse"

    async def fulfill(self, token_for):
        self.etat = "valide"


def faux_bot(reponse="Salut Moustik !"):
    envoyes, journal = [], []

    async def envoyer(t, ch):
        envoyes.append(t)
        return True

    async def ask(msgs, priorite=2):
        return reponse

    async def build_inputs(*a):
        return "inputs"

    rep = SimpleNamespace(chaine=SimpleNamespace(bot_name="Dantekos_Bot"), url="http://x", model="m", ask=ask,
                          build_inputs=build_inputs, messages=lambda i: [{"role": "user", "content": "q"}],
                          journaliser=lambda *a, **k: journal.append(a))
    bot = SimpleNamespace(config=SimpleNamespace(owner_id="1", bot_id="9", twitch_client_id="c"),
                          commandes=SimpleNamespace(_send_bot_message=envoyer), repondeur=rep,
                          storage=SimpleNamespace(last_roles=lambda v: (set(), 0), log_chat_message_v1=lambda *a: None),
                          token_store=SimpleNamespace(get=lambda r: {}))
    return bot, envoyes, journal


async def traiter_un(rec, paiement):
    rec.file.put_nowait(paiement)
    t = asyncio.create_task(rec._traiter())
    for _ in range(50):
        await asyncio.sleep(0.01)
        if paiement.etat:
            break
    t.cancel()


def test_ignore_les_autres_recompenses():
    bot, _, _ = faux_bot()
    rec = RecompenseVoix(bot, SimpleNamespace())
    rec.reward_id = "R1"
    rec.recevoir(FauxPaiement("x", reward_id="AUTRE"))
    assert rec.file.empty()
    rec.recevoir(FauxPaiement("x"))
    assert rec.file.qsize() == 1


@pytest.mark.asyncio
async def test_refus_rembourse(monkeypatch):
    bot, envoyes, _ = faux_bot()
    rec = RecompenseVoix(bot, SimpleNamespace())
    rec.filtre = True

    async def non(texte):
        return False
    monkeypatch.setattr(rec, "_acceptable", non)
    p = FauxPaiement("un truc pas lisible")
    await traiter_un(rec, p)
    assert p.etat == "rembourse" and "remboursés" in envoyes[0]


@pytest.mark.asyncio
async def test_reponse_dite_puis_validee(monkeypatch):
    bot, envoyes, journal = faux_bot()
    dit = []

    async def parler(t, **k):
        dit.append(t)
        return True
    rec = RecompenseVoix(bot, SimpleNamespace(parler=parler))

    async def oui(texte):
        return True
    monkeypatch.setattr(rec, "_acceptable", oui)
    p = FauxPaiement("c'est quoi le prochain jeu ?")
    await traiter_un(rec, p)
    assert p.etat == "valide" and dit == ["Salut Moustik !"] and envoyes == ["@Moustik Salut Moustik !"]
    assert journal and journal[0][3] == "points"


@pytest.mark.asyncio
async def test_lecture_du_message(monkeypatch):
    bot, envoyes, _ = faux_bot()
    dit = []

    async def parler(t, **k):
        dit.append(t)
        return True
    rec = RecompenseVoix(bot, SimpleNamespace(parler=parler))
    rec.modes = {"L1": "lire"}

    async def oui(texte):
        return True
    monkeypatch.setattr(rec, "_acceptable", oui)
    p = FauxPaiement("coucou le stream !", reward_id="L1")
    rec.recevoir(p)
    t = asyncio.create_task(rec._traiter())
    for _ in range(50):
        await asyncio.sleep(0.01)
        if p.etat:
            break
    t.cancel()
    assert p.etat == "valide" and dit == ["Moustik dit : coucou le stream !"]
    assert envoyes == []  # la lecture ne poste rien dans le chat


def test_corriger_droits_et_cible():
    from dantek_bot_twitch.modules.commands import ChatCommands
    corrections = []
    bot = SimpleNamespace(storage=SimpleNamespace(corriger_ia_echange=lambda *a: corrections.append(a)))
    c = ChatCommands(bot)
    echange = {"id": 7, "viewer_id": "42"}
    viewer = SimpleNamespace(id="42")
    autre = SimpleNamespace(id="99")
    assert c._corriger(echange, autre, set(), "Autre", "bonne réponse") is None          # pas le droit
    assert c._corriger(echange, viewer, set(), "Moustik", "") .startswith("écris")      # destinataire, texte vide
    assert c._corriger(echange, autre, {"vip"}, "Vip", "la bonne", message_id="m-1").startswith("noté")   # VIP
    assert corrections == [(7, "la bonne", "Vip", "99", "m-1")]  # m-1 : le message !corrige (suivi de la modération)
    assert "retrouve" in c._corriger(None, autre, {"moderator"}, "Modo", "x")


@pytest.mark.asyncio
async def test_voix_absente_rembourse(monkeypatch):
    bot, _, _ = faux_bot()

    async def muet(t):
        return False
    rec = RecompenseVoix(bot, SimpleNamespace(parler=muet))

    async def oui(texte):
        return True
    monkeypatch.setattr(rec, "_acceptable", oui)
    p = FauxPaiement("salut")
    await traiter_un(rec, p)
    assert p.etat == "rembourse"


@pytest.mark.asyncio
async def test_sans_filtre_par_defaut(monkeypatch):
    bot, _, _ = faux_bot()
    dit = []

    async def parler(t, **k):
        dit.append(t)
        return True
    rec = RecompenseVoix(bot, SimpleNamespace(parler=parler))
    rec.modes = {"L1": "lire"}

    async def interdit(texte):
        raise AssertionError("pas de filtre attendu")
    monkeypatch.setattr(rec, "_acceptable", interdit)
    p = FauxPaiement("n'importe quoi", reward_id="L1")
    rec.recevoir(p)
    t = asyncio.create_task(rec._traiter())
    for _ in range(50):
        await asyncio.sleep(0.01)
        if p.etat:
            break
    t.cancel()
    assert p.etat == "valide" and dit == ["Moustik dit : n'importe quoi"]


@pytest.mark.asyncio
async def test_avec_overlay_la_reponse_va_dans_la_fenetre(monkeypatch):
    bot, envoyes, journal = faux_bot()
    bot.overlay = object()  # overlay actif : fenêtre à l'écran au lieu du chat
    vu = []

    async def parler(t, **k):
        vu.append((t, k))
        return True
    rec = RecompenseVoix(bot, SimpleNamespace(parler=parler))
    p = FauxPaiement("c'est quoi le prochain jeu ?")
    await traiter_un(rec, p)
    assert p.etat == "valide" and envoyes == []
    assert vu == [("Salut Moustik !", {"mode": "repondre", "auteur": "Moustik", "question": "c'est quoi le prochain jeu ?"})]
    assert journal  # l'échange reste gardé pour l'apprentissage (et !corrige sans « Répondre »)
    rec.chat_force = True  # RECOMPENSE_CHAT=1 : aussi dans le chat
    assert rec.dans_le_chat