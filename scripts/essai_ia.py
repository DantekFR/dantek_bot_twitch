"""Essayer l'IA au format prompt v1 sans Twitch : construit le prompt comme le bot et interroge Ollama.

Usage :
  uv run python scripts/essai_ia.py "@Dantekos_Bot c'est quoi le prochain jeu ?"
  uv run python scripts/essai_ia.py --auteur Moustik --live "The Forest" --titre "Finale" "message"
  uv run python scripts/essai_ia.py --montrer "message"      # affiche aussi le prompt envoyé
Lit .env (OLLAMA_URL, OLLAMA_MODEL, IA_TEMPERATURE) et config/chaine.toml ; base de test en mémoire (pas la vraie).
"""

import argparse
import asyncio
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv

from dantek_bot_twitch.config import ROOT
from dantek_bot_twitch.ia.chaine import LiveContext, check_limits, load_chaine
from dantek_bot_twitch.ia.repondeur import Auteur, RepondeurV1
from dantek_bot_twitch.ia.tokens import load_counter
from dantek_bot_twitch.modules.storage import Database


async def main():
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("message")
    p.add_argument("--auteur", default="Moustik")
    p.add_argument("--streamer", action="store_true", help="le message vient du streamer")
    p.add_argument("--live", metavar="CATEGORIE", help="simule un live en cours dans cette catégorie")
    p.add_argument("--titre", default="")
    p.add_argument("--modele", default=os.getenv("OLLAMA_MODEL", "dantek-3b-v0"))
    p.add_argument("--montrer", action="store_true")
    a = p.parse_args()

    count, exact = load_counter(ROOT / "data")
    chaine = load_chaine(Path(os.getenv("CHAINE_CONFIG", ROOT / "config" / "chaine.toml")))
    for w in check_limits(chaine, count):
        print("ATTENTION", w)
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "essai.db")
        live = LiveContext()
        if a.live:
            live = LiveContext(started_at=datetime.now(timezone.utc) - timedelta(minutes=45), title=a.titre, category=a.live)
        bot = SimpleNamespace(storage=db, live=live, token_store=SimpleNamespace(get=lambda r: {}),
                              config=SimpleNamespace(owner_id="0", twitch_client_id="", bot_id="0"))
        r = RepondeurV1(bot, chaine, count, url=os.getenv("OLLAMA_URL", "http://192.168.1.38:11434"), model=a.modele,
                        temperature=float(os.getenv("IA_TEMPERATURE", "0")))
        roles = {"broadcaster"} if a.streamer else set()
        msgs = r.messages(await r.build_inputs(Auteur("1", a.auteur, roles), a.message, "0"))
        if a.montrer:
            for m in msgs:
                print(f"----- {m['role']}\n{m['content']}")
            print(f"----- tokens (≈ sans le template) : {sum(count(m['content']) for m in msgs)} ({'exact' if exact else 'estimé'})")
        print(await r.ask(msgs))
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
