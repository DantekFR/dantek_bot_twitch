"""Anti-refollow : un viewer qui se désabonne puis se réabonne ne repasse ni dans l'alerte ni dans « dernier follow »."""

import asyncio
import time
from types import SimpleNamespace

from dantek_bot_twitch.modules.commands import ChatCommands
from dantek_bot_twitch.modules.storage import Database
from dantek_bot_twitch.overlay.serveur import nouveaux_follows


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def test_registre_follows(tmp_path):
    db = Database(tmp_path / "bot.db")
    assert db.follows_vus_vide()
    assert db.noter_follow_vu("111") is True      # premier follow : nouveau
    assert db.noter_follow_vu("111") is False     # refollow : déjà connu
    assert db.follow_deja_vu("111") and not db.follow_deja_vu("222")
    assert db.noter_follows_vus(["111", "222", "333"]) == 2
    assert not db.follows_vus_vide()


def test_rattrapage_ignore_refollow_et_follow_trop_recent(tmp_path):
    db = Database(tmp_path / "bot.db")
    db.noter_follows_vus(["1"])                   # Moustik : ancien follower qui refollow
    maintenant = 1_800_000_000
    twitch = [   # du plus récent au plus ancien, comme Helix
        {"user_id": "3", "user_name": "Pixel_Nomade", "followed_at": _iso(maintenant - 30)},    # laissé à l'événement
        {"user_id": "1", "user_name": "Moustik", "followed_at": _iso(maintenant - 400)},        # refollow
        {"user_id": "2", "user_name": "Kiwi_Rouge", "followed_at": _iso(maintenant - 900)},     # vrai nouveau
    ]
    assert [d["user_name"] for d in nouveaux_follows(db, twitch, maintenant)] == ["Kiwi_Rouge"]


class OverlayFactice:
    def __init__(self):
        self.alertes = []

    def alerte(self, genre, nom, **details):
        self.alertes.append((genre, nom))


def test_evenement_refollow_sans_alerte(tmp_path, monkeypatch):
    monkeypatch.setenv("OVERLAY_ALERTES", "1")
    overlay = OverlayFactice()
    bot = SimpleNamespace(storage=Database(tmp_path / "bot.db"), overlay=overlay)
    cmds = ChatCommands.__new__(ChatCommands)
    cmds.bot = bot
    payload = SimpleNamespace(user=SimpleNamespace(id="42", display_name="LaCanardeuse", name="lacanardeuse"))
    asyncio.run(ChatCommands.event_follow.callback(cmds, payload) if hasattr(ChatCommands.event_follow, "callback")
                else cmds.event_follow(payload))
    asyncio.run(ChatCommands.event_follow.callback(cmds, payload) if hasattr(ChatCommands.event_follow, "callback")
                else cmds.event_follow(payload))   # unfollow puis refollow : même identifiant
    assert overlay.alertes == [("follow", "LaCanardeuse")]
