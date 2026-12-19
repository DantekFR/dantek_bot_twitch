"""Trois niveaux de Tekia (19/12) : oral > points > chat quand plusieurs questions attendent."""

import asyncio

from dantek_bot_twitch.ia.repondeur import PRIO_CHAT, PRIO_ORAL, PRIO_POINTS, Guichet


def test_ordre_de_passage():
    async def scenario():
        g, ordre = Guichet(), []

        async def question(nom, prio, duree=0.02):
            await g.entrer(prio)
            ordre.append(nom)
            await asyncio.sleep(duree)
            await g.sortir()

        premiere = asyncio.create_task(question("chat1", PRIO_CHAT, 0.1))
        await asyncio.sleep(0.01)                       # chat1 occupe le modèle
        taches = [asyncio.create_task(question("chat2", PRIO_CHAT)),
                  asyncio.create_task(question("points", PRIO_POINTS)),
                  asyncio.create_task(question("oral", PRIO_ORAL))]
        await asyncio.sleep(0.01)
        assert g.chat_en_file() == 2 and g.occupe()
        await asyncio.gather(premiere, *taches)
        assert not g.occupe()
        return ordre

    assert asyncio.run(scenario()) == ["chat1", "oral", "points", "chat2"]
