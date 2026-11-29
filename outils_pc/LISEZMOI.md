# Outils à côté du bot

| Fichier | Rôle |
| --- | --- |
| `serveur_tts/` | **Serveur de voix** (OmniVoice) : `POST /tts {"text"}` → WAV. Le bot l'appelle sur `TTS_URL`. |
| `agent_voix.py` | **Bouton « Lancer / Arrêter la voix »** du panneau : démarre ou arrête le serveur de voix. |
| `voix_bot.ps1` | Windows : lance / arrête le serveur de voix dans WSL (et le tunnel SSH si le bot est ailleurs). |
| `resumes_viewers.py` | Fin de live : résumés des viewers par un modèle local (environnement du dépôt d'entraînement). |
| `plusieurs_machines/` | Bot sur une autre machine que le PC de stream : [LISEZMOI](plusieurs_machines/LISEZMOI.md). |

## Le serveur de voix (`serveur_tts/`)
Linux ou WSL (Windows), Python 3.12 géré par uv. Une carte Nvidia est conseillée (~1 s par phrase sur une
RTX 4070, ~2 Go de mémoire vidéo) ; sans carte, il marche au processeur, plus lentement.

```bash
cd outils_pc/serveur_tts
uv sync                                   # télécharge PyTorch (CUDA 13) et OmniVoice : plusieurs Go
uv run python creer_voix.py --instruct "male, young adult, moderate pitch" --essais 3
# écoute voix/essai_1.wav, essai_2.wav… puis garde celle qui te plaît :
cp voix/essai_2.pt voix/bot.pt
./lancer.sh                               # écoute sur 127.0.0.1:8179 (journal : serveur.log)
```

- La voix est **décrite** (âge, timbre, hauteur), **pas clonée** sur quelqu'un.
- Réglages : `TTS_HOST` (127.0.0.1 ; 0.0.0.0 si le bot est sur une autre machine du réseau local),
  `TTS_PORT=8179`, `TTS_STEPS` (16 ; 32 = meilleure qualité, plus lent), `TTS_VOIX=bot`, `TTS_DEVICE`.
- Dans le `.env` du bot : `VOIX_TTS=http` et `TTS_URL=http://127.0.0.1:8179`.
- Test : `curl -s -X POST http://127.0.0.1:8179/tts -H "Content-Type: application/json" -d '{"text":"Salut le chat"}' -o test.wav`
- Sous Windows : `powershell -ExecutionPolicy Bypass -File outils_pc\voix_bot.ps1` (le lance dans WSL),
  `-Arreter`, `-Etat`, `-Test "une phrase"`. Si le script n'est pas lancé depuis `\\wsl$\…`, indiquer le dossier :
  `$env:SERVEUR_TTS_WSL = "/home/<toi>/dantek_bot_twitch/outils_pc/serveur_tts"`.

## Le bouton de la voix (`agent_voix.py`)
Petit programme qui écoute sur `127.0.0.1:8180` (jamais sur le réseau) et lance / arrête le serveur de voix quand
on clique sur le bouton du panneau.

- **Windows** : `pythonw outils_pc\agent_voix.py` (sans fenêtre). Pour qu'il démarre avec Windows : un raccourci
  vers cette commande dans le dossier Démarrage (`shell:startup`). Il ne lance pas la voix tout seul : il attend le bouton.
- **Linux** : `python3 outils_pc/agent_voix.py &`.
- Commandes personnalisées : `AGENT_VOIX_LANCER` et `AGENT_VOIX_ARRETER` (par défaut `voix_bot.ps1` sous Windows,
  `serveur_tts/lancer.sh` sous Linux). Journal : `agent_voix.log`.
- Bot sur une autre machine : `AGENT_VOIX_SSH=<hôte SSH du bot>` (tunnel `ssh -R 8180`).
