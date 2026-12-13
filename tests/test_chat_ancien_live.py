"""Panneau CHAT : une page rechargée ne retrouve pas les messages d'un ancien live (08/12 au soir)."""
from datetime import datetime, timezone
from types import SimpleNamespace

from dantek_bot_twitch.overlay.serveur import Overlay


def _overlay(debut=None):
    bot = SimpleNamespace(live=SimpleNamespace(started_at=debut))
    o = Overlay.__new__(Overlay)
    from collections import deque
    o.bot = bot
    o._chat = deque(maxlen=30)
    return o


def test_messages_du_live_du_matin_ecartes():
    soir = datetime(2026, 12, 8, 20, 4, tzinfo=timezone.utc).timestamp()
    o = _overlay(datetime(2026, 12, 8, 20, 4, tzinfo=timezone.utc))
    o._chat.append({"id": "matin", "recu": soir - 7 * 3600})       # !raid du live du matin
    o._chat.append({"id": "avant", "recu": soir - 5 * 60})         # juste avant le lancement
    o._chat.append({"id": "soir", "recu": soir + 30 * 60})
    assert [m["id"] for m in o.chat_recent(soir + 40 * 60)] == ["avant", "soir"]


def test_long_live_garde_tout_le_live():
    debut = datetime(2026, 12, 8, 20, 0, tzinfo=timezone.utc)
    o = _overlay(debut)
    o._chat.append({"id": "debut", "recu": debut.timestamp() + 60})
    assert [m["id"] for m in o.chat_recent(debut.timestamp() + 4 * 3600)] == ["debut"]


def test_hors_live_trois_heures():
    o = _overlay(None)
    o._chat.append({"id": "vieux", "recu": 1000.0})
    o._chat.append({"id": "recent", "recu": 1000.0 + 4 * 3600})
    assert [m["id"] for m in o.chat_recent(1000.0 + 5 * 3600)] == ["recent"]
