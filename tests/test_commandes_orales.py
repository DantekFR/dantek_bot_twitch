"""Touche des commandes (Alt+C) : toutes les commandes du chat à la voix, sans IA (voix/commandes_orales.py)."""

import asyncio
from types import SimpleNamespace

import pytest
from twitchio.ext import commands

from dantek_bot_twitch.modules import raid, sondage
from dantek_bot_twitch.modules.commandes_perso import RESERVEES, CommandesPerso, analyser
from dantek_bot_twitch.modules.commands import CORRECTION_NOTEE, RAID_INDISPONIBLE, TEXTES_FIXES, ChatCommands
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
    ("Est-ce que tu peux mettre le Discord ?", "discord"),
    ("Ben, le Discord", "discord"),
    ("Le lien Discord", "discord"),
    ("Le serveur Discord", "discord"),
    ("Dantekos, euh, envoie le Discord", "discord"),
    ("Le Discord pour les nouveaux", "discord"),        # phrase libre : nom d'une commande du bot
    ("Love", "love"),
    ("Euh, love", "love"),
    ("Fais la commande love", "love"),
    ("Redonne l'argent !", "redonnelargent"),
    ("Rends l'argent", "redonnelargent"),
    ("Redonne-moi l'argent", "redonnelargent"),
    ("Redonne-lui l'argent", "redonnelargent"),
    ("Redonnez-nous l'argent", "redonnelargent"),
    ("Planning", "planning"),
    ("C'est quoi le planning de la semaine ?", "planning"),
    ("Le programme", "planning"),
    ("Plannin", "planning"),                            # faute de transcription
    ("C'est quand le prochain live ?", "planning"),     # phrase libre : forme de plusieurs mots
    ("Les horaires du stream", "planning"),
    ("Les commandes", "commandes"),
    ("Commandes", "commandes"),
    ("Liste des commandes.", "commandes"),
    ("Quelles sont les commandes ?", "commandes"),
    ("Raid", "raid"),
    ("Lance un raid", "raid"),
    ("Raide", "raid"),
    ("Rède", "raid"),
    ("Qui est en live ?", "raid"),
    ("On raid qui ?", "raid"),
])
def test_commandes_du_bot(phrase, commande):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande(commande)


@pytest.mark.parametrize("phrase, nom", [
    ("Capitaine", "capitaine"),
    ("Dantekos, la commande capitaine", "capitaine"),
    ("Commande capitaine", "capitaine"),
    ("Commandes capitaine", "capitaine"),       # « commande » et « commandes » se prononcent pareil
    ("La commande du capitaine", "capitaine"),
    ("Point d'exclamation capitaine", "capitaine"),
    ("GG EZ", "gg_ez"),
    ("G G E Z", "gg_ez"),
    ("G.G. E.Z.", "gg_ez"),
    ("Euh GG EZ", "gg_ez"),
    ("Capitain", "capitaine"),                  # faute de transcription
    ("Pouet pouet", "pouet"),
    ("!pouet", "pouet"),
])
def test_commandes_des_viewers(phrase, nom):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande("perso", nom)


def test_le_nom_d_une_commande_de_viewer_passe_avant_une_forme_parlee():
    assert co.reconnaitre("Disco", ["disco"]) == co.Demande("perso", "disco")
    assert co.reconnaitre("Disco", []) == co.Demande("discord")


def test_une_forme_de_plusieurs_mots_passe_avant_une_commande_de_viewer_qu_elle_contient():
    assert co.reconnaitre("C'est quand le prochain live ?", ["live"]) == co.Demande("planning")
    assert co.reconnaitre("Live", ["live"]) == co.Demande("perso", "live")


