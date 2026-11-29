#!/bin/bash
# Lance le serveur de voix (Linux / WSL). Reste au premier plan ; journal : serveur.log à côté de ce script.
# Bot sur une autre machine : TTS_HOST=0.0.0.0 ./lancer.sh
cd "$(dirname "$0")" || exit 1
export PYTHONWARNINGS=ignore HF_HUB_DISABLE_PROGRESS_BARS=1
export TTS_HOST="${TTS_HOST:-127.0.0.1}" TTS_PORT="${TTS_PORT:-8179}" TTS_STEPS="${TTS_STEPS:-16}"
exec uv run python serveur_tts.py >> serveur.log 2>&1
