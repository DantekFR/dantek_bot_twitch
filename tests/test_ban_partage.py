import asyncio
from types import SimpleNamespace as N

from dantek_bot_twitch.modules import ban_partage as bp

OWNER, BOT = "1", "99"


def ban(uid="50", nom="spam_bot_123", source_id="2", source="Partenaire", action="shared_chat_ban", raison="spam"):
    return N(action=action, source_broadcaster=N(id=source_id, name=source.lower(), display_name=source),
             shared_chat_ban=N(user=N(id=uid, name=nom, display_name=nom), reason=raison))


def jamais(uid):
    return False


def test_autre_action_ignoree():
    assert bp.decision(ban(action="shared_chat_timeout"), OWNER, BOT, jamais) is None
    assert bp.decision(ban(action="ban"), OWNER, BOT, jamais) is None


def test_inconnu_banni_chez_le_partenaire():
    quoi, infos = bp.decision(ban(), OWNER, BOT, jamais)
    assert quoi == "bannir" and infos["user_id"] == "50" and infos["source"] == "Partenaire"


def test_viewer_connu_pas_banni():
    assert bp.decision(ban(), OWNER, BOT, lambda uid: True)[0] == "connu"


def test_jamais_dantek_ni_le_bot():
    assert bp.decision(ban(uid=OWNER), OWNER, BOT, jamais)[0] == "ignore"
    assert bp.decision(ban(uid=BOT), OWNER, BOT, jamais)[0] == "ignore"


def test_ban_venu_de_la_chaine_elle_meme_ignore():
    assert bp.decision(ban(source_id=OWNER), OWNER, BOT, jamais)[0] == "ignore"


def test_raison():
    assert bp.raison_ban({"source": "Partenaire", "raison": "spam"}).startswith("Banni chez Partenaire")


def test_lien_garde_les_anciens_scopes():
    lien = bp.lien_autorisation()
    for s in bp.SCOPES_EXISTANTS + bp.SCOPES:
        assert s in lien


class FauxBot:
    def __init__(self, connu=False, echec=False):
        self.config = N(owner_id=OWNER, bot_id=BOT)
        self.bot_id = BOT
        self.bans, self.diffuse = [], []
        self.storage = N(last_seen_before=lambda uid, ts: 123 if connu else None, follow_deja_vu=lambda uid: False)
        self.overlay = N(diffuser=lambda t, **k: self.diffuse.append((t, k)))
        bot = self

        class Chaine:
            async def ban_user(self, *, moderator, user, reason):
                if echec:
                    raise RuntimeError("401 missing scope")
                bot.bans.append((moderator, user, reason))

        self._chaine = Chaine()

    def create_partialuser(self, uid):
        assert uid == OWNER
        return self._chaine


def test_traiter_banne_et_signale():
    bot = FauxBot()
    assert asyncio.run(bp.traiter(bot, ban())) == "banni"
    assert bot.bans and bot.bans[0][:2] == (OWNER, "50")
    assert bot.diffuse == [("ban_partage", {"statut": "banni", "nom": "spam_bot_123", "source": "Partenaire"})]


def test_traiter_viewer_connu_signale_sans_bannir():
    bot = FauxBot(connu=True)
    assert asyncio.run(bp.traiter(bot, ban())) == "connu"
    assert not bot.bans and bot.diffuse[0][1]["statut"] == "connu"


def test_traiter_echec_sans_planter():
    bot = FauxBot(echec=True)
    assert asyncio.run(bp.traiter(bot, ban())) == "echec"


def test_desactivable(monkeypatch):
    monkeypatch.setenv("BAN_PARTAGE", "0")
    bot = FauxBot()
    assert asyncio.run(bp.traiter(bot, ban())) is None and not bot.bans


def test_erreurs_du_multi_subscribe():
    assert bp.erreurs(N(errors=[N(error="403 missing scope")])) == ["403 missing scope"]
    assert bp.erreurs(N(errors=[])) == [] and bp.erreurs(None) == []
    assert bp.erreurs(N(errors=[N(error=N(status=409))])) == []
    assert bp.erreurs(N(errors=[N(error="Conflict: subscription already exists")])) == []
