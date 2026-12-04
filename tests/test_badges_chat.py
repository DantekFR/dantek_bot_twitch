from types import SimpleNamespace as N

from dantek_bot_twitch.overlay.serveur import Overlay


def overlay():
    o = Overlay(N(config=N(owner_id="1"), storage=None), hote="127.0.0.1", port=0)
    o.badges = {"moderator/1": "mod.png", "subscriber/3": "sub3.png", "premium/1": "prime.png", "vip/1": "vip.png",
                "bits/100": "bits.png", "broadcaster/1": "chaine.png"}
    return o


def test_seuls_les_badges_de_la_chaine():
    assert overlay().images_badges(["premium/1", "subscriber/3"]) == ["sub3.png"]


def test_ordre_de_twitch_et_trois_au_plus():
    o = overlay()
    assert o.images_badges(["broadcaster/1", "moderator/1", "vip/1", "subscriber/3"]) == ["chaine.png", "mod.png", "vip.png"]


def test_badge_inconnu_ou_pas_encore_charge():
    o = overlay()
    assert o.images_badges(["subscriber/24"]) == []
    o.badges = {}
    assert o.images_badges(["moderator/1"]) == []


def test_message_du_chat_porte_les_images():
    o = overlay()
    vus = []
    o.diffuser = lambda t, **m: vus.append((t, m))
    o.chat("m1", "42", "Moustik", "#ff4500", [{"t": "salut"}], badges=["moderator/1", "premium/1"])
    assert vus[0][0] == "chat" and vus[0][1]["badges"] == ["mod.png"]
