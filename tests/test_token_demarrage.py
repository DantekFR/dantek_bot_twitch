"""Jeton streamer expiré au démarrage : rafraîchi avant les modules (récompenses de points en 401 le 11/12)."""

import time

import pytest

import dantek_bot_twitch.bot as module_bot
from dantek_bot_twitch.bot import Bot


class FauxStore:
    def __init__(self, entrees):
        self.entrees = entrees

    def get(self, role):
        return self.entrees.get(role)

    def set_token(self, role, access_token, refresh_token, expires_in, scopes, user_id):
        self.entrees[role] = {"access_token": access_token, "refresh_token": refresh_token,
                              "expires_at": int(time.time()) + int(expires_in or 0)}


def faux_bot(entrees):
    b = object.__new__(Bot)
    b.token_store = FauxStore(entrees)
    b._oauth_required = set()
    b._token_fail_cooldown = {}
    b.rafraichis = []

    async def do_refresh(role, entry, source):
        b.rafraichis.append(role)

    async def inject(role, a, r):
        return True

    b._do_refresh = do_refresh
    b._inject = inject
    return b


@pytest.mark.asyncio
async def test_jeton_expire_rafraichi(monkeypatch):
    async def validate(token):
        return "invalid", None
    monkeypatch.setattr(module_bot, "validate_twitch_token", validate)
    b = faux_bot({"streamer": {"access_token": "a", "refresh_token": "r", "expires_at": int(time.time()) - 60}})
    await b._verifier_token("streamer")
    assert b.rafraichis == ["streamer"]


@pytest.mark.asyncio
async def test_jeton_valide_pas_de_refresh(monkeypatch):
    async def validate(token):
        raise AssertionError("pas de validate si le jeton a encore plus de 10 min")
    monkeypatch.setattr(module_bot, "validate_twitch_token", validate)
    b = faux_bot({"streamer": {"access_token": "a", "refresh_token": "r", "expires_at": int(time.time()) + 3600}})
    await b._verifier_token("streamer")
    assert b.rafraichis == []


@pytest.mark.asyncio
async def test_jeton_encore_valide_chez_twitch(monkeypatch):
    async def validate(token):
        return "valid", {"expires_in": 5000}
    monkeypatch.setattr(module_bot, "validate_twitch_token", validate)
    b = faux_bot({"streamer": {"access_token": "a", "refresh_token": "r", "expires_at": int(time.time()) + 100}})
    await b._verifier_token("streamer")
    assert b.rafraichis == []
    assert b.token_store.get("streamer")["expires_at"] > time.time() + 4000
