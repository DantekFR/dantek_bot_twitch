"""Sondages Twitch : !sondage et demandes orales (Alt+C, et Alt+B en filet), analyse de la phrase, résultat dit par Dantekos."""

import asyncio
from types import SimpleNamespace

from dantek_bot_twitch.modules import ban_partage, sondage


def test_commande_ecrite():
    d = sondage.analyser("Quel boss ensuite ? | Le dragon | La forteresse | 3 min")
    assert (d.question, d.choix, d.duree, d.erreur) == ("Quel boss ensuite ?", ["Le dragon", "La forteresse"], 180, "")
    d = sondage.analyser("quel jeu la semaine prochaine ? Crimson ou Sons of the Forest ou The Forest")
    assert d.choix == ["Crimson", "Sons of the Forest", "The Forest"] and d.duree == sondage.duree_defaut()


def test_phrase_orale():
    action, d = sondage.analyser_oral("Dantekos, lance un sondage. Quel boss on fait ensuite ? Le dragon ou la forteresse, "
                                      "pendant deux minutes.")
    assert action == "lancer" and d.question == "Quel boss on fait ensuite ?"
    assert d.choix == ["Le dragon", "La forteresse"] and d.duree == 120
    action, d = sondage.analyser_oral("Est-ce que tu peux faire un sondage : on construit la base où ? Près du lac, "
                                      "dans la grotte, sur la falaise")
    assert action == "lancer" and d.choix == ["Près du lac", "Dans la grotte", "Sur la falaise"]
    _, d = sondage.analyser_oral("Dante Cos, sondage sur le prochain boss, entre le dragon et la forteresse pendant 30 secondes")
    assert d.question == "Le prochain boss ?" and d.choix == ["Le dragon", "La forteresse"] and d.duree == 30


def test_fin_annule_et_pas_un_sondage():
    assert sondage.analyser_oral("Dantekos, fin du sondage.") == ("fin", None)
    assert sondage.analyser_oral("arrête le sondage s'il te plaît") == ("fin", None)
    assert sondage.analyser_oral("Dantekos, sondage terminé") == ("fin", None)
    assert sondage.analyser_oral("Annule le sondage") == ("annule", None)
    assert sondage.analyser_oral("C'est quoi un sondage selon toi ?") is None
    assert sondage.analyser_oral("Tu connais le boss de Crimson ?") is None


def test_erreurs_et_limites():
    assert "deux choix" in sondage.analyser_oral("lance un sondage : quel boss ?")[1].erreur
    assert "5 choix" in sondage.analyser("Lequel ? | a | b | c | d | e | f").erreur
    d = sondage.analyser("Une question vraiment beaucoup trop longue pour tenir dans un titre de sondage ? "
                         "Un choix bien trop long pour Twitch franchement ou court")
    assert len(d.question) <= 60 and d.question.endswith("?") and all(len(c) <= 25 for c in d.choix)


def test_phrases_de_dantekos():
    assert sondage.resultat([{"titre": "Le dragon", "votes": 5}, {"titre": "La forteresse", "votes": 3}]) == \
        "Fin du sondage : Le dragon, avec 62 % des votes."
    assert sondage.resultat([{"titre": "A", "votes": 2}, {"titre": "B", "votes": 2}]) == \
        "Fin du sondage : égalité entre A et B, avec 2 votes chacun."
    assert sondage.resultat([{"titre": "A", "votes": 0}, {"titre": "B", "votes": 0}]) == "Fin du sondage : personne n'a voté."
    assert sondage.texte_duree(150) == "2 minutes 30" and sondage.texte_duree(45) == "45 secondes"
    # !sondage : erreurs dans le chat, le reste à la voix
    assert sondage.est_erreur("Il n'y a pas de sondage en cours.") and sondage.est_erreur("Je n'ai pas compris le sondage : x.")
    assert not sondage.est_erreur("Sondage annulé.") and not sondage.est_erreur("") \
        and not sondage.est_erreur("Sondage ! Quel boss ? A, ou B. Vous avez 2 minutes pour voter.")


def test_scope_dans_le_lien():
    assert "channel:manage:polls" in ban_partage.lien_autorisation()