@pytest.mark.parametrize("phrase", [
    # négations et contre-ordres
    "Pas le Discord", "N'envoie pas le Discord", "Envoie pas le Discord", "Non, pas le planning", "Annule le raid",
    "Arrête le raid", "Stop, pas le raid", "Laisse tomber le Discord", "Oublie le planning", "Ne mets pas les commandes",
    "Pas besoin du planning", "Pas le Discord, le planning", "Discord, euh non, planning", "Tout sauf le Discord",
    "Nan, le Discord",
    # actions que la voix ne fait pas sur une commande de viewer
    "Supprime la commande capitaine", "Désactive capitaine", "Prolonge la commande capitaine",
    "Retire la commande capitaine", "Annule la commande capitaine", "Efface pouet", "Pouet, accepte",
    "C'est qui qui a créé capitaine ?", "Combien de fois capitaine a servi ?",
    # deux commandes
    "Discord et planning", "Discord ou planning", "Envoie gg ez et le Discord", "Lov et Discord", "Red et planning",
    "Discord, les commandes", "Les commandes, discord", "Commandes Discord",
    "Envoie le Discord, merci, accepte capitaine",
    # « rembourser » : refuser une commande rembourse les points, ce n'est pas !redonnelargent
    "Rembourse la commande de Pseudo_Test", "Rembourse Pseudo_Test", "Rembourse-le",
    # trop loin d'une commande
    "Recommande", "Décommande", "Le discours", "Qui est en vie ?", "Je suis raide", "Red Dead", "Disque d'or", "Laugh",
    # pas des commandes
    "Mets une musique", "Dantekos", "Envoie le lien", "Bonjour à tous", "Lance une pub de 30 secondes", "", "...",
    "Commande", "La commande", "Le", "Bonne réponse Pseudo_Test !", "C'est la bonne réponse",
    "Non c'est pas la bonne réponse", "Mets la bonne réponse dans le chat", "Combien de corrections ?",
])
def test_rien_de_reconnu(phrase):
    assert co.reconnaitre(phrase, ACTIVES) is None


@pytest.mark.parametrize("active, phrase", [
    ("merci", "Ok merci"), ("merci", "Merci."), ("merci", "Merci Dantekos"), ("dantekos", "Dantekos ?"),
    ("go", "Allez go"), ("lien", "Envoie le lien"), ("chat", "Dans le chat"), ("la", "La commande"),
    ("la", "Envoie la"),
])
def test_commande_de_viewer_au_nom_de_mot_d_appel_jamais_a_la_voix(active, phrase):
    assert co.reconnaitre(phrase, [active]) is None


def test_mot_d_appel_qui_est_aussi_une_commande_de_viewer_ne_gene_pas():
    assert co.reconnaitre("Le lien du Discord", ["lien"]) == co.Demande("discord")
    assert co.reconnaitre("Envoie le Discord dans le chat", ["chat"]) == co.Demande("discord")


@pytest.mark.parametrize("phrase, texte", [
    ("Correction : la capitale de l'Australie, c'est Canberra.", "la capitale de l'Australie, c'est Canberra."),
    ("Dantekos, correction, la bonne réponse c'est 42", "42"),
    ("La bonne réponse c'est Canberra", "Canberra"),
    ("La bonne réponse, c'était Canberra", "Canberra"),
    ("La bonne réponse : Canberra", "Canberra"),
    ("Corrige : c'est Canberra", "Canberra"),
    ("Corrige-toi, c'est Canberra", "Canberra"),
    ("Non, la bonne réponse c'est Canberra", "Canberra"),
    ("Correction, correction : c'est Canberra", "Canberra"),
    ("Correction : pas Sydney, Canberra", "pas Sydney, Canberra"),
    ("Correction : ces Canberra", "Canberra"),                       # « c'est » mal transcrit
    ("La bonne réponse ces Canberra", "Canberra"),
    ("Correction de la réponse de Pseudo_Test : c'est Canberra", "Canberra"),
    ("Correction sur ta réponse : Canberra", "Canberra"),
    # rien qui ressemble à une réponse : rien n'est enregistré, Dantekos la redemande
    ("Correction.", ""), ("Correction acceptée", ""), ("Correction validée", ""),
    ("Envoie la correction dans le chat", ""), ("Corrige ta réponse, c'est faux", ""),
    ("Correction, laisse tomber", ""), ("C'est corrigé", ""),
])
def test_corrections(phrase, texte):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande("correction", texte)


