"""Viewers cités sans « @ » : pseudo écrit, dit au micro (retranscrit) ou surnom. Pseudos inventés."""

import time

from dantek_bot_twitch.ia.chaine import load_surnoms
from dantek_bot_twitch.ia.viewers_cites import cles, viewers_cites
from dantek_bot_twitch.modules.storage import Database

CONNUS = [("1", "Pixel_NomadeTV"), ("2", "Kiwi_Rouge"), ("3", "LaCanardeuse"), ("4", "Moustik42"), ("9", "DanTekFR")]


def test_cles_sans_suffixe_ni_chiffres():
    assert cles("Pixel_NomadeTV") == {"pixelnomadetv", "pixelnomade"}
    assert cles("Moustik42") == {"moustik42", "moustik"}
    assert cles("Zo") == set()          # trop court : seulement par surnom


def test_pseudo_ecrit_sans_arobase():
    assert viewers_cites("est-ce que kiwi_rouge a fait son lit ce matin ?", CONNUS) == [("2", "Kiwi_Rouge")]


def test_pseudo_dit_au_micro():
    # retranscription de la voix : espaces, majuscules, « TV » séparé
    assert viewers_cites("Il y a Pixel Nomade TV sur le stream, tu sais quel jour on est ?", CONNUS) == [("1", "Pixel_NomadeTV")]
    assert viewers_cites("Tu salues Moustik de ma part", CONNUS) == [("4", "Moustik42")]


def test_surnom_et_ordre_d_apparition():
    surnoms = {"Kiwi": "Kiwi_Rouge", "La Canarde": "LaCanardeuse"}
    assert viewers_cites("Tu salues la Canarde et Kiwi s'il te plaît", CONNUS, surnoms) == [
        ("3", "LaCanardeuse"), ("2", "Kiwi_Rouge")]
    assert viewers_cites("des kiwis au marché", CONNUS, {"Kiwi": "Kiwi_Rouge"}) == []   # mot entier seulement


def test_exclus_auteur_et_streamer():
    assert viewers_cites("Kiwi_Rouge dit que DanTekFR est fatigué", CONNUS, exclus={"2", "9"}) == []


def test_viewers_connus_et_surnoms(tmp_path):
    db = Database(tmp_path / "bot.db")
    now = int(time.time())
    with db._lock:
        for i, (vid, nom, bot) in enumerate([("2", "kiwi_rouge", 0), ("2", "Kiwi_Rouge", 0), ("7", "Dantekos_Bot", 1)]):
            db.conn.execute("INSERT INTO chat_messages (channel_id, viewer_id, viewer, text, created_at, is_bot) "
                            "VALUES (?, ?, ?, ?, ?, ?)", ("c", vid, nom, "salut", now + i, bot))
        db.conn.commit()
    assert db.viewers_connus("c", now - 10) == [("2", "Kiwi_Rouge")]
    f = tmp_path / "surnoms.toml"
    f.write_text('[surnoms]\n"Kiwi" = "Kiwi_Rouge"\n', encoding="utf-8")
    assert load_surnoms(f) == {"Kiwi": "Kiwi_Rouge"}
    assert load_surnoms(tmp_path / "absent.toml") == {}
