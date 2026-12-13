"""Sondage à la voix : « A ou B » n'importe où dans la phrase, 2 min par défaut (08/12 au matin : trois essais)."""
from dantek_bot_twitch.modules import sondage as s


def _lance(phrase):
    action, d = s.analyser_oral(phrase)
    assert action == "lancer" and not d.erreur, (phrase, d)
    return d


def test_essais_du_08_12():
    d = _lance("Sondage. Je tape à droite ou à gauche. Une minute.")
    assert d.choix == ["À droite", "À gauche"] and d.duree == 60 and d.question == "Je tape à droite ou à gauche ?"
    d = _lance("Sondage. Je tape sur quelle plateforme, gauche ou droite ? Une minute.")
    assert d.choix == ["Gauche", "Droite"] and d.question.startswith("Je tape sur quelle plateforme")


def test_deux_minutes_par_defaut():
    d = _lance("sondage je vais à gauche ou à droite")
    assert d.duree == 120 and d.choix == ["À gauche", "À droite"]


def test_plusieurs_choix_et_ancienne_forme():
    assert _lance("Sondage : on attaque le dragon, la forteresse ou le volcan").choix == \
        ["Le dragon", "La forteresse", "Le volcan"]
    assert _lance("Sondage. Quel boss ensuite ? Le dragon ou la forteresse.").choix == ["Le dragon", "La forteresse"]


def test_resume_pour_le_panneau():
    d = _lance("Sondage. Je tape à droite ou à gauche.")
    assert s.resume(d) == "Sondage « Je tape à droite ou à gauche ? » : À droite / À gauche — " + s.texte_duree(120)
    assert s.resume(s.analyser("Je tape où ?")).startswith("Sondage pas lancé")
