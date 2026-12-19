"""09/12 : les questions dites (Alt+B) entrent dans l'historique du chat lu par l'IA, pour que la suivante ait son contexte."""
import asyncio
from types import SimpleNamespace

from dantek_bot_twitch.modules.storage import Database
from dantek_bot_twitch.voix import oral


class Repondeur:
    """Faux répondeur : lit l'historique au moment de construire la question, comme le vrai (avant d'enregistrer)."""

    def __init__(self, storage):
        self.storage, self.vus = storage, []
        self.chaine = SimpleNamespace(bot_name="Dantekos_Bot")

    async def build_inputs(self, auteur, message, channel_id):
        self.vus.append((message, [r["text"] for r in self.storage.history_rows(channel_id, 0)]))
        return message

    def messages(self, inputs):
        return [inputs]

    async def ask(self, msgs, priorite=2):
        return "stay ou remain" if "reste" in msgs[0] else "nickname"

    def journaliser(self, *a, **k):
        pass


def test_la_question_precedente_est_dans_l_historique(tmp_path):
    db = Database(tmp_path / "t.db")
    db.display_name = lambda i: "DanTek"
    rep = Repondeur(db)
    bot = SimpleNamespace(sondages=None, repondeur=rep, storage=db,
                          config=SimpleNamespace(owner_id=1, bot_id=2, ollama_url="http://127.0.0.1:9"))
    o = oral.Oral(bot, oral.ConfigVoix(chat=False))
    entendu = ["Comment on dit \"reste\" en anglais ?", "Pseudo"]

    async def transcrire(wav, vocabulaire=""):
        return entendu.pop(0), 0.1

    async def dire(texte):
        return b"", 0.0

    async def jouer(*a, **k):
        pass
    o.stt = SimpleNamespace(transcrire=transcrire, nom="faux")
    o.tts = SimpleNamespace(dire=dire)
    o._jouer = jouer

    async def scenario():
        await o.echange(b"", 2.0)
        await o.echange(b"", 1.0)
    asyncio.run(scenario())
    (q1, avant1), (q2, avant2) = rep.vus
    assert avant1 == []                                     # la question en cours n'est pas dans son propre historique
    assert q2 == "@Dantekos_Bot Pseudo"
    assert avant2 == ["@Dantekos_Bot Comment on dit \"reste\" en anglais ?", "(à voix haute) @DanTek stay ou remain"]   # la réponse dite aussi (19/12)
