"""Commandes texte créées par les viewers : analyse, création, remboursements, 1 fois par heure par personne, 7 jours."""

import time
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.modules.commandes_perso import CommandesPerso, analyser
from dantek_bot_twitch.modules.storage import Database


def test_analyser():
    assert analyser("!capitaine Mon capitaine est le meilleur") == ("capitaine", "Mon capitaine est le meilleur")
    assert analyser("Capitaine:   Mon   capitaine") == ("capitaine", "Mon capitaine")
    assert analyser("!salut /me fait coucou") == ("salut", "me fait coucou")
    assert "invalide" in analyser("!a texte")
    assert "réservée" in analyser("!vote coucou")
    assert "il manque le texte" in analyser("!capitaine")
    assert "lien" in analyser("!monsite va sur www.monsite.fr")
    assert "écris" in analyser("   ")


def faux_bot(tmp_path):
    envoyes = []

    async def envoyer(t, ch):
        envoyes.append(t)
        return True
    bot = SimpleNamespace(storage=Database(tmp_path / "bot.db"), config=SimpleNamespace(owner_id="1", twitch_client_id="c"),
                          commandes=SimpleNamespace(_send_bot_message=envoyer), token_store=SimpleNamespace(get=lambda r: {}))
    return bot, envoyes


class Paiement:
    def __init__(self, texte, uid="42", nom="Capitaine_Pixel"):
        self.user_input = texte
        self.user = SimpleNamespace(id=uid, name=nom.lower(), display_name=nom)
        self.reward = SimpleNamespace(id="R")
        self.etat = None

    async def refund(self, token_for):
        self.etat = "rembourse"

    async def fulfill(self, token_for):
        self.etat = "valide"


@pytest.mark.asyncio
async def test_creation_doublon_et_invalide(tmp_path):
    bot, envoyes = faux_bot(tmp_path)
    cp = CommandesPerso(bot)
    cp.validation = False  # COMMANDE_PERSO_VALIDATION=0 : active tout de suite
    p = Paiement("!capitaine Mon capitaine est le meilleur")
    await cp.traiter(p)
    assert p.etat == "valide" and "!capitaine est active jusqu'au" in envoyes[-1]
    assert bot.storage.commande_active("capitaine")["texte"] == "Mon capitaine est le meilleur"
    p2 = Paiement("!capitaine autre chose", uid="43", nom="Moustik")
    await cp.traiter(p2)
    assert p2.etat == "rembourse" and "existe déjà" in envoyes[-1]
    p3 = Paiement("!x")
    await cp.traiter(p3)
    assert p3.etat == "rembourse" and "remboursés" in envoyes[-1]


def test_une_fois_par_heure_par_personne(tmp_path):
    bot, _ = faux_bot(tmp_path)
    cp = CommandesPerso(bot)
    h = [1000.0]
    cp.delai._horloge = lambda: h[0]
    bot.storage.creer_commande("capitaine", "Mon capitaine !", "Capitaine_Pixel", "42", 7 * 86400)
    assert cp.reponse("!capitaine", "10", "Moustik", set()) == "Mon capitaine !"
    assert "réutiliser !capitaine dans" in cp.reponse("!Capitaine", "10", "Moustik", {"moderator"})  # modos compris
    assert cp.reponse("!capitaine", "10", "Moustik", set()) is None  # ensuite silence (pas de spam du bot)
    assert cp.reponse("!capitaine", "11", "Kiwi", set()) == "Mon capitaine !"  # une autre personne peut
    for _ in range(3):
        assert cp.reponse("!capitaine", "1", "DanTek", {"broadcaster"}) == "Mon capitaine !"  # le streamer : libre
    h[0] += 3601
    assert cp.reponse("!capitaine", "10", "Moustik", set()) == "Mon capitaine !"
    assert cp.reponse("!inconnue", "10", "Moustik", set()) is None and cp.reponse("salut", "10", "M", set()) is None
    assert bot.storage.commande_active("capitaine")["utilisations"] == 6