def test_lancer_puis_resultat(monkeypatch):
    """Lancement, suivi (votes puis fin), phrases dites et états envoyés à l'overlay, sans réseau."""
    dormir = asyncio.sleep
    monkeypatch.setattr(sondage.asyncio, "sleep", lambda s: dormir(0))
    dits, ecran = [], []
    bot = SimpleNamespace(config=SimpleNamespace(owner_id=1, twitch_client_id="x"),
                          token_store=SimpleNamespace(get=lambda k: {"access_token": "t"}),
                          overlay=SimpleNamespace(diffuser=lambda t, **e: ecran.append(e)),
                          oral=SimpleNamespace(parler=None))

    async def parler(texte, **k):
        dits.append(texte)
        return True
    bot.oral.parler = parler
    s = sondage.Sondages(bot)
    reponses = iter([
        (200, {"data": [{"id": "p1", "title": "Quel boss ?", "duration": 120,
                         "choices": [{"id": "a", "title": "Le dragon"}, {"id": "b", "title": "La forteresse"}]}]}),
        (200, {"data": [{"status": "ACTIVE", "choices": [{"id": "a", "votes": 1}, {"id": "b", "votes": 3}]}]}),
        (200, {"data": [{"status": "COMPLETED", "choices": [{"id": "a", "votes": 2}, {"id": "b", "votes": 6}]}]}),
    ])

    async def requete(methode, **kw):
        return next(reponses)
    s._requete = requete

    async def scenario():
        phrase = await s.lancer(sondage.analyser("Quel boss ? Le dragon ou la forteresse"))
        assert phrase.startswith("Sondage ! Quel boss ? Le dragon, ou La forteresse.")
        assert "déjà en cours" in await s.lancer(sondage.analyser("Autre ? a ou b"))
        await s._suivi
    asyncio.run(scenario())
    assert dits == ["Fin du sondage : La forteresse, avec 75 % des votes."]
    assert ecran[0]["etat"] == "en_cours" and ecran[-1]["etat"] == "fini" and ecran[-1]["total"] == 8


def test_touche_des_commandes():
    """Alt+C : tout ce qui parle de sondage est une commande ; durée dite à la fin sans « pendant »."""
    phrase = "Je voudrais un sondage : quel jeu demain ? Crimson ou Sons of the Forest, 3 minutes."
    assert sondage.analyser_oral(phrase) is None   # Alt+B : ressemble à une phrase pour l'IA
    action, d = sondage.analyser_oral(phrase, strict=False)
    assert action == "lancer" and d.choix == ["Crimson", "Sons of the Forest"] and d.duree == 180
    assert sondage.analyser_oral("Bon, on arrête le sondage", strict=False) == ("fin", None)
    assert sondage.analyser_oral("Bon, on arrête le sondage") == ("fin", None)
    assert sondage.analyser_oral("Vas-y supprime-moi ce sondage", strict=False) == ("annule", None)
    assert sondage.analyser_oral("Lance un vote", strict=False) is None
    _, d = sondage.analyser_oral("Je voudrais un sondage sur le prochain boss, entre le dragon et la forteresse", strict=False)
    assert d.question == "Le prochain boss ?" and d.choix == ["Le dragon", "La forteresse"]
    # « 5 minutes ou 10 minutes », « dans 5 minutes » : ce sont des choix, pas la durée
    assert sondage.analyser("On joue combien ? 5 minutes ou 10 minutes").choix == ["5 minutes", "10 minutes"]
    d = sondage.analyser("La pause ? Maintenant ou dans 5 minutes")
    assert d.choix == ["Maintenant", "Dans 5 minutes"] and d.duree == sondage.duree_defaut()
    d = sondage.analyser("Quel boss ? Le dragon ou la forteresse 3 minutes")
    assert d.choix == ["Le dragon", "La forteresse"] and d.duree == 180


def test_oral_ne_touche_pas_aux_questions():
    s = sondage.Sondages(SimpleNamespace())
    assert asyncio.run(s.oral("Tu connais le boss de Crimson ?")) == ""
    # Alt+C, phrase pas sûre : "doute", rien n'est envoyé à Twitch (pas de _requete ici) et rien n'est dit par le module
    assert asyncio.run(s.oral("Ne termine pas le sondage", strict=False)) == "doute"


