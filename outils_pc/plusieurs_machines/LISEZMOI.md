# Le bot sur plusieurs machines

Utile quand le PC de stream n'a plus de place pour l'IA (le jeu et OBS prennent la carte graphique). Chez DanTek :
le **bot sur un PC portable**, **Ollama sur un Steam Deck**, **OBS, Voicemeeter et la voix sur le PC de stream**.
Le code est le même que sur un seul ordinateur : seuls les réglages changent.

## Réglages
**`.env` de la machine du bot :**
```dotenv
OVERLAY_HOTE=0.0.0.0                      # OBS lit l'overlay depuis le PC de stream
ADMIN_IPS=127.0.0.1,::1,<IP du PC de stream>
OLLAMA_URL=http://<IP de la machine d'Ollama>:11434
VOIX_VBAN_SOURCE=<IP du PC de stream>     # micro envoyé par Voicemeeter
VOIX_VBAN_DEST=<IP du PC de stream>       # voix du bot renvoyée à Voicemeeter
TTS_URL=http://127.0.0.1:8179             # le tunnel SSH amène ici le serveur de voix du PC de stream
AGENT_VOIX_URL=http://127.0.0.1:8180      # idem pour le bouton de la voix
```

**Machine d'Ollama** : Ollama doit écouter sur le réseau local (`OLLAMA_HOST=0.0.0.0`).

**PC de stream** : sources OBS sur `http://<IP de la machine du bot>:8790/overlay?…` ; panneau sur
`http://<IP de la machine du bot>:8790/admin`.

> **Réseau local seulement.** Ne redirige jamais les ports 8790, 11434, 8179 ou 8180 sur ta box : ni l'overlay, ni le
> panneau, ni Ollama n'ont de mot de passe.

## Les tunnels SSH (voix et bouton)
Le serveur de voix et son agent restent sur `127.0.0.1` du PC de stream. Le PC de stream ouvre des tunnels SSH
**vers** la machine du bot (`ssh -R`), qui les voit alors sur son propre `127.0.0.1` :

1. Sur la machine du bot : un serveur SSH (Windows : *Fonctionnalités facultatives → Serveur OpenSSH*), connexion
   **par clé** (pas de mot de passe).
2. Sur le PC de stream, dans `~/.ssh/config` : un alias, par exemple `Host machine-bot` avec son `HostName`, `User`
   et `IdentityFile`.
3. Variables d'environnement du PC de stream : `BOT_SSH=machine-bot` (pour `voix_bot.ps1`) et
   `AGENT_VOIX_SSH=machine-bot` (pour `agent_voix.py`).

## Piloter le bot à distance (`bot_distant.ps1`)
Lancer, arrêter, relancer le bot sur une machine Windows distante, voir son état et son journal, depuis le PC de stream.

1. Sur la machine du bot : une **tâche planifiée** (ex. `DantekBot`) qui lance `uv run dantek-bot-twitch` dans le
   dossier du dépôt, avec la sortie redirigée vers un journal (ex. `C:\Users\<toi>\dev\logs\bot.log`), et qui tourne
   même sans session ouverte.
2. Sur le PC de stream : `BOT_SSH`, `BOT_HOTE` (IP de la machine du bot), `BOT_JOURNAL` (chemin du journal sur
   cette machine), et si besoin `OLLAMA_HOTE` et `BOT_TACHE`.
3. `bot_distant.ps1` (lance), `-Arreter`, `-Relancer`, `-Etat`, `-Journal`.

Mettre le code à jour sur la machine du bot : `git pull` dans son dossier (vérifier d'abord `git status`), puis
`bot_distant.ps1 -Relancer` si du Python a changé. La page de l'overlay est servie à chaque chargement : pour elle,
il suffit d'actualiser le cache des sources dans OBS.