def test_expiration_prolongation_suppression(tmp_path):
    db = Database(tmp_path / "bot.db")
    assert db.creer_commande("vieille", "texte", "A", "1", 0)  # déjà au bout de sa durée
    assert db.commande_active("vieille") is None
    assert [c["nom"] for c in db.expirer_commandes()] == ["vieille"] and db.expirer_commandes() == []
    assert db.creer_commande("vieille", "reprise", "B", "2", 100)  # un nom expiré peut être repris
    assert db.prolonger_commande("vieille", 86400)
    assert db.commande_active("vieille")["expire_le"] > time.time() + 86000
    assert db.supprimer_commande("vieille") and db.commande_active("vieille") is None
    assert not db.supprimer_commande("vieille")
    assert db.prolonger_commande("vieille", 86400) and db.commande_active("vieille")  # +7 jours la réactive


@pytest.mark.asyncio
async def test_validation_par_dantek(tmp_path):
    """Par défaut, la commande attend DanTek : acceptée -> active 7 jours, échange validé ; refusée -> points rendus."""
    bot, envoyes = faux_bot(tmp_path)
    cp = CommandesPerso(bot)
    cp.reward_id = "R"
    statuts = []

    async def statut(reward_id, redemption_id, s):
        statuts.append((reward_id, redemption_id, s))
        return True
    cp._statut_twitch = statut
    p = Paiement("!capitaine Mon capitaine est le meilleur")
    p.id = "E1"
    await cp.traiter(p)
    assert p.etat is None and "en attente de validation" in envoyes[-1]  # l'échange reste en attente sur Twitch
    assert bot.storage.commande_active("capitaine") is None
    autre = Paiement("!capitaine autre", uid="43", nom="Moustik")
    await cp.traiter(autre)
    assert autre.etat == "rembourse"  # le nom est réservé tant que la première attend
    assert await cp.accepter("!Capitaine") is None
    assert bot.storage.commande_active("capitaine")["expire_le"] > time.time() + 6.9 * 86400
    assert statuts[-1] == ("R", "E1", "FULFILLED") and "validée et active" in envoyes[-1]
    assert "pas de commande" in await cp.accepter("capitaine")  # déjà acceptée

    p2 = Paiement("!pirate Arrr", uid="44", nom="Kiwi")
    p2.id = "E2"
    await cp.traiter(p2)
    assert await cp.refuser("pirate") is None
    assert statuts[-1] == ("R", "E2", "CANCELED") and "remboursés" in envoyes[-1]
    assert bot.storage.commande_active("pirate") is None and not bot.storage.prolonger_commande("pirate", 86400)

@pytest.mark.asyncio
async def test_une_commande_par_personne_et_accepte_arobase(tmp_path):
    bot, envoyes = faux_bot(tmp_path)
    cp = CommandesPerso(bot)
    cp.reward_id = "R"

    async def statut(*a):
        return True
    cp._statut_twitch = statut
    p = Paiement("!capitaine Mon capitaine", uid="42", nom="Capitaine_Pixel")
    await cp.traiter(p)
    deuxieme = Paiement("!pirate Arrr", uid="42", nom="Capitaine_Pixel")
    await cp.traiter(deuxieme)
    assert deuxieme.etat == "rembourse" and "une seule par personne" in envoyes[-1] and "en attente" in envoyes[-1]
    assert "pas de commande en attente pour @Inconnu" in await cp.accepter("@Inconnu")
    assert await cp.accepter("@capitaine_pixel") is None  # par le pseudo du viewer, sans tenir compte des majuscules
    assert bot.storage.commande_active("capitaine") is not None
    troisieme = Paiement("!pirate Arrr", uid="42", nom="Capitaine_Pixel")
    await cp.traiter(troisieme)
    assert troisieme.etat == "rembourse" and "encore active" in envoyes[-1]
    autre = Paiement("!pirate Arrr", uid="43", nom="Moustik")
    await cp.traiter(autre)
    assert autre.etat is None and "en attente" in envoyes[-1]  # un autre viewer, lui, peut
    assert await cp.refuser("@Moustik") is None