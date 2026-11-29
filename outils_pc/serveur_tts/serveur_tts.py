"""Serveur TTS OmniVoice pour Dantekos_Bot.

  POST /tts  {"text": "..."}  ->  audio/wav (24 kHz mono, 16 bits)
  GET  /     -> état (voix chargée, réglages)

La voix du bot est figée dans voix/<nom>.pt (créée par creer_voix.py : voix décrite, pas clonée sur quelqu'un).
Réglages par variables d'environnement :
  TTS_PORT=8179  TTS_HOST=127.0.0.1 (0.0.0.0 si le bot est sur une autre machine)  TTS_VOIX=bot  TTS_STEPS=16 (32 = qualité max, plus lent)  TTS_THREADS=4
"""

import asyncio
import io
import logging
import os
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from aiohttp import web

ICI = Path(__file__).parent
logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(message)s")
LOG = logging.getLogger("tts")

STEPS = int(os.getenv("TTS_STEPS", "16"))
# TTS_DEVICE=cuda : GPU (Nvidia, ou AMD via ROCm : sur le Steam Deck, HSA_OVERRIDE_GFX_VERSION=10.3.0)
DEVICE = os.getenv("TTS_DEVICE", "cuda:0" if torch.cuda.is_available() else "cpu")
torch.set_num_threads(int(os.getenv("TTS_THREADS", str(os.cpu_count() or 4))))


def charger():
    from omnivoice import OmniVoice, VoiceClonePrompt

    t = time.time()
    model = OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map=DEVICE,
                                      dtype=torch.float16 if DEVICE.startswith("cuda") else torch.float32)
    voix = ICI / "voix" / f"{os.getenv('TTS_VOIX', 'bot')}.pt"
    prompt = VoiceClonePrompt.load(str(voix)) if voix.exists() else None
    LOG.info("OmniVoice chargé en %.0f s sur %s, voix %s, %d pas, %d threads", time.time() - t, DEVICE,
             voix.name if prompt else "AUCUNE (voix automatique)", STEPS, torch.get_num_threads())
    if DEVICE.startswith("cuda"):  # 1re génération à part : compilation des noyaux GPU
        model.generate(text="Bonjour.", num_step=4, **({"voice_clone_prompt": prompt} if prompt else {}))
        LOG.info("Préchauffage GPU fait, mémoire %.2f Gio", torch.cuda.max_memory_allocated() / 2**30)
    return model, prompt


MODEL, PROMPT = charger()
VERROU = asyncio.Lock()  # un seul calcul à la fois (processeur)


def synthese(texte: str) -> bytes:
    kw = {"text": texte, "num_step": STEPS}
    if PROMPT is not None:
        kw["voice_clone_prompt"] = PROMPT
    with torch.inference_mode():
        audio = MODEL.generate(**kw)[0]
    buf = io.BytesIO()
    sf.write(buf, np.asarray(audio, dtype=np.float32), 24000, format="WAV", subtype="PCM_16")
    return buf.getvalue()


async def tts(request: web.Request) -> web.Response:
    data = await request.json()
    texte = " ".join(str(data.get("text", "")).split())[:500]
    if not texte:
        return web.Response(status=400, text="text vide")
    async with VERROU:
        t = time.time()
        wav = await asyncio.to_thread(synthese, texte)
        dt = time.time() - t
    duree = (len(wav) - 44) / 2 / 24000
    LOG.info("%.1f s de voix en %.1f s (x%.2f temps réel) : %s", duree, dt, duree / dt if dt else 0, texte[:80])
    return web.Response(body=wav, content_type="audio/wav", headers={"X-Synthese-Secondes": f"{dt:.2f}"})


async def etat(_request):
    return web.json_response({"voix": PROMPT is not None, "steps": STEPS, "threads": torch.get_num_threads()})


app = web.Application()
app.add_routes([web.post("/tts", tts), web.get("/", etat)])

if __name__ == "__main__":
    web.run_app(app, host=os.getenv("TTS_HOST", "127.0.0.1"), port=int(os.getenv("TTS_PORT", "8179")))
