"""Prédictions Twitch (paris en points de chaîne), 13/12 : lecture des phrases et déroulé avec un faux Twitch."""
import asyncio
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.modules import prediction as pr


def test_lancer_question_choix_duree():
    d = pr.analyser("DanTek bat le boss ? Oui ou non, 3 minutes")
    assert (d.question, d.choix, d.duree, d.erreur) == ("DanTek bat le boss ?", ["Oui", "Non"], 180, "")
    d = pr.analyser("DanTek bat le boss ?")
    assert d.choix == ["Oui", "Non"] and d.duree == 120 and not d.erreur      # sans choix : Oui / Non
    d = pr.analyser("Combien de morts avant le boss ? Zéro, une ou plus de deux")
    assert d.choix == ["Zéro", "Une", "Plus de deux"]
    assert pr.analyser("Il survit ? Oui ou non, 10 secondes").duree == 30     # minimum de Twitch
    assert len(pr.analyser("Est-ce que DanTek va réussir à finir ce donjon interminable sans mourir ?").question) <= 45


@pytest.mark.parametrize("phrase,attendu", [
    ("Prédiction : DanTek bat le boss ? Oui ou non, 2 minutes", "lancer"),
    ("Tekia, lance une prédiction : il survit ?", "lancer"),
    ("Ferme les paris", "ferme"),
    ("Annule la prédiction", "annule"),
    ("Résultat de la prédiction : oui", "resultat"),
    ("Prédiction gagnée : non", "resultat"),
    ("Ne lance pas de prédiction", "doute"),
    ("T'as vu la prédiction ?", "doute"),
    ("Prédiction", "doute"),
    ("Prédiction : il gagne ? euh non, attends", "doute"),
])
def test_phrases_dites(phrase, attendu):
    a = pr.analyser_oral(phrase, en_attente=True)
    assert a is not None and a[0] == attendu, a


def test_resultat_sans_le_mot_seulement_si_des_paris_attendent():
    assert pr.analyser_oral("Résultat : oui", en_attente=True) == ("resultat", "oui")
    assert pr.analyser_oral("Résultat : oui", en_attente=False) is None
    assert pr.analyser_oral("Ferme les paris", en_attente=False) is None
    assert pr.analyser_oral("Résultat du sondage", en_attente=True) is None
    assert pr.analyser_oral("Envoie le Discord", en_attente=True) is None


def test_trouver_issue():
    issues = ["Oui", "Non"]
    assert pr.trouver_issue("oui", issues) == 0
    assert pr.trouver_issue("c'est non", issues) == 1
    assert pr.trouver_issue("le deuxième", ["Le dragon", "La forteresse"]) == 1
    assert pr.trouver_issue("la forteresse", ["Le dragon", "La forteresse"]) == 1
    assert pr.trouver_issue("le volcan", ["Le dragon", "La forteresse"]) is None


class FauxTwitch:
    def __init__(self, status=200):
        self.status, self.appels, self.p = status, [], None

    async def requete(self, methode, **kw):
        self.appels.append((methode, kw.get("json") or kw.get("params")))
        if self.status != 200:
            return self.status, {"message": "Unauthorized"}
        if methode == "POST":
            j = kw["json"]
            self.p = {"id": "p1", "title": j["title"], "status": "ACTIVE", "prediction_window": j["prediction_window"],
                      "outcomes": [{"id": f"o{k}", "title": o["title"], "users": 0, "channel_points": 0}
                                   for k, o in enumerate(j["outcomes"])]}
        elif methode == "PATCH":
            j = kw["json"]
            self.p["status"] = j["status"]
            if j["status"] == "RESOLVED":
                self.p["outcomes"][0].update(users=3, channel_points=500)
                self.p["outcomes"][1].update(users=2, channel_points=700)
        return 200, {"data": [dict(self.p)]}


def faux(status=200):
    dits = []
    bot = SimpleNamespace(config=SimpleNamespace(owner_id="1"), overlay=None)
    p = pr.Predictions(bot)
    t = FauxTwitch(status)
    p._requete = t.requete

    async def dire(phrase):
        dits.append(phrase)
    p.dire = dire
    return p, t, dits


def test_lancer_fermer_resoudre():
    p, t, dits = faux()

    async def scenario():
        assert (await p.oral("Prédiction : DanTek bat le boss ? Oui ou non, 2 minutes")) == "lancer"
        assert t.appels[0][1]["outcomes"] == [{"title": "Oui"}, {"title": "Non"}]
        assert t.appels[0][1]["prediction_window"] == 120
        assert "Une prédiction attend déjà" in await p.lancer(pr.analyser("Encore ? Oui ou non"))
        assert (await p.oral("Ferme les paris")) == "ferme"
        assert (await p.oral("Résultat : oui")) == "resultat"
        p.arreter()
    asyncio.run(scenario())
    assert dits[0].startswith("Prédiction ! DanTek bat le boss ? Oui, ou Non")
    assert dits[1].startswith("Les paris sont fermés")
    assert dits[2] == "Résultat : Oui ! 3 parieurs gagnants se partagent 1 200 points."
    assert t.appels[-1][1]["winning_outcome_id"] == "o0"
    assert not p.en_attente()


def test_annuler_et_choix_inconnu():
    p, t, dits = faux()

    async def scenario():
        await p.lancer(pr.analyser("Il survit ? Oui ou non"))
        assert "Je n'ai pas trouvé le choix" in await p.resoudre("peut-être")
        assert await p.annuler() == pr.ANNULEE
        assert t.appels[-1][1]["status"] == "CANCELED"
        assert await p.annuler() == "Il n'y a pas de prédiction en cours."
        p.arreter()
    asyncio.run(scenario())


def test_sans_autorisation_twitch():
    p, t, dits = faux(status=401)
    phrase = asyncio.run(p.lancer(pr.analyser("Il survit ? Oui ou non")))
    assert "autorisation Twitch" in phrase and pr.est_erreur(phrase)


def test_touche_des_commandes_passe_par_la_prediction():
    from dantek_bot_twitch.voix import oral
    vus, dits = [], []

    class P:
        def en_attente(self):
            return False

        async def oral(self, texte):
            vus.append(texte)
            return "lancer" if texte.startswith("Prédiction :") else ""

    bot = SimpleNamespace(predictions=P(), sondages=None, config=SimpleNamespace(owner_id=1, ollama_url="http://127.0.0.1:9"),
                          storage=SimpleNamespace(display_name=lambda i: "DanTek"))
    o = oral.Oral(bot, oral.ConfigVoix())
    entendu = ["Prédiction : il survit ? Oui ou non"]

    async def transcrire(wav, vocabulaire=""):
        return entendu.pop(0), 0.1

    async def parler(texte, affiche=None, **k):
        dits.append(texte)
        return True
    o.stt = SimpleNamespace(transcrire=transcrire, nom="faux")
    o.parler = parler
    m = asyncio.run(o.echange(b"", 2.0, commande=True))
    assert m["commande"] == "prediction" and vus == ["Prédiction : il survit ? Oui ou non"] and dits == []
