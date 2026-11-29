"""Crée et fige une voix pour le bot, décrite par des attributs (voice design) : on ne clone la voix de personne.

Génère plusieurs essais, garde chacun en voix/essai_N.wav + voix/essai_N.pt ; on écoute, on choisit,
puis on copie l'essai retenu en voix/bot.pt (le serveur charge TTS_VOIX=bot).

  uv run python creer_voix.py --instruct "male, young adult, moderate pitch" --essais 3
"""

import argparse
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from omnivoice import OmniVoice

ICI = Path(__file__).parent
PHRASE = ("Salut à tous, je suis Dantekos, l'assistant de la chaîne. Posez-moi vos questions dans le chat, "
          "je fais de mon mieux pour vous répondre.")

p = argparse.ArgumentParser()
p.add_argument("--instruct", default="male, young adult, moderate pitch")
p.add_argument("--essais", type=int, default=3)
p.add_argument("--steps", type=int, default=32)
a = p.parse_args()

(ICI / "voix").mkdir(exist_ok=True)
model = OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map="cpu", dtype=torch.float32)
for i in range(1, a.essais + 1):
    torch.manual_seed(1000 + i)
    t = time.time()
    audio = np.asarray(model.generate(text=PHRASE, instruct=a.instruct, num_step=a.steps)[0], dtype=np.float32)
    wav = ICI / "voix" / f"essai_{i}.wav"
    sf.write(wav, audio, 24000, subtype="PCM_16")
    prompt = model.create_voice_clone_prompt(ref_audio=str(wav), ref_text=PHRASE)
    prompt.save(str(ICI / "voix" / f"essai_{i}.pt"))
    print(f"essai {i} : {len(audio) / 24000:.1f} s de voix en {time.time() - t:.0f} s -> {wav.name}")
