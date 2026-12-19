"""Elle s'appelle Tekia (19/12) : jamais « Tek_IA » écrit dans une réponse, sauf une mention @Tek_IA."""

from dantek_bot_twitch.ia.repondeur import clean_answer


def test_nom_ecrit_tekia():
    assert clean_answer("Je suis Tek_IA, l'IA de la chaîne.", "Tek_IA") == "Je suis Tekia, l'IA de la chaîne."
    assert clean_answer("Tek-IA et TekIA et tek ia", "Tek_IA") == "Tekia et Tekia et Tekia"
    assert clean_answer("Tek_IA : salut", "Tek_IA") == "salut"
    assert clean_answer("Écris @Tek_IA pour me parler", "Tek_IA") == "Écris @Tek_IA pour me parler"
    assert clean_answer("Tekia est là, technique et tekiane", "Tek_IA") == "Tekia est là, technique et tekiane"
