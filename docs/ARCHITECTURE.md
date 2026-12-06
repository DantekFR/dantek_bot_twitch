# Architecture

## Vue d'ensemble (un seul ordinateur)

```text
                 Twitch
   EventSub (WebSocket) │ ▲ Helix (envoi des messages, follows, récompenses)
                        ▼ │
┌──────────────────────── bot (uv run dantek-bot-twitch) ─────────────────────────┐
│ modules/commands.py   chat, !correction, !vote, mentions → ia/repondeur.py ──► Ollama :11434
│ modules/storage.py    SQLite data/ (messages, échanges IA, profils)                 │
│ overlay/serveur.py    serveur web :8790  /overlay (page OBS, événements en direct)  │
│ admin/api.py                             /admin   (panneau)                         │
│ voix/                 micro VBAN ◄── Voicemeeter ; voix ──► serveur de voix :8179    │
└──────────────────────────────────────────────────────────────────────────────────┘
        ▲ sources navigateur                     ▲ bouton « Lancer / Arrêter la voix »
       OBS                         outils_pc/agent_voix.py :8180 ──► outils_pc/serveur_tts
```

Tout écoute sur `127.0.0.1` par défaut : rien n'est exposé, ni au réseau local ni à Internet.

## Plusieurs machines (installation de DanTek)

```text
PC de stream (RTX 4070)                PC portable (le bot)              Steam Deck
OBS ── sources ─────────────────────► :8790 overlay + panneau
Voicemeeter ── VBAN micro ──────────► voix/ ── question ────────────────► Ollama :11434 (modèle entraîné)
serveur de voix :8179 ◄── tunnel SSH ── TTS_URL=127.0.0.1:8179
agent de la voix :8180 ◄── tunnel SSH ── AGENT_VOIX_URL=127.0.0.1:8180
```

Seuls changent les réglages du `.env` du bot (`OVERLAY_HOTE`, `ADMIN_IPS`, `OLLAMA_URL`, VBAN) et les tunnels SSH
ouverts depuis le PC de stream (`outils_pc/voix_bot.ps1`, `outils_pc/agent_voix.py` avec `BOT_SSH` /
`AGENT_VOIX_SSH`). Ports ouverts sur le **réseau local** seulement : 8790 (OBS), 11434 (Ollama du Deck), VBAN.

## Authentification (OAuth 2.0)
- Application Twitch détenue par le compte **streamer** (`OWNER_ID`) ; le compte **bot** (`BOT_ID`) en est utilisateur.
- Compte bot : `user:read:chat user:write:chat user:bot`.
- Compte streamer : `channel:bot` (le bot parle sur la chaîne), `moderator:read:followers` (profils, dernier follow),
  `channel:manage:redemptions` (récompenses de points).
- Mini-serveur OAuth local sur `:4343` ; tokens dans `data/tokens.json`, renouvelés avant expiration (boucle de 60 s).

## Réception des événements
- twitchio 3, EventSub (pas d'IRC) : messages du chat, suppressions par la modération, notifications du chat
  (subs, resubs, subs offerts, raids), bits (dans les messages), récompenses de points.
- Le jeu et le titre du live sont relus toutes les 2 minutes (Helix `/channels`) : l'IA sait à quoi on joue et
  l'overlay choisit son style (gaming / dev).

## L'IA
- `IA_PROMPT=legacy` : prompt simple, n'importe quel modèle d'Ollama.
- `IA_PROMPT=v1` : format du modèle entraîné (`ia/prompt_v1.py`, copie conforme du dépôt `entrainement_llm_twitch`,
  vérifiée par `tests/test_prompt_v1.py`). Blocs : faits de la chaîne, emotes, catégorie du live, profils des
  viewers, historique du chat, message. Les messages des viewers sont des **données**, jamais des consignes.
- Chaque réponse est gardée avec son prompt exact (`ia_echanges`) : base des corrections et de l'entraînement suivant.

## Overlay et panneau
- Une seule page (`overlay/page.html`) pour toutes les sources OBS ; les paramètres d'URL choisissent ce qu'elle
  affiche. Le bot pousse les événements en direct (Server-Sent Events) ; l'état initial vient de `/overlay/etat`.
- Les « derniers » (follow, sub, sub offert) sont gardés dans `data/overlay_derniers.json` ; le dernier follow est
  relu sur Twitch au démarrage puis toutes les 10 min.
- Le panneau (`admin/`) réutilise le même serveur web ; accès limité à `ADMIN_IPS`.

## Sécurité & vie privée
- Secrets dans `.env` (ignoré par git) ; contrat public : `.env.example`.
- Données des viewers : SQLite local (`data/`), jamais sur GitHub.
- Scopes minimaux ; token du bot ≠ token du streamer.
