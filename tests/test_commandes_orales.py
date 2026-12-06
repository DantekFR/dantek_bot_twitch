"""Touche des commandes (Alt+C) : toutes les commandes du chat à la voix, sans IA (voix/commandes_orales.py)."""

import asyncio
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.modules.commands import TEXTES_FIXES
from dantek_bot_twitch.voix import commandes_orales as co
from dantek_bot_twitch.voix import oral

ACTIVES = ["capitaine", "gg_ez", "pouet"]


@pytest.mark.parametrize("phrase, commande", [
    ("Discord", "discord"),
    ("Dantekos, envoie le lien du Discord dans le chat s'il te plaît.", "discord"),
    ("Point d'exclamation discord", "discord"),
    ("Discorde.", "discord"),
    ("Le disco", "discord"),
    ("La commande Discord", "discord"),
    ("Commandes Discord", "discord"),
    ("Est-ce que tu peux mettre le Discord ?", "discord"),
    ("Love", "love"),
    ("Redonne l'argent !", "redonnelargent"),
    ("Rends l'argent", "redonnelargent"),
    ("Redonne-moi l'argent", "redonnelargent"),
    ("Planning", "planning"),
    ("C'est quoi le planning de la semaine ?", "planning"),
    ("Le programme", "planning"),
    ("Plannin", "planning"),
    ("Les commandes", "commandes"),
    ("Liste des commandes.", "commandes"),
    ("Commande", "commandes"),
    ("Quelles sont les commandes ?", "commandes"),
    ("Raid", "raid"),
    ("Lance un raid", "raid"),
    ("Raide", "raid"),
    ("Qui est en live ?", "raid"),
])
def test_commandes_du_bot(phrase, commande):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande(commande)


@pytest.mark.parametrize("phrase, nom", [
    ("Capitaine", "capitaine"),
    ("Dantekos, la commande capitaine", "capitaine"),
    ("Point d'exclamation capitaine", "capitaine"),
    ("GG EZ", "gg_ez"),
    ("G G E Z", "gg_ez"),
    ("Capitain", "capitaine"),     # faute de transcription
    ("Pouet pouet", "pouet"),
])
def test_commandes_des_viewers(phrase, nom):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande("perso", nom)


def test_le_nom_d_une_commande_de_viewer_passe_avant_une_forme_parlee():
    assert co.reconnaitre("Disco", ["disco"]) == co.Demande("perso", "disco")
    assert co.reconnaitre("Disco", []) == co.Demande("discord")


@pytest.mark.parametrize("phrase", ["Mets une pub", "Dantekos", "Envoie le lien", "Discord et planning",
                                    "Bonjour à tous", "Lance une pub de 30 secondes", "Red Dead", "", "..."])
def test_rien_de_reconnu(phrase):
    assert co.reconnaitre(phrase, ACTIVES) is None


@pytest.mark.parametrize("phrase, texte", [
    ("Correction : la capitale de l'Australie, c'est Canberra.", "la capitale de l'Australie, c'est Canberra."),
    ("Dantekos, correction, la bonne réponse c'est 42", "42"),
    ("La bonne réponse c'est Canberra", "Canberra"),
    ("Corrige : c'est Canberra", "Canberra"),
    ("Corrige-toi, c'est Canberra", "Canberra"),
    ("Non, la bonne réponse c'est Canberra", "Canberra"),
    ("Correction.", ""),
])
def test_corrections(phrase, texte):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande("correction", texte)


@pytest.mark.parametrize("phrase, commande, cible", [
    ("Accepte capitaine", "accepte", "capitaine"),
    ("J'accepte la commande de Capitaine_Pixel.", "accepte", "la commande de Capitaine_Pixel"),
    ("Dantekos, refuse la commande pouet", "refuse", "la commande pouet"),
    ("Valide gg", "accepte", "gg"),
    ("Refuse", "refuse", ""),
])
def test_validations(phrase, commande, cible):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande(commande, cible)


