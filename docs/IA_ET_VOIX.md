# IA du modèle entraîné (prompt v1) et voix

## Activer l'IA entraînée

Dans `.env` :

```
IA_PROMPT=v1                         # legacy = ancien prompt (par défaut)
OLLAMA_URL=http://192.168.1.38:11434 # Ollama du Steam Deck
OLLAMA_MODEL=dantek-3b-v0            # modèle entraîné (ou le gagnant de la finale)
IA_TEMPERATURE=0                     # comme à l'éval
```

- Le prompt est construit par `ia/prompt_v1.py`, **copie conforme** de `entrainement_llm_twitch/scripts/prompt_format.py`.
  `tests/test_prompt_v1.py` vérifie qu'il produit exactement les mêmes messages que le dépôt d'entraînement
  (fixtures générées côté entraînement). Tout changement de format = prompt v2 côté entraînement, puis nouvelle copie.
- `config/chaine.toml` : faits, emotes (code = sens) et fiches de catégories. Ce qui n'y est pas, l'IA doit dire
  qu'elle ne sait pas. Au démarrage, le bot vérifie les plafonds (faits 600 tokens, emotes 300) et signale les emotes
  de la chaîne qui n'ont pas de sens.
- Profils : il faut le scope **`moderator:read:followers`** sur le token streamer (date de follow). OAuth streamer :
  `http://localhost:4343/oauth?scopes=channel:bot%20moderator:read:followers&force_verify=true`
  Sans lui, les profils restent vides (le bot le signale une fois dans le journal).
- Le streamer et les non-followers n'ont pas de profil (comme dans le dataset). Résumés des viewers : à venir
  (« (aucun souvenir) » en attendant).
- Tester sans Twitch : `uv run python scripts/essai_ia.py --montrer "@Dantekos_Bot salut"`.

## Demandes orales du streamer

```
VOIX=1
VOIX_STT=whisper                      # ou gemma (audio natif de Gemma 4 E4B)
WHISPER_URL=http://192.168.1.38:8178  # whisper-server sur le Deck (service systemd « whisper »)
VOIX_GEMMA_MODEL=hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M
VOIX_MODE=appui                       # appui : bouton macro Voicemeeter qui active le flux VBAN ; continu : seuil
VOIX_VBAN_ENTREE=BotMic               # flux VBAN du micro envoyé par Voicemeeter (PC fixe)
VOIX_VBAN_SOURCE=<IP du PC fixe>
VOIX_TTS=aucun                        # http quand le serveur OmniVoice tournera (TTS_URL=…)
VOIX_VBAN_SORTIE=BotVoix              # voix du bot renvoyée vers Voicemeeter (puis OBS)
VOIX_VBAN_DEST=<IP du PC fixe>
VOIX_CHAT=1                           # la réponse est aussi écrite dans le chat
```

Chaîne : micro (Voicemeeter, VBAN) → prise → STT → IA (même prompt v1, le streamer « mentionne » le bot) → chat et
TTS → VBAN → Voicemeeter → OBS. Chaque échange est chronométré dans le journal (STT, IA, TTS, total avant la voix).

- Tester sans micro : `uv run python scripts/essai_voix.py --stt whisper --stt gemma prise1.wav prise2.wav`.
- Pas encore fait : serveur OmniVoice (`POST /tts {"text"}` → WAV), bloc oral dédié (prompt v2), TTS des bits.

## Mesures du 27/11 (Deck, extraits réels de 3-4 s)

| Étape | Temps |
| --- | --- |
| Whisper large-v3-turbo (Vulkan) | 2,7-3,7 s |
| Gemma 4 E4B, transcription | 2,5 s (13 s quand il doit être rechargé) |
| 3B entraîné, réponse (prompt ~400 tokens) | 4,4-5,4 s (23 s quand il doit être rechargé) |

Avec Whisper sur le GPU, le 3B et Gemma ne restent pas chargés ensemble dans les 9 Gio : Ollama recharge.
Pistes : un seul modèle de langage à la fois, réserve UMA à 4 Go dans le BIOS du Deck, réponses plus courtes.
