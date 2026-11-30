from types import SimpleNamespace as N

from dantek_bot_twitch.modules.commands import hors_chaine


def test_message_de_la_chaine():
    assert not hors_chaine(N(source_broadcaster=None, broadcaster=N(id="1")))


def test_message_venu_de_l_autre_chaine():
    assert hors_chaine(N(source_broadcaster=N(id="2", name="invite"), broadcaster=N(id="1")))


def test_chat_partage_message_ecrit_chez_nous():
    assert not hors_chaine(N(source_broadcaster=N(id="1"), broadcaster=N(id="1")))


def test_ancien_message_sans_champ():
    assert not hors_chaine(N(broadcaster=N(id="1")))
