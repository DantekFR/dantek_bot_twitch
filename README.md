# dantek_bot_twitch

Le bot Twitch de la chaîne **[DanTek](https://twitch.tv/dantekfr)**, codé en live. Une IA **locale**
(Ollama, rien dans le cloud) qui répond au chat et apprend des corrections des viewers, un **overlay OBS servi par le
bot** (alertes, chat, derniers events, fenêtre « Dantekos parle »), un **panneau de gestion** dans le navigateur et,
en option, une **voix de synthèse**.

> **Branches**
> - **`tout-en-un`** (celle-ci, à utiliser) : tout tourne sur **un seul ordinateur**. C'est aussi le code du bot de la
>   chaîne : chez DanTek, il est réparti sur trois machines par de simples réglages (voir plus bas).
> - **`main`** : la version d'origine, pensée pour tourner sur un **Steam Deck** (octobre-novembre 2026), gardée telle quelle.
>
> Le dépôt d'entraînement du modèle : [entrainement_llm_twitch](https://github.com/DantekFR/entrainement_llm_twitch).

---

## Ce que fait le bot

| Fonction | En bref |
| --- | --- |
| **IA dans le chat** | `@Dantekos_Bot ta question` → réponse courte, par un modèle Ollama local. Elle ne connaît que ce qui est écrit dans `config/chaine.toml` et dit « je ne sais pas » plutôt que d'inventer. |
| **Corrections du chat** | `!correction <bonne réponse>` (en « Répondre » au message du bot). Les échanges servent à entraîner la version suivante du modèle. |
| **Overlay OBS** | Une page web servie par le bot, en source navigateur : alertes maison (follow, sub, bits, raid, subs offerts), chat, derniers follow / sub / sub offert, fenêtre « Dantekos parle », sondages en direct, top 3. Deux styles : **gaming** (or) et **dev** (bleu), choisis selon la catégorie du live. |
| **Panneau de gestion** | `http://127.0.0.1:8790/admin` : état, essais d'alertes avec aperçu, faire parler le bot, classement, récompenses, commandes des viewers, journal. |
| **Récompenses de points** | « Pose une question à Dantekos (vocal) », « Dantekos lit ton message », « Crée ta commande texte (7 jours) ». |
| **Voix (option)** | Le streamer parle au bot au micro, le bot répond avec une voix de synthèse (OmniVoice, voix inventée : on ne clone personne). |
| **Mémoire** | SQLite local : messages, échanges avec l'IA, profils des viewers. **Ne quitte jamais ton ordinateur.** |

---

## Installation sur un seul ordinateur

### Ce qu'il faut
- **Windows, Linux ou macOS**, [uv](https://docs.astral.sh/uv/) (il installe Python 3.13 tout seul), [Ollama](https://ollama.com), [OBS](https://obsproject.com).
- **Deux comptes Twitch** : la chaîne (streamer) et le bot (un compte à part, ex. `tonpseudo_bot`).
- Un modèle qui tient dans ta mémoire : 8 Go de RAM/VRAM pour un modèle de 3-4 milliards de paramètres, 12 Go et plus pour 8-9 milliards.
- Pour la voix (option) : une carte Nvidia conseillée (ça marche aussi au processeur, plus lentement) et
  [Voicemeeter](https://vb-audio.com/Voicemeeter/) sous Windows pour le micro.

### 1. Le code
```bash
git clone -b tout-en-un https://github.com/DantekFR/dantek_bot_twitch.git
cd dantek_bot_twitch
uv sync
cp .env.example .env        # Windows : copy .env.example .env
```

### 2. L'application Twitch
1. Sur https://dev.twitch.tv/console, **connecté avec le compte du streamer** : *Enregistrer votre application*.
2. URL de redirection OAuth : `http://localhost:4343/oauth/callback` ; catégorie : *Chat Bot* ; client : *Confidentiel*.
3. Dans `.env` : `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET` (le secret ne s'affiche qu'une fois : ne le montre jamais en live).
4. `BOT_ID` et `OWNER_ID` : les identifiants **numériques** des deux comptes (par exemple avec la
   [Twitch CLI](https://dev.twitch.tv/docs/cli/) : `twitch api get users -q login=tonpseudo`).

> L'application doit appartenir au **streamer** : une application créée par le compte bot ne peut pas recevoir
> l'autorisation `channel:bot` de la chaîne.

### 3. L'IA
```bash
ollama pull qwen3.5:9b      # ou un modèle plus petit si ta machine est juste
```
Dans `.env` : `OLLAMA_MODEL` = le modèle choisi, `IA_PROMPT=legacy` (marche avec n'importe quel modèle).
`IA_PROMPT=v1` est le format du modèle **entraîné** pour la chaîne (voir [Le modèle entraîné](#le-modèle-entraîné)).

### 4. Ta chaîne
Le fichier `config/chaine.toml` contient **les faits et les emotes de la chaîne de DanTek** : c'est un exemple à
remplacer par les tiens (nom du bot, programme, réseaux, emotes de la chaîne et leur sens). Ce qui n'y est pas, le
bot répondra qu'il ne sait pas : c'est voulu.

### 5. Lancer le bot
```bash
uv run dantek-bot-twitch
```
Au premier lancement, il demande deux autorisations (ouvre les liens affichés, ou ceux-ci) :
- **Compte bot**, dans une **fenêtre privée** connectée au compte bot :
  `http://localhost:4343/oauth?scopes=user:read:chat%20user:write:chat%20user:bot&force_verify=true`
- **Compte streamer**, dans une fenêtre normale :
  `http://localhost:4343/oauth?scopes=channel:bot%20moderator:read:followers%20channel:manage:redemptions&force_verify=true`

Les tokens sont gardés dans `data/tokens.json` (secret, ignoré par git) et renouvelés tout seuls.
Le bot est prêt quand le journal affiche `[OK] AutoBot prêt.` ; essaie `@<nom du bot> salut` dans ton chat.

### 6. OBS
Ajoute des **sources navigateur** (cocher *Actualiser le navigateur quand la scène devient active* n'est pas utile) :

| Source | URL | Taille |
| --- | --- | --- |
| Alertes + fenêtre du bot + top 3 (toutes les scènes) | `http://127.0.0.1:8790/overlay?univers=auto` | 1920×1080 |
| Scène de discussion : chat permanent + derniers events | `http://127.0.0.1:8790/overlay?univers=auto&elements=chat,derniers` | 1920×1080 |
| Chat sans fond (10 s par message) | `http://127.0.0.1:8790/overlay?univers=auto&elements=chat&chat=ephemere&seul=1` | 340×460 |
| Derniers follow / sub / sub offert | `http://127.0.0.1:8790/overlay?univers=auto&elements=derniers&seul=1` | 440×150 |

`univers=auto` : style **dev** pour les catégories de `OVERLAY_CATEGORIES_DEV` (par défaut *Software and Game
Development* et *Science & Technology*), **gaming** sinon (`univers=gaming` ou `univers=dev` pour forcer).
Pour placer les sources : ajoute `&demo=anime` (tout le catalogue en boucle) ou `&demo=discussion`.
Après une mise à jour du bot : clic droit sur la source → *Propriétés* → *Actualiser le cache de la page*.

### 7. Le panneau
`http://127.0.0.1:8790/admin` : par défaut, les essais d'alertes ne passent que dans l'aperçu du panneau ;
« Essais aussi sur le stream » les envoie dans OBS. Rien n'est écrit dans le chat.

---

## Dans le chat

| Commande | Qui | Effet |
| --- | --- | --- |
| `@<bot> …` | tout le monde | question à l'IA |
| `!correction <bonne réponse>` (ou `!corrige`) | streamer, modos, VIP, la personne qui a reçu la réponse | corrige la réponse (en « Répondre » à son message ; sinon la dernière, 10 min) |
| `!commandes` | tout le monde | commandes texte créées par les viewers |
| `!accepte`, `!refuse` | streamer, modos | valider une commande texte de viewer |
| `!sondage Question ? \| choix 1 \| choix 2 \| 2 min` | streamer, modos | vrai sondage Twitch, annoncé puis lu par Dantekos à la voix (`!sondage fin`, `!sondage annule`) ; aussi à l'oral, touche des commandes : « sondage : … » |

Toutes les commandes du chat (celles-ci, `!planning`, `!raid`, `!discord`… et celles des viewers) marchent aussi
**à la voix** avec le bouton des commandes (flux `BotCmd`) : voir [docs/IA_ET_VOIX.md](docs/IA_ET_VOIX.md),
« Toutes les commandes à la voix ».

---

## La voix (facultatif)

1. **Le serveur de voix** (`outils_pc/serveur_tts`, OmniVoice) : voir [outils_pc/LISEZMOI.md](outils_pc/LISEZMOI.md).
   Il tourne sous Linux ou WSL ; `TTS_URL=http://127.0.0.1:8179` et `VOIX_TTS=http` dans `.env`.
2. **Le micro** : Voicemeeter envoie ton micro en VBAN vers `127.0.0.1` pendant que tu appuies sur un bouton : flux
   `BotMic` pour parler à l'IA, flux `BotCmd` pour les commandes (toutes celles du chat), qui ne partent jamais à l'IA. Le bot
   renvoie sa voix en VBAN (flux `BotVoix`) vers Voicemeeter, puis OBS.
3. **La transcription** : `VOIX_STT=whisper` (un whisper-server de whisper.cpp sur `WHISPER_URL`) ou
   `VOIX_STT=gemma` (Gemma 4 E4B dans Ollama comprend l'audio directement).
4. `VOIX=1` et `IA_PROMPT=v1`. Le bouton **« Lancer / Arrêter la voix »** du panneau passe par
   `outils_pc/agent_voix.py` (à laisser tourner).

Détails, réglages et mesures : [docs/IA_ET_VOIX.md](docs/IA_ET_VOIX.md).

---

## Le modèle entraîné

Le bot de la chaîne utilise un petit modèle **entraîné pour lui** (Gemma 4 E4B, format de prompt `v1`), avec le dépôt
[entrainement_llm_twitch](https://github.com/DantekFR/entrainement_llm_twitch) (dataset synthétique, entraînement
QLoRA sur une carte Nvidia, examen de passage, export GGUF pour Ollama). Les corrections du chat de la semaine
servent à entraîner la version suivante (le week-end), présentée en live le lundi. Sans ce modèle, garde
`IA_PROMPT=legacy` avec un modèle d'Ollama.

---

## Installation sur plusieurs machines (comme chez DanTek)

Chez DanTek, le jeu et OBS prennent toute la carte graphique du PC : le travail est réparti.

| Machine | Rôle | Réglages |
| --- | --- | --- |
| PC portable | le bot (chat, overlay, panneau, base) | `OVERLAY_HOTE=0.0.0.0`, `ADMIN_IPS=127.0.0.1,::1,<IP du PC>`, `OLLAMA_URL=http://<IP du Deck>:11434` |
| Steam Deck | Ollama (le modèle) | Ollama écoute sur le réseau local (`OLLAMA_HOST=0.0.0.0`) |
| PC de stream (RTX 4070) | OBS, Voicemeeter, serveur de voix + agent | sources OBS sur `http://<IP du portable>:8790/…` ; tunnels SSH pour la voix et le bouton |

Outils : [outils_pc/plusieurs_machines/LISEZMOI.md](outils_pc/plusieurs_machines/LISEZMOI.md) (piloter le bot à
distance, tunnels SSH). **Réseau local seulement** : n'ouvre jamais les ports 8790, 11434, 8179 ou 8180 sur Internet.

---

## Sécurité et vie privée
- **Jamais sur GitHub ni à l'écran** : `.env`, `data/` (tokens, base SQLite, messages du chat).
- Les messages des viewers restent sur ta machine. Les exemples tirés du vrai chat pour l'entraînement vont dans
  `entrainement_llm_twitch/data/live/`, ignoré par git.
- Le panneau ne répond qu'aux adresses de `ADMIN_IPS` ; les réglages y sont en lecture seule et sans secrets.
- Le bot ne remplace pas la modération humaine.

---

## Pour les devs

```bash
uv run pytest -q            # tests (sans Twitch ni Ollama)
uv run python scripts/essai_ia.py --montrer "@Dantekos_Bot salut"   # l'IA sans Twitch
```

```text
src/dantek_bot_twitch/
├── bot.py, main.py, config.py   # démarrage, lecture du .env
├── auth/                        # tokens OAuth (persistance, renouvellement)
├── ia/                          # prompt v1, faits de la chaîne, répondeur
├── modules/                     # commandes du chat, mémoire SQLite, votes, commandes des viewers
├── overlay/                     # page OBS + alertes + sons (serveur web aiohttp, événements en direct)
├── admin/                       # panneau de gestion
└── voix/                        # micro (VBAN), transcription, synthèse, récompenses vocales
config/chaine.toml               # ce que l'IA sait de la chaîne
outils_pc/                       # serveur de voix, agent du bouton, outils multi-machines, résumés des viewers
cloudflare/vote/                 # page de vote en ligne (facultative)
scripts/                         # essais et exports (fin de live)
docs/                            # architecture, IA et voix, décisions, crédits des sons
```

Docs : [ARCHITECTURE](docs/ARCHITECTURE.md) · [IA et voix](docs/IA_ET_VOIX.md) · [Décisions](docs/DECISIONS.md) ·
[Crédits des sons](docs/CREDITS.md).

---

## Dépannage

| Symptôme | Piste |
| --- | --- |
| Le bot lit le chat mais ne répond pas | `curl http://127.0.0.1:11434/api/version` ; le modèle est-il téléchargé (`ollama list`) ? 1re réponse lente : le modèle se charge. |
| `Refresh token … HTTP 400` | token mort : relancer le bot et refaire les deux autorisations. |
| `subscription already exists` / 409 | normal : l'abonnement existe déjà, le bot continue. |
| Overlay vide ou ancien | le bot tourne-t-il ? Actualiser le cache de la source dans OBS. |
| Panneau : « accès réservé » | ton adresse n'est pas dans `ADMIN_IPS`. |
| Pas de récompenses de points | refaire l'autorisation streamer avec `channel:manage:redemptions` ; elles sont créées désactivées : les activer dans le panneau. |
