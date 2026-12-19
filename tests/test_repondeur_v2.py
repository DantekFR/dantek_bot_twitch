"""Répondeur au prompt v2 : historique sans les réponses « @pseudo », début de prompt stable (cache), préchauffage."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from dantek_bot_twitch.ia.chaine import ConfigChaine, LiveContext
from dantek_bot_twitch.ia.repondeur import Auteur, RepondeurV1, couper_phrase, retirer_emotes_inconnues
from dantek_bot_twitch.ia.tokens import estimate_tokens
from dantek_bot_twitch.modules.storage import Database

CH = "1234"


@pytest.fixture
def bot(tmp_path):
    db = Database(tmp_path / "bot.db")
    b = SimpleNamespace(storage=db, live=LiveContext(started_at=datetime.now(timezone.utc) - timedelta(minutes=40),
                                                      title="Du Rust", category="Software and Game Development"),
                        token_store=SimpleNamespace(get=lambda role: {}),
                        config=SimpleNamespace(owner_id=CH, twitch_client_id="x", bot_id="999"))
    yield b
    db.close()


def rep(bot):
    chaine = ConfigChaine(bot_name="Tek_IA", faits=["Le streamer s'appelle DanTek."], emotes={"dantekfSalut": "salut"})
    return RepondeurV1(bot, chaine, estimate_tokens, url="http://deck:11434", model="dantek-gemma4", version="v2")


def prefixe(a, b):
    n = 0
    while n < min(len(a), len(b)) and a[n] == b[n]:
        n += 1
    return n


@pytest.mark.asyncio
async def test_reponses_du_bot_hors_historique(bot):
    db = bot.storage
    db.log_chat_message_v1(CH, "42", "Moustik", "@Tek_IA ça va ?", set(), 0)
    db.log_chat_message_v1(CH, "999", "Tek_IA", "@Moustik Oui et toi ?", {"bot"}, 0, True)
    db.log_chat_message_v1(CH, "7", "Luna", "@Tek_IA salut", set(), 0)
    db.log_chat_message_v1(CH, "999", "Tek_IA", "@Luna Salut Luna !", {"bot"}, 0, True)
    db.log_chat_message_v1(CH, "999", "Tek_IA", "Rejoignez le Discord : !discord", {"bot"}, 0, True)
    r = rep(bot)
    msgs = r.messages(await r.build_inputs(Auteur("42", "Moustik", set()), "@Tek_IA et Rust ?", CH))
    u = msgs[1]["content"]
    histo = u.split("[MAINTENANT]")[0]
    assert "Oui et toi" not in histo and "Salut Luna" not in histo
    assert "Rejoignez le Discord" in histo                     # message du bot sans @ : reste
    assert "[TES RÉPONSES RÉCENTES]" in u and "@Moustik Oui et toi ?" in u and "Salut Luna" not in u
    assert "[MAINTENANT]" not in msgs[0]["content"]


@pytest.mark.asyncio
async def test_debut_stable_entre_deux_auteurs_et_deux_minutes(bot):
    db = bot.storage
    for i in range(30):
        db.log_chat_message_v1(CH, str(i), f"viewer{i}", f"message {i}", set(), 0)
    r = rep(bot)
    a = r.messages(await r.build_inputs(Auteur("1", "viewer1", set()), "@Tek_IA question A", CH))
    db.log_chat_message_v1(CH, "5", "viewer5", "un message de plus", set(), 0)
    b = r.messages(await r.build_inputs(Auteur("2", "viewer2", {"vip"}), "@Tek_IA question B", CH))
    assert a[0] == b[0]
    histo_a = a[1]["content"].split("\n\n[MAINTENANT]")[0]
    assert prefixe(a[1]["content"], b[1]["content"]) >= len(histo_a) - 1


@pytest.mark.asyncio
async def test_prechauffe_meme_debut_que_la_vraie_question(bot):
    db = bot.storage
    for i in range(10):
        db.log_chat_message_v1(CH, str(i), f"viewer{i}", f"message {i}", set(), 0)
    r = rep(bot)
    pre = r.messages_prechauffe(CH)
    vrai = r.messages(await r.build_inputs(Auteur("1", "viewer1", set()), "@Tek_IA hello", CH))
    assert pre[0] == vrai[0]
    assert vrai[1]["content"].startswith(pre[1]["content"] + "\n\n[MAINTENANT]")


def test_couper_phrase():
    assert couper_phrase("Rust est un langage sûr. Il est aussi très rapide et on peut") == "Rust est un langage sûr."
    assert couper_phrase("pas de point du tout ici") == "pas de point du tout ici"


def test_emotes_inconnues_retirees():
    em = {"dantekfSalut": "salut", "dantekfLol": "rire"}
    assert retirer_emotes_inconnues("et le soir les soirées jeux dantekf", em) == "et le soir les soirées jeux"
    assert retirer_emotes_inconnues("Salut dantekfHi", em) == "Salut"
    assert retirer_emotes_inconnues("ahah dantekfLOL", em) == "ahah"
    assert retirer_emotes_inconnues("Salut à tous dantekfSalut", em) == "Salut à tous dantekfSalut"
