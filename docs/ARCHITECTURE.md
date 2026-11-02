# Architecture

## Schéma
Viewers → Twitch Chat → EventSub (WebSocket) → AutoBot (Steam Deck)
AutoBot → Helix Send Chat Message → Twitch Chat
AutoBot → mini-serveur OAuth local (:4343) → navigateurs (autorisations)
AutoBot → modules : commands / ai_responder (Ollama local) / storage
AutoBot → SQLite + tokens.json (data/, jamais committé)
AutoBot → Helix /channels toutes les 5 min (jeu et titre du live → channel_facts)

## Authentification (OAuth 2.0)
- App détenue par le compte streamer (OWNER_ID)
- Le compte bot (BOT_ID) autorise : user:read:chat user:write:chat user:bot
- Le streamer autorise : channel:bot → déclenche ChatMessageSubscription
- Tokens persistés dans data/tokens.json (auth/token_store.py)
- Boucle de refresh proactive (60 s) : refresh si moins de 10 min restantes
- Helix 401 à l'envoi → refresh immédiat du token bot

## Réception du chat
- twitchio 3 : EventSub Chat (pas d'IRC)
- event_message (ChatMessage) dans ChatCommands (modules/commands.py)
- Commandes : prefix "!", routage via commands.Component

## Hébergement & dev
- Steam Deck (SteamOS immuable) : uv en user-space, CPython managé par uv
- Dev : VS Code Remote-SSH ; tunnel du port 4343 (ssh -L 4343:localhost:4343)
- Lancement : ./scripts/start.sh ou uv run dantek-bot-twitch (service systemd à venir)

## Sécurité & privacy
- Secrets dans .env (gitignoré) ; contrat public = .env.example
- Données viewers : SQLite local uniquement (data/), jamais sur GitHub
- Scopes minimaux ; token bot ≠ token streamer