@pytest.mark.parametrize("phrase", ["Corrige la commande capitaine", "Correction : la commande capitaine"])
def test_corriger_une_commande_n_est_pas_une_correction(phrase):
    assert co.reconnaitre(phrase, ACTIVES) is None


@pytest.mark.parametrize("phrase, commande, cible", [
    ("Accepte capitaine", "accepte", "capitaine"),
    ("J'accepte la commande de Capitaine_Pixel.", "accepte", "la commande de Capitaine_Pixel"),
    ("Dantekos, refuse la commande pouet", "refuse", "la commande pouet"),
    ("Valide gg", "accepte", "gg"),
    ("Refuse", "refuse", ""),
    ("Refuse, euh, la commande de Autre_Viewer", "refuse", "euh, la commande de Autre_Viewer"),
])
def test_validations(phrase, commande, cible):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande(commande, cible)


@pytest.mark.parametrize("phrase", [
    "Accepte pas capitaine", "Refuse pas capitaine", "Non, accepte pas capitaine", "N'accepte pas capitaine",
    "Accepte, euh non, refuse capitaine", "Refuse, non attends, accepte capitaine",
    "Valide pas la commande de Pseudo_Test", "Je refuse pas la commande de Pseudo_Test",
    "Accepte capitaine, non pas capitaine", "Accepte capitaine ou pas ?", "Nan, refuse capitaine",
    "Accepte la correction de Pseudo_Test", "Refuse la correction de Pseudo_Test",
    "Accepte capitaine et refuse gg", "Accepte capitaine, refuse le reste",
])
def test_validation_niee_ou_contredite_rien_n_est_fait(phrase):
    assert co.reconnaitre(phrase, ACTIVES) is None


@pytest.mark.parametrize("phrase", ["Quelles commandes sont en attente ?", "Commandes en attente",
                                    "Il y a des commandes en attente ?", "Montre-moi les commandes en attente",
                                    "Accepte celle en attente"])
def test_commandes_en_attente(phrase):
    assert co.reconnaitre(phrase, ACTIVES) == co.Demande("attente")


