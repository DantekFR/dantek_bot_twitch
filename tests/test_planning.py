"""Planning des lives : !planning et ligne « {planning} » des faits de l'IA, depuis [planning] de chaine.toml."""

from dantek_bot_twitch.ia.chaine import ConfigChaine, load_chaine
from dantek_bot_twitch.modules import planning

SECTION = {"horaire": "du lundi au vendredi, vers 10 h - 14 h", "note": "ça peut bouger",
           "lives": [{"jour": "lundi", "quoi": "dev, chat_terminal en Rust"},
                     {"jour": "lundi", "heure": "vers 21 h", "quoi": "soirée jeux avec un ami streamer"},
                     {"jour": "Jeudi", "quoi": "Crimson Desert"}]}


def test_texte_chat():
    assert planning.texte_chat(SECTION) == (
        "Planning des lives (du lundi au vendredi, vers 10 h - 14 h) : lun. : dev, chat_terminal en Rust · "
        "lun. vers 21 h : soirée jeux avec un ami streamer · jeu. : Crimson Desert — ça peut bouger")


def test_fait_pour_l_ia():
    assert planning.fait(SECTION) == (
        "Planning des lives (du lundi au vendredi, vers 10 h - 14 h) : lundi : dev, chat_terminal en Rust ; "
        "lundi vers 21 h : soirée jeux avec un ami streamer ; Jeudi : Crimson Desert. ça peut bouger")


def test_vide_ou_absent(tmp_path):
    assert planning.texte_chat(None) is None and planning.fait({}) == ""
    assert planning.texte_chat({"lives": [{"jour": "lundi", "quoi": " "}]}) is None
    assert planning.lire(tmp_path / "rien.toml") is None
    f = tmp_path / "c.toml"
    f.write_text("pas = = du toml", encoding="utf-8")
    assert planning.lire(f) is None


def test_trop_long():
    s = {"lives": [{"jour": "lundi", "quoi": "x" * 80} for _ in range(8)]}
    t = planning.texte_chat(s)
    assert len(t) == planning.LIMITE and t.endswith("…")


def test_ligne_planning_dans_les_faits():
    cfg = ConfigChaine(faits=["Le streamer s'appelle DanTek.", "{planning}"], planning=SECTION)
    faits = cfg.faits_du_live(None)
    assert faits[0] == "Le streamer s'appelle DanTek." and faits[1].startswith("Planning des lives")
    assert ConfigChaine(faits=["{planning}"]).faits_du_live(None) == []   # sans planning : ligne retirée


def test_chaine_du_depot():
    from dantek_bot_twitch.config import ROOT
    cfg = load_chaine(ROOT / "config" / "chaine.toml")
    assert any(f.startswith("Planning des lives") for f in cfg.faits_du_live(None))
    assert planning.texte_chat(planning.lire(ROOT / "config" / "chaine.toml"))
