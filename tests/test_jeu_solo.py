"""Le jeu solo ne doit pas passer pour le jeu du live quand la catégorie est un autre jeu (30/11)."""

from datetime import datetime, timedelta, timezone

import pytest

from dantek_bot_twitch.config import ROOT as REPO
from dantek_bot_twitch.ia.chaine import ConfigChaine, LiveContext, load_chaine

JEU = {"nom": "Crimson Desert", "fait": "Jeu solo en cours : {jeu}.",
       "fait_autre_jeu": "Série solo : {jeu}. Ce n'est pas le jeu de ce live."}


def cfg(**kw):
    return ConfigChaine(faits=["Le streamer s'appelle DanTek.", "{jeu_solo}", "Fin."], jeu_solo=JEU, **kw)


def test_hors_live_et_sur_le_jeu_solo():
    assert cfg().faits_du_live(None) == ["Le streamer s'appelle DanTek.", "Jeu solo en cours : Crimson Desert.", "Fin."]
    assert cfg().faits_du_live("crimson desert")[1] == "Jeu solo en cours : Crimson Desert."


def test_autre_jeu_en_live():
    faits = cfg().faits_du_live("Expedition: Into Darkness")
    assert faits[1] == "Série solo : Crimson Desert. Ce n'est pas le jeu de ce live."
    assert not any("en cours : Crimson" in f for f in faits)


def test_sans_section_la_ligne_disparait():
    c = ConfigChaine(faits=["A.", "{jeu_solo}"])
    assert c.faits_du_live(None) == ["A."] and c.faits_du_live("X") == ["A."]


def test_live_dev_sans_jeu_en_cours():
    c = cfg(categories={"Software and Game Development": {"jeu": False}})
    c.jeu_solo = {**JEU, "fait_hors_jeu": "Série solo : {jeu}."}
    assert c.faits_du_live("Software and Game Development")[1] == "Série solo : Crimson Desert."
    assert c.faits_du_live("Expedition: Into Darkness")[1] == "Série solo : Crimson Desert. Ce n'est pas le jeu de ce live."


def test_config_du_depot():
    c = load_chaine(REPO / "config" / "chaine.toml")
    assert "{jeu_solo}" in c.faits
    assert not any("difficulté normale" in f for f in c.faits_du_live(None))
    assert "difficulté normale" in c.categories["Crimson Desert"]["description"]
    assert any("Ce n'est pas le jeu de ce live" in f for f in c.faits_du_live("Expedition: Into Darkness"))
    dev = c.faits_du_live("Software and Game Development")
    assert not any("gamedev" in f.casefold() and "vendredi" in f for f in dev)
    assert not any("jeu en cours" in f for f in dev)
    assert "pas du développement de jeu" in c.categories["Software and Game Development"]["description"]


@pytest.mark.asyncio
async def test_prompt_pendant_un_autre_jeu(tmp_path):
    from types import SimpleNamespace
    from dantek_bot_twitch.ia.repondeur import Auteur, RepondeurV1
    from dantek_bot_twitch.ia.tokens import estimate_tokens
    from dantek_bot_twitch.modules.storage import Database
    db = Database(tmp_path / "bot.db")
    try:
        bot = SimpleNamespace(storage=db, token_store=SimpleNamespace(get=lambda role: {}),
                              config=SimpleNamespace(owner_id="1", twitch_client_id="x", bot_id="9"),
                              live=LiveContext(started_at=datetime.now(timezone.utc) - timedelta(hours=1),
                                               title="Soirée", category="Expedition: Into Darkness"))
        r = RepondeurV1(bot, cfg(), estimate_tokens, url="http://deck:11434", model="m")
        inp = await r.build_inputs(Auteur("1", "DanTekFR", {"broadcaster"}), "@Dantekos_Bot je suis mort", "1")
        system = r.messages(inp)[0]["content"]
        assert "Jeu solo en cours" not in system and "Ce n'est pas le jeu de ce live" in system
        assert "Catégorie : Expedition: Into Darkness" in system
    finally:
        db.close()