ATTENTE = [{"nom": "capitaine", "createur": "Capitaine_Pixel", "statut": "attente"},
           {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"},
           {"nom": "pouet", "createur": "Autre_Viewer", "statut": "attente"}]


@pytest.mark.parametrize("cible, nom", [
    ("capitaine", "capitaine"), ("la commande de capitaine pixel", "capitaine"), ("Pseudo Test", "gg"),
    ("la commande gg", "gg"), ("gg de Pseudo Test", "gg"), ("celle de Pseudo Test", "gg"),
    ("euh, la commande de Autre_Viewer", "pouet"),
    ("", None), ("la commande", None), ("truc", None),
    ("poulet", None), ("capitain", None),                       # pas de tolérance aux fautes : irréversible
    ("capitaine ou gg", None), ("capitaine de Pseudo Test", None), ("la première", None), ("gg merde", None),
])
def test_viser_une_commande_en_attente(cible, nom):
    assert co.viser(cible, ATTENTE) == nom


def test_viser_un_createur_de_deux_commandes_est_un_doute():
    attente = ATTENTE + [{"nom": "ez", "createur": "Pseudo_Test", "statut": "attente"}]
    assert co.viser("la commande de Pseudo_Test", attente) is None
    assert co.viser("ez", attente) == "ez"


# --- exécution, avec un faux bot (rien ne part sur Twitch) ---

class Chat:
    """Le composant des commandes du chat (modules/commands.py), sans réseau."""

    def __init__(self, envoi_ok=True, dernier=None, raid="En live : Machin"):
        self.envoyes, self.corrections = [], []
        self.envoi_ok, self.dernier, self.raid = envoi_ok, dernier, raid

    async def _send_bot_message(self, texte, broadcaster_id):
        self.envoyes.append((texte, broadcaster_id))
        return "id-1" if self.envoi_ok else False

    def _storage_call(self, nom, defaut, *args):
        assert (nom, args) == ("dernier_ia_echange", ("42",))
        return self.dernier

    def _corriger(self, echange, chatter, roles, display, texte, message_id="", channel_id=""):
        self.corrections.append((echange["id"], chatter.id, roles, display, texte))
        return CORRECTION_NOTEE

    def texte_planning(self):
        return "Planning des lives : lundi 10 h"

    def texte_commandes(self):
        return "Commandes des viewers : !capitaine"

    async def texte_raid(self):
        return self.raid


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


@pytest.mark.parametrize("erreur", [raid.ERREUR_LECTURE, RAID_INDISPONIBLE])
def test_erreur_de_raid_dite_a_dantek_pas_ecrite_dans_le_chat(erreur):
    bot = bot_factice(Chat(raid=erreur))
    assert traiter(bot, "Raid") == co.Effet("!raid", erreur) and bot.commandes.envoyes == []


def test_aucune_chaine_en_live_reste_une_reponse_du_chat():
    bot = bot_factice(Chat(raid="Aucune chaîne suivie n'est en live en ce moment."))
    assert traiter(bot, "Raid").voix is None and len(bot.commandes.envoyes) == 1


def test_commande_de_viewer_par_le_streamer():
    bot = bot_factice()
    effet = traiter(bot, "Capitaine")
    assert effet == co.Effet("!capitaine")
    assert bot.commandes_perso.faits == [("reponse", "!capitaine", "42", "DanTekFR", {"broadcaster"})]
    assert bot.commandes.envoyes == [("Mon capitaine est le meilleur", "42")]


def test_chat_injoignable_dantekos_le_dit():
    bot = bot_factice(Chat(envoi_ok=False))
    assert traiter(bot, "Discord").voix == "Je n'arrive pas à écrire dans le chat."


@pytest.mark.parametrize("phrase", ["Pas le Discord", "Supprime la commande capitaine", "Accepte pas capitaine",
                                    "Rembourse la commande de Pseudo_Test", "Accepte capitaine et refuse gg"])
def test_negation_ou_doute_rien_n_est_fait(phrase):
    attente = {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"}
    bot = bot_factice(commandes=(ACTIVE, attente, dict(ACTIVE, statut="attente")))
    assert traiter(bot, phrase) is None
    assert bot.commandes.envoyes == [] and bot.commandes_perso.faits == []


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
    inconnue = "Je ne sais pas de quelle commande tu parles. Commandes en attente : gg et pouet."
    assert traiter(bot, "Refuse truc").voix == inconnue
    assert traiter(bot, "Refuse poulet").voix == inconnue
    assert bot.commandes_perso.faits == []
    assert traiter(bot_factice(), "Accepte gg").voix == "Aucune commande en attente."


def test_commandes_en_attente_dites_par_dantekos():
    attente = {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"}
    bot = bot_factice(commandes=(ACTIVE, attente))
    assert traiter(bot, "Quelles commandes sont en attente ?") == co.Effet("attente", "Une commande en attente : gg.")
    assert traiter(bot_factice(), "Commandes en attente").voix == "Aucune commande en attente."
    assert bot.commandes.envoyes == [] and bot.commandes_perso.faits == []


def test_erreur_de_validation_dite_sans_point_d_exclamation():
    bot = bot_factice(perso=Perso(erreur="pas de commande !gg en attente"),
                      commandes=(ACTIVE, {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"}))
    assert traiter(bot, "Accepte gg").voix == "Pas de commande gg en attente."


def test_correction():
    chat = Chat(dernier={"id": 7, "viewer_id": "99"})
    effet = traiter(bot_factice(chat), "Correction : c'est Canberra.")
    assert effet == co.Effet("correction", "Noté : Canberra.")
    assert chat.corrections == [(7, "42", {"broadcaster"}, "DanTekFR", "Canberra.")] and chat.envoyes == []


def test_correction_longue_accuse_court():
    chat = Chat(dernier={"id": 7, "viewer_id": "99"})
    assert traiter(bot_factice(chat), "Correction : " + "très " * 30 + "long").voix == "Noté, merci !"


def test_correction_sans_reponse_recente_ou_sans_texte():
    assert traiter(bot_factice(), "Correction : Canberra").voix == "Je ne retrouve pas de réponse récente à corriger."
    chat = Chat(dernier={"id": 7, "viewer_id": "99"})
    for phrase in ("Correction", "Correction acceptée", "Bonne réponse : c'est faux"):
        assert traiter(bot_factice(chat), phrase).voix == "Dis la bonne réponse juste après « correction »."
    assert chat.corrections == []


def test_rien_de_reconnu_rien_n_est_fait():
    bot = bot_factice()
    assert traiter(bot, "Mets une musique") is None and bot.commandes.envoyes == []


# --- textes et noms partagés avec les commandes du chat ---

def _commandes_du_chat():
    return [v for v in vars(ChatCommands).values() if isinstance(v, commands.Command)]


def test_toutes_les_commandes_du_chat_sont_reservees_et_les_formes_parlees_sont_des_commandes_du_chat():
    noms = {n for c in _commandes_du_chat() for n in [c.name, *c.aliases]}
    assert noms <= RESERVEES
    assert set(co.FORMES) <= noms
    for nom in ("planning", "raid", "redonnelargent"):
        assert isinstance(analyser(f"!{nom} mon texte"), str)  # refusé : réservé au bot


def test_liste_des_commandes_coupee_sur_un_nom_entier():
    noms = [f"commande_numero_{i:02d}" for i in range(30)]
    faux = SimpleNamespace(bot=SimpleNamespace(storage=SimpleNamespace(
        liste_commandes=lambda: [{"nom": n} for n in noms])))
    texte = ChatCommands.texte_commandes(faux)
    assert len(texte) <= 450 and texte.endswith(" …")
    cites = texte.removeprefix("Commandes des viewers : ").removesuffix(" …").split()
    assert cites == [f"!{n}" for n in noms[:len(cites)]] and len(cites) >= 20
    court = SimpleNamespace(bot=SimpleNamespace(storage=SimpleNamespace(liste_commandes=lambda: [{"nom": "capitaine"}])))
    assert ChatCommands.texte_commandes(court) == "Commandes des viewers : !capitaine"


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

    async def transcrire(wav, vocabulaire=""):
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


class Sondages:
    """Faux sondages : note les phrases reçues ; « sondage » dans la phrase = sondage fait."""

    def __init__(self):
        self.vus = []

    async def oral(self, texte, strict=True):
        self.vus.append(texte)
        return "sondage" in texte.lower()


@pytest.mark.parametrize("entendu", ["Annule pas le sondage", "Non, arrête pas le sondage",
                                     "Ne lance pas de sondage sur le boss"])
def test_oral_negation_avant_le_sondage_rien_n_est_fait(entendu):
    bot = bot_factice()
    bot.sondages, bot.repondeur = Sondages(), IA()
    mesures, dits = echange_commande(bot, entendu)
    assert bot.sondages.vus == [] and mesures["commande"] is None and bot.commandes.envoyes == []
    assert dits == [(oral.PAS_COMPRIS, {"mode": "commande", "auteur": "DanTekFR", "question": entendu})]


@pytest.mark.parametrize("entendu", ["Annule le sondage", "Fin du sondage", "Sondage : on fait pas le boss ? Oui ou non"])
def test_oral_sondage_toujours_possible(entendu):
    bot = bot_factice()
    bot.sondages, bot.repondeur = Sondages(), IA()
    mesures, _ = echange_commande(bot, entendu)
    assert mesures["commande"] == "sondage" and bot.sondages.vus == [entendu]


def test_oral_correction_qui_parle_du_sondage_reste_une_correction():
    chat = Chat(dernier={"id": 7, "viewer_id": "99"})
    bot = bot_factice(chat)
    bot.sondages, bot.repondeur = Sondages(), IA()
    mesures, _ = echange_commande(bot, "Correction : la fin du sondage était à 20 h")
    assert bot.sondages.vus == [] and mesures["commande"] == "correction"
    assert chat.corrections == [(7, "42", {"broadcaster"}, "DanTekFR", "la fin du sondage était à 20 h")]


@pytest.mark.parametrize("entendu", [
    "Envoie le Discord, et lance un sondage : quel boss ? Le dragon ou la forteresse",
    "Mets le Discord dans le chat pendant le sondage", "Le sondage finit quand ?", "Ne termine pas le sondage"])
def test_oral_vrais_sondages_dans_le_doute_rien_n_est_fait(entendu):
    """Avec le vrai modules/sondage.py : rien sur Twitch, rien dans le chat, Dantekos dit qu'il n'a pas compris."""
    bot = bot_factice(commandes=(ACTIVE, dict(ACTIVE, statut="attente")))
    bot.sondages, bot.repondeur = sondage.Sondages(bot), IA()

    async def requete(*a, **k):
        raise AssertionError("requête envoyée à Twitch")
    bot.sondages._requete = requete
    mesures, dits = echange_commande(bot, entendu)
    assert mesures["commande"] is None and bot.commandes.envoyes == [] and bot.commandes_perso.faits == []
    assert dits == [(oral.PAS_COMPRIS, {"mode": "commande", "auteur": "DanTekFR", "question": entendu})]


def test_oral_accepte_et_ferme_le_sondage_rien_n_est_fait():
    bot = bot_factice(commandes=(ACTIVE, dict(ACTIVE, statut="attente")))
    bot.sondages, bot.repondeur = sondage.Sondages(bot), IA()

    async def requete(*a, **k):
        raise AssertionError("requête envoyée à Twitch")
    bot.sondages._requete = requete
    _, dits = echange_commande(bot, "Accepte capitaine et ferme le sondage")
    assert bot.commandes.envoyes == [] and bot.commandes_perso.faits == []
    assert dits[0][0].startswith("Je ne sais pas de quelle commande tu parles.")


def test_accepte_fait_mais_viewer_pas_prevenu_dantekos_le_dit():
    perso = Perso()
    perso.dernier_probleme = "je n'ai pas pu prévenir Pseudo_Test dans le chat"
    bot = bot_factice(perso=perso, commandes=(ACTIVE, {"nom": "gg", "createur": "Pseudo_Test", "statut": "attente"}))
    assert traiter(bot, "Accepte gg") == co.Effet(
        "accepte gg", "C'est fait, mais je n'ai pas pu prévenir Pseudo_Test dans le chat.")


def test_vraies_commandes_perso_notent_le_probleme():
    """modules/commandes_perso.py : chat injoignable, échange de points pas annulé -> dernier_probleme."""
    c = {"nom": "gg", "createur": "Pseudo_Test", "reward_id": "r", "redemption_id": "x"}
    chat = Chat(envoi_ok=False)
    bot = SimpleNamespace(commandes=chat, config=SimpleNamespace(owner_id=42),
                          storage=SimpleNamespace(accepter_commande=lambda nom, duree: dict(c),
                                                  refuser_commande=lambda nom: dict(c)))
    perso = CommandesPerso(bot)

    async def statut(*a):
        return False
    perso._statut_twitch = statut
    asyncio.run(perso.accepter("gg"))
    assert perso.dernier_probleme == "je n'ai pas pu prévenir Pseudo_Test dans le chat"
    asyncio.run(perso.refuser("gg"))
    assert perso.dernier_probleme.startswith("les points de Pseudo_Test n'ont pas été rendus")
    chat.envoi_ok = True
    asyncio.run(perso.accepter("gg"))
    assert perso.dernier_probleme == ""


def test_noms_avec_sondage_reserves():
    for nom in ("sondages", "sondage_du_jour"):
        assert isinstance(analyser(f"!{nom} mon texte"), str)


@pytest.mark.parametrize("entendu", ["Mets une musique", "Pas le Discord"])
def test_oral_pas_compris(entendu):
    bot = bot_factice()
    bot.sondages, bot.repondeur = PasDeSondage(), IA()
    mesures, dits = echange_commande(bot, entendu)
    assert mesures["commande"] is None and bot.commandes.envoyes == []
    assert dits == [(oral.PAS_COMPRIS, {"mode": "commande", "auteur": "DanTekFR", "question": entendu})]
