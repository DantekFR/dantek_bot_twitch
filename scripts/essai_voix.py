"""Essayer une demande orale sans Twitch ni micro : WAV -> STT -> IA (prompt v1) -> TTS, avec les temps.

Usage :
  uv run python scripts/essai_voix.py prise.wav                    # STT de .env (VOIX_STT), sans TTS
  uv run python scripts/essai_voix.py --stt gemma prise.wav
  uv run python scripts/essai_voix.py --stt whisper --stt gemma *.wav   # compare les deux sur les mêmes prises
"""

import argparse
import asyncio
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from dotenv import load_dotenv

from dantek_bot_twitch.config import ROOT
from dantek_bot_twitch.ia.chaine import LiveContext, load_chaine
from dantek_bot_twitch.ia.repondeur import RepondeurV1
from dantek_bot_twitch.ia.tokens import load_counter
from dantek_bot_twitch.modules.storage import Database
from dantek_bot_twitch.voix.audio import from_wav, resample, to_mono, to_wav
from dantek_bot_twitch.voix.oral import ConfigVoix, Oral


async def main():
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("wav", nargs="+")
    p.add_argument("--stt", action="append", choices=["whisper", "gemma"])
    p.add_argument("--modele", default=os.getenv("OLLAMA_MODEL", "dantek-3b-v0"))
    a = p.parse_args()
    ollama = os.getenv("OLLAMA_URL", "http://192.168.1.38:11434")
    count, _ = load_counter(ROOT / "data")
    chaine = load_chaine(ROOT / "config" / "chaine.toml")
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(Path(tmp) / "essai.db")
        bot = SimpleNamespace(storage=db, live=LiveContext(), token_store=SimpleNamespace(get=lambda r: {}),
                              config=SimpleNamespace(owner_id="0", twitch_client_id="", bot_id="0", ollama_url=ollama))
        bot.repondeur = RepondeurV1(bot, chaine, count, url=ollama, model=a.modele)
        for kind in a.stt or [os.getenv("VOIX_STT", "whisper")]:
            cfg = ConfigVoix.depuis_env()
            cfg.stt, cfg.chat = kind, False
            oral = Oral(bot, cfg)
            print(f"===== STT {kind} -> {a.modele}")
            for f in a.wav:
                pcm, rate, ch = from_wav(Path(f).read_bytes())
                wav = to_wav(resample(to_mono(pcm, ch), rate, 16000), 16000)
                m = await oral.echange(wav, len(pcm) / 2 / ch / rate)
                print(f"{Path(f).name} ({m.get('duree_s', 0)} s) STT {m.get('stt_s')} s, IA {m.get('ia_s')} s"
                      f"{', TTS %s s' % m['tts_s'] if m.get('tts_s') else ''}\n  entendu : {m.get('texte')}\n  réponse : {m.get('reponse')}")
        db.close()


if __name__ == "__main__":
    asyncio.run(main())