DOUTES = [  # contre-vérification du 06/12 : sur Alt+C, rien n'est fait (ni sondage ni autre commande)
    # négations, contre-ordres
    "Ne termine pas le sondage", "Arrête pas le sondage", "Laisse finir le sondage", "Attends la fin du sondage",
    "Pas encore la fin du sondage", "Annule pas le sondage", "Faut pas annuler le sondage",
    "Ne lance pas de sondage sur le boss, le dragon ou la forteresse",
    "Lance un sondage : quel boss ? Le dragon ou la forteresse. Non, attends, annule",
    "Sondage : quel boss ? Le dragon ou la forteresse, euh non, laisse tomber",
    "Sondage : quel boss ? Le dragon ou la forteresse, non pas la forteresse, le volcan",
    # questions et délais
    "Quand est-ce que le sondage finit ?", "Combien de temps avant la fin du sondage ?", "Le sondage est fini ?",
    "Le sondage finit quand ?", "Fin du sondage dans deux minutes", "Dis-moi quand le sondage est fini",
    "Sondage, finir Crimson ce soir ou demain ?", "C'est quoi le sondage ?",
    # hésitation, futur, souvenir
    "On devrait faire un sondage sur le boss, le dragon ou la forteresse",
    "Je vais faire un sondage tout à l'heure sur le boss, le dragon ou la forteresse",
    "Dans 5 minutes, lance un sondage : quel boss ? Le dragon ou la forteresse",
    "Le sondage d'hier, le dragon ou la forteresse, c'était serré", "Sondage du jour",
    # deux commandes, « sondage » pour autre chose
    "Envoie le Discord, et lance un sondage : quel boss ? Le dragon ou la forteresse",
    "Annule le raid et lance un sondage : quel boss ? Le dragon ou la forteresse", "Fin du sondage et lance le raid",
    "Ferme la fenêtre du sondage", "Retire le dragon du sondage", "Mets le Discord dans le chat pendant le sondage",
]


def test_touche_des_commandes_dans_le_doute_rien():
    for phrase in DOUTES:
        assert sondage.analyser_oral(phrase, strict=False) == ("doute", None), phrase
        assert sondage.analyser_oral(phrase) is None or sondage.analyser_oral(phrase)[0] not in ("fin", "annule"), phrase
    # une correction pour l'IA n'est pas un sondage (voix/commandes_orales.py l'enregistre)
    assert sondage.analyser_oral("Correction : le sondage, c'est sur Twitch, pas sur YouTube ou Discord",
                                 strict=False) is None
    # Alt+B : une question sur le sondage reste pour l'IA
    assert sondage.analyser_oral("Le sondage est fini ?") is None
    # les phrases sûres agissent toujours
    for phrase, action in [("Fin du sondage", "fin"), ("Termine le sondage", "fin"), ("Dantekos, sondage terminé", "fin"),
                           ("Arrête le sondage s'il te plaît", "fin"), ("Annule le sondage", "annule"),
                           ("Sondage : quel boss ? Le dragon ou la forteresse", "lancer")]:
        assert sondage.analyser_oral(phrase, strict=False)[0] == action, phrase


def test_durees_dites():
    def lu(texte):
        d = sondage.analyser(texte)
        return d.choix, d.duree, d.erreur
    boss = "Quel boss ? Le dragon ou la forteresse"
    deux = ["Le dragon", "La forteresse"]
    assert lu(boss + ", pendant deux minutes et demie") == (deux, 150, "")
    assert lu(boss + ", pendant une minute trente") == (deux, 90, "")
    assert lu(boss + ", 1 min 30") == (deux, 90, "")
    assert lu(boss + ", pendant une demi-heure") == (deux, 1800, "")
    assert lu(boss + ", douze minutes") == (deux, 720, "")
    assert lu(boss + ". Vous avez 3 minutes pour voter") == (deux, 180, "")
    assert "durée" in lu(boss + ", pendant trois quarts d'heure")[2]
    _, d = sondage.analyser_oral("Lance un sondage de 3 minutes : quel boss ? Le dragon ou la forteresse", strict=False)
    assert d.question == "Quel boss ?" and d.duree == 180
    # des durées comme choix, ou dans la question : la durée reste celle par défaut
    defaut = sondage.duree_defaut()
    assert lu("Combien de temps de pause ? 5 minutes, 10 minutes, 15 minutes") == \
        (["5 minutes", "10 minutes", "15 minutes"], defaut, "")
    assert lu("On fait quoi ? Continuer ou une pause de 5 minutes") == (["Continuer", "Une pause de 5 minutes"], defaut, "")
    d = sondage.analyser("Je finis le jeu en 30 minutes ? Oui ou non")
    assert d.question == "Je finis le jeu en 30 minutes ?" and d.duree == defaut


def test_decoupage():
    assert sondage.analyser("La note du jeu ? 7,5 ou 8,5").choix == ["7,5", "8,5"]
    assert sondage.analyser("On suit quel avis ? Le choix de Pseudo_Test ou le choix d'Autre_Viewer").choix == \
        ["Le choix de Pseudo_Test", "Le choix d'Autre_Viewer"]
    _, d = sondage.analyser_oral("Sondage : pour qui on vote ? Pour le dragon ou pour la forteresse", strict=False)
    assert d.question == "Pour qui on vote ?"
    _, d = sondage.analyser_oral("Sondage sur le choix du boss : le dragon ou la forteresse", strict=False)
    assert d.question == "Le choix du boss ?" and d.choix == ["Le dragon", "La forteresse"]
