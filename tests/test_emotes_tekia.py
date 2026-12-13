"""Emotes dans la fenêtre de Tekia (13/12/2026) : images au lieu du code écrit en toutes lettres."""
import json
from types import SimpleNamespace

from dantek_bot_twitch.modules.storage import Database
from dantek_bot_twitch.overlay.serveur import Overlay


def _overlay(tmp_path):
    ov = Overlay(SimpleNamespace(storage=Database(tmp_path / "bot.db")))
    ov.emotes = {"dantekfLove": "111", "LUL": "222"}
    return ov


def test_codes_connus_en_images(tmp_path):
    ov = _overlay(tmp_path)
    assert ov.morceaux_emotes("Merci à toi dantekfLove LUL !") == [
        {"t": "Merci à toi "}, {"e": "111", "t": "dantekfLove"}, {"t": " "}, {"e": "222", "t": "LUL"}, {"t": " !"}]


def test_mot_entier_seulement(tmp_path):
    ov = _overlay(tmp_path)
    assert ov.morceaux_emotes("dantekfLove! LULU") == [{"t": "dantekfLove! LULU"}]


def test_parle_envoie_les_morceaux_seulement_avec_une_emote(tmp_path):
    ov = _overlay(tmp_path)
    envois = []
    ov.diffuser = lambda type_, **d: envois.append(json.loads(json.dumps({"type": type_, **d})))
    ov.parle("Salut dantekfLove", 2)
    ov.parle("Salut le chat", 2)
    assert envois[0]["morceaux"][1] == {"e": "111", "t": "dantekfLove"}
    assert "morceaux" not in envois[1]