ATTENTE = [{"nom": "capitaine", "createur": "Capitaine_Pixel", "statut": "attente"},
           {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"}]


@pytest.mark.parametrize("cible, nom", [
    ("capitaine", "capitaine"), ("la commande de capitaine pixel", "capitaine"), ("Pseudo Test", "gg"),
    ("la commande gg", "gg"), ("gg de Pseudo Test", "gg"), ("", None), ("la commande", None), ("truc", None),
])
def test_viser_une_commande_en_attente(cible, nom):
    assert co.viser(cible, ATTENTE) == nom


# --- exécution, avec un faux bot (rien ne part sur Twitch) ---

class Chat:
    """Le composant des commandes du chat (modules/commands.py), sans réseau."""

    def __init__(self, envoi_ok=True, dernier=None):
        self.envoyes, self.corrections = [], []
        self.envoi_ok, self.dernier = envoi_ok, dernier

    async def _send_bot_message(self, texte, broadcaster_id):
        self.envoyes.append((texte, broadcaster_id))
        return "id-1" if self.envoi_ok else False

    def _storage_call(self, nom, defaut, *args):
        assert (nom, args) == ("dernier_ia_echange", ("42",))
        return self.dernier

    def _corriger(self, echange, chatter, roles, display, texte, message_id="", channel_id=""):
        self.corrections.append((echange["id"], chatter.id, roles, display, texte))
        return "noté, merci ! Je m'en servirai pour m'entraîner."

    def texte_planning(self):
        return "Planning des lives : lundi 10 h"

    def texte_commandes(self):
        return "Commandes des viewers : !capitaine"

    async def texte_raid(self):
        return "En live : Machin"


class Perso:
    def __init__(self, erreur=None):
        self.faits, self.erreur = [], erreur

    def reponse(self, message, viewer_id, viewer, roles):
        self.faits.append(("reponse", message, viewer_id, viewer, roles))
        return "Mon capitaine est le meilleur" if message == "!capitaine" else None

    async def accepter(self, nom):
        self.faits.append(("accepter", nom))
        return self.erreur

    async def refuser(self, nom):
        self.faits.append(("refuser", nom))
        return self.erreur


class Storage:
    def __init__(self, commandes):
        self.commandes = commandes

    def display_name(self, viewer_id):
        return "DanTekFR"

    def liste_commandes(self, toutes=False):
        return [c for c in self.commandes if toutes or c["statut"] == "active"]


ACTIVE = {"nom": "capitaine", "createur": "Capitaine_Pixel", "statut": "active"}


def bot_factice(chat=None, perso=None, commandes=(ACTIVE,)):
    return SimpleNamespace(commandes=chat or Chat(), commandes_perso=perso or Perso(),
                           storage=Storage(list(commandes)),
                           config=SimpleNamespace(owner_id=42, ollama_url="http://127.0.0.1:9"))


def traiter(bot, phrase):
    return asyncio.run(co.traiter(bot, phrase))


@pytest.mark.parametrize("phrase, texte", [
    ("Discord", TEXTES_FIXES["discord"]), ("Love", TEXTES_FIXES["love"]),
    ("Redonne l'argent", TEXTES_FIXES["redonnelargent"]), ("Planning", "Planning des lives : lundi 10 h"),
    ("Les commandes", "Commandes des viewers : !capitaine"), ("Raid", "En live : Machin"),
])
def test_les_commandes_du_bot_ecrivent_dans_le_chat_sans_voix(phrase, texte):
    bot = bot_factice()
    effet = traiter(bot, phrase)
    assert effet.voix is None and bot.commandes.envoyes == [(texte, "42")]


def test_commande_de_viewer_par_le_streamer():
    bot = bot_factice()
    effet = traiter(bot, "Capitaine")
    assert effet == co.Effet("!capitaine")
    assert bot.commandes_perso.faits == [("reponse", "!capitaine", "42", "DanTekFR", {"broadcaster"})]
    assert bot.commandes.envoyes == [("Mon capitaine est le meilleur", "42")]


def test_chat_injoignable_dantekos_le_dit():
    bot = bot_factice(Chat(envoi_ok=False))
    assert traiter(bot, "Discord").voix == "Je n'arrive pas à écrire dans le chat."


def test_accepter_et_refuser():
    attente = {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"}
    bot = bot_factice(commandes=(ACTIVE, attente))
    assert traiter(bot, "Accepte la commande de Pseudo_Test") == co.Effet("accepte gg")
    assert traiter(bot, "Refuse gg") == co.Effet("refuse gg")
    assert bot.commandes_perso.faits == [("accepter", "gg"), ("refuser", "gg")]
    assert bot.commandes.envoyes == []  # le viewer est prévenu par commandes_perso (ici factice)


def test_accepter_sans_nom_ou_nom_inconnu():
    attente = [{"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"},
               {"nom": "pouet", "createur": "Autre_Viewer", "statut": "attente"}]
    bot = bot_factice(commandes=[ACTIVE] + attente)
    assert traiter(bot, "Accepte").voix == "Commandes en attente : gg et pouet."
    assert traiter(bot, "Accepte la commande").voix == "Commandes en attente : gg et pouet."
    assert traiter(bot, "Refuse truc").voix == "Je ne trouve pas « truc ». Commandes en attente : gg et pouet."
    assert bot.commandes_perso.faits == []
    assert traiter(bot_factice(), "Accepte gg").voix == "Aucune commande en attente."


def test_erreur_de_validation_dite_sans_point_d_exclamation():
    bot = bot_factice(perso=Perso(erreur="pas de commande !gg en attente"),
                      commandes=(ACTIVE, {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"}))
    assert traiter(bot, "Accepte gg").voix == "Pas de commande gg en attente."


def test_correction():
    chat = Chat(dernier={"id": 7, "viewer_id": "99"})
    effet = traiter(bot_factice(chat), "Correction : c'est Canberra")
    assert effet == co.Effet("correction", "Noté, merci ! Je m'en servirai pour m'entraîner.")
    assert chat.corrections == [(7, "42", {"broadcaster"}, "DanTekFR", "Canberra")] and chat.envoyes == []


def test_correction_sans_reponse_recente_ou_sans_texte():
    assert traiter(bot_factice(), "Correction : Canberra").voix == "Je ne retrouve pas de réponse récente à corriger."
    chat = Chat(dernier={"id": 7, "viewer_id": "99"})
    assert traiter(bot_factice(chat), "Correction").voix == "Dis la bonne réponse juste après « correction »."
    assert chat.corrections == []


def test_rien_de_reconnu_rien_n_est_fait():
    bot = bot_factice()
    assert traiter(bot, "Mets une pub") is None and bot.commandes.envoyes == []


# --- dans voix/oral.py : la touche des commandes ne part jamais à l'IA ---

class IA:
    def __getattr__(self, nom):
        raise AssertionError(f"l'IA a été appelée ({nom})")


class PasDeSondage:
    async def oral(self, texte, strict=True):
        return False


def echange_commande(bot, entendu):
    o = oral.Oral(bot, oral.ConfigVoix())
    dits = []

    async def transcrire(wav):
        return entendu, 0.1

    async def parler(texte, affiche=None, **contexte):
        dits.append((texte, contexte))
        return True
    o.stt = SimpleNamespace(transcrire=transcrire, nom="faux")
    o.parler = parler
    return asyncio.run(o.echange(b"", 1.0, commande=True)), dits


def test_oral_ecrit_dans_le_chat():
    bot = bot_factice()
    bot.sondages, bot.repondeur = PasDeSondage(), IA()
    mesures, dits = echange_commande(bot, "Dantekos, envoie le Discord")
    assert mesures["commande"] == "!discord" and dits == []
    assert bot.commandes.envoyes == [(TEXTES_FIXES["discord"], "42")]


def test_oral_accuse_dit_par_dantekos():
    bot = bot_factice(commandes=(ACTIVE, {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"}))
    bot.sondages, bot.repondeur = PasDeSondage(), IA()
    mesures, dits = echange_commande(bot, "Accepte")
    assert mesures["commande"] == "accepte"
    assert dits == [("Une commande en attente : gg.", {"mode": "commande", "auteur": "DanTekFR", "question": "Accepte"})]


def test_oral_pas_compris():
    bot = bot_factice()
    bot.sondages, bot.repondeur = PasDeSondage(), IA()
    mesures, dits = echange_commande(bot, "Mets une pub")
    assert mesures["commande"] is None and bot.commandes.envoyes == []
    assert dits == [(oral.PAS_COMPRIS, {"mode": "commande", "auteur": "DanTekFR", "question": "Mets une pub"})]
