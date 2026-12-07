# IA du modèle entraîné (prompt v1) et voix

## Activer l'IA entraînée

Dans `.env` :

```
IA_PROMPT=v1                         # legacy = ancien prompt (par défaut)
OLLAMA_URL=http://127.0.0.1:11434    # Ollama (chez DanTek : celui du Steam Deck, sur le réseau local)
OLLAMA_MODEL=dantek-gemma4-v0-q5     # modèle entraîné (entrainement_llm_twitch)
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
WHISPER_URL=http://127.0.0.1:8178     # whisper-server de whisper.cpp (chez DanTek : sur le Deck)
VOIX_GEMMA_MODEL=hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M
VOIX_MODE=appui                       # appui : bouton macro Voicemeeter qui active le flux VBAN ; continu : seuil
VOIX_VBAN_ENTREE=BotMic               # flux VBAN du micro envoyé par Voicemeeter (PC fixe)
VOIX_VBAN_COMMANDE=BotCmd             # 2e flux du micro (Alt+C) : commandes, jamais envoyées à l'IA ; vide = aucun
VOIX_VBAN_SOURCE=127.0.0.1           # IP qui envoie le micro (autre PC : son IP)
VOIX_TTS=http                         # serveur de voix outils_pc/serveur_tts (aucun : pas de voix)
TTS_URL=http://127.0.0.1:8179
VOIX_VBAN_SORTIE=BotVoix              # voix du bot renvoyée vers Voicemeeter (puis OBS)
VOIX_VBAN_DEST=127.0.0.1             # IP de Voicemeeter (autre PC : son IP)
VOIX_CHAT=1                           # la réponse est aussi écrite dans le chat
```

Chaîne : micro (Voicemeeter, VBAN) → prise → STT → IA (même prompt v1, le streamer « mentionne » le bot) → chat et
TTS → VBAN → Voicemeeter → OBS. Chaque échange est chronométré dans le journal (STT, IA, TTS, total avant la voix).

Deux touches, deux flux VBAN du même micro (même port, même source), chacun activé par un bouton de Voicemeeter
Macro Buttons (raccourcis clavier globaux Alt+B et Alt+C) :
- **Alt+B** (flux `BotMic`) : une question à l'IA. « Dantekos, lance un sondage : … » y reste reconnu (filet de
  sécurité, avec des mots stricts).
- **Alt+C** (flux `BotCmd`) : une commande au bot, qui ne part **jamais** à l'IA : toutes les commandes du chat et
  les sondages (voir « Toutes les commandes à la voix » plus bas) ; une phrase pas comprise, Dantekos répond « Je n'ai
  pas compris la commande. » et sa fenêtre montre ce qu'il a entendu.

- Tester sans micro : `uv run python scripts/essai_voix.py --stt whisper --stt gemma prise1.wav prise2.wav`.
- Serveur de voix : `outils_pc/serveur_tts` (OmniVoice, `POST /tts {"text"}` → WAV), voir `outils_pc/LISEZMOI.md`.
  Bouton « Lancer / Arrêter la voix » du panneau : `outils_pc/agent_voix.py`.
- Pas encore fait : bloc oral dédié (prompt v2), TTS des bits.

## Apprentissage au fil des lives

- Chaque réponse de l'IA (chat, oral, points) est gardée avec son **prompt exact** (table `ia_echanges`).
- **`!correction <bonne réponse>` en « Répondre » au message du bot concerné** : corrige exactement cette réponse
  (le bot garde l'identifiant Twitch de chacun de ses messages). Sans « Répondre » : la dernière réponse de l'IA
  (10 min max). Autorisé : streamer, modos, VIP et la personne qui a reçu la réponse. Tout est relu après le live.
- Après le live (chez DanTek : bouton « Fin de live » du PC de stream) : `scripts/exporter_echanges.py` → relecture par Gemma 4 26B
  (`outils/bot/relire_echanges.py` du PC) → page de revue locale → `integrer_revue.py` → exemples privés dans
  `entrainement_llm_twitch/data/live/` (ignoré par git : messages réels des viewers).

## Anti-spam des corrections

- Plus de vote ni de classement depuis le 04/12/2026 (DanTek : « tout le monde s'en fiche ») : les corrections servent
  seulement au dataset, relues par DanTek après le live. Le bot répond « noté, merci ! Je m'en servirai pour m'entraîner. »
- **Anti-spam, modos et VIP compris** (le streamer n'y est pas soumis) : un avertissement, puis silence.

```
CORRIGE_DELAI=120   # secondes entre deux corrections d'un même viewer
```

## Overlay OBS

```
OVERLAY=1
OVERLAY_HOTE=127.0.0.1    # 0.0.0.0 si OBS est sur un autre PC du réseau local
OVERLAY_PORT=8790
```

- Source navigateur 1920x1080 dans OBS : `http://127.0.0.1:8790/overlay?univers=gaming` (scènes de jeu) ou
  `?univers=dev` (dev et gamedev). Fond vert profond, accent or (gaming) ou bleu (dev). Réseau local seulement.
- La carte « Dantekos parle » s'affiche quand le bot parle (mots au rythme de l'audio).
  `?elements=alertes,carte` : ce que la source affiche (par défaut) ; `?son=0` : alertes muettes ;
  `?demo=1` (image figée) ou `?demo=anime` (boucle) pour placer la source.
- **Alertes maison** (`OVERLAY_ALERTES=1`) : sobres, sans panneau ni explosion d'icônes. Le **follow** = le D et le T du
  logo qui se réunissent. Les autres reprennent des références connues de tous, selon l'**univers de la scène** :

  | Alerte | Dev / tek | Gaming |
  | --- | --- | --- |
  | Follow (son) | « ding » de notification à deux notes | pièce ramassée 8-bit |
  | Sub | `uv add abonnement` (`+ pseudo==1.0.0`) + « ding » | « nouvelle classe débloquée : ABONNÉ NIV. 1 » sous le halo du level up (place prévue pour le perso du viewer) |
  | Réabonnement | `uptime` → `up 14 mois` + pseudo | « LEVEL UP ! NIV. 14 » + pseudo |
  | Bits | `mv -v` : les bits sont déplacés chez DanTek | coffre qui s'ouvre, « BUTIN PARTAGÉ ! » |
  | Raid | « INTRUSION DÉTECTÉE » : courbe + journal des connexions entrantes | RTS : « VOTRE BASE EST ENVAHIE ! », mini-carte |
  | Abonnements offerts 1-49 | `docker compose up --scale abonne=N` | combo « 20 HITS » + rang D / C / B / A / S |
  | Abonnements offerts 50+ | écran bleu « :( », pseudo et nombre en très gros | combo, rang SS (50+) puis SSS (100+), flash et secousse |

  Fenêtre « Dantekos parle » : terminal fond vert aux couleurs bleues en dev, boîte de dialogue RPG en gaming.
  Bruitages (tous synthétisés, ils évoquent les références sans reprendre de vrais sons : pas de musique ni de son
  protégé sur le stream) : gaming = « vie gagnée » 8-bit (sub), « quête accomplie » cor + harpe, CC0 (sub = nouvelle classe NIV. 1 et resub = level up), coffre qui
  résiste puis fanfare d'exploit de 3 s (bits), tambours + cor de guerre + klaxon (raid), coups de jeu de combat à chaque
  hit puis coup final (subs offerts) ; dev = vrai son de touche à chaque lettre tapée (enregistrement CC0, voir docs/CREDITS.md), flot de données gauche → droite
  (bits), modem 56k qui se connecte, CC0 (raid : connexions entrantes), un bip par conteneur + serveurs qui montent en régime
  (subs offerts). Sons : synthétisés par un script hors dépôt (voir docs/CREDITS.md).

  Hommages en texte et en formes seulement (aucun logo, image ni son repris). Essai :
  `http://<IP>:8790/overlay/test?genre=cadeau&nom=X&nombre=100`, ou dans la page `?demo=anime` (tout le catalogue) /
  `?demo=raid&nombre=42` (une seule en boucle).
## Interface de gestion (façon Streamlabs / WizeBot)

`http://127.0.0.1:8790/admin` (avec `OVERLAY=1`). Réservée aux adresses de `ADMIN_IPS` (par défaut : seulement
l'ordinateur du bot ; ajouter l'IP d'un autre PC du réseau local si besoin), comme `/overlay/test`. Pages : tableau de bord (état, live, activité en direct),
alertes (catalogue + aperçu gaming/dev ; les essais restent dans l'aperçu sauf si « Essais aussi sur le stream »),
Dantekos (le faire parler, lui poser une question, dernières réponses), corrections de la semaine (à relire), récompenses de
points (activer, pause, coût), réglages (lecture seule, sans secrets), journal (`BOT_LOG`, secrets masqués).

## Commandes texte des viewers (récompense de points)

- Récompense « **Crée ta commande texte (7 jours)** » (7 000 points), créée **désactivée** par le bot : l'activer dans
  l'interface (Récompenses). Le viewer écrit `!nom le texte` : la commande **attend la validation** de DanTek ou d'un modo
  (interface, page Commandes : Accepter / Refuser ; ou `!accepte nom` / `!accepte @viewer` / `!refuse …` dans le chat, `!accepte` seul liste
  l'attente). Acceptée : active 7 jours à partir de là, échange validé ; refusée : Twitch rend les points.
  Nom invalide, réservé (commandes du bot) ou déjà pris, ou lien dans le texte : points remboursés.
- **Une seule commande par personne** (active ou en attente) : une deuxième demande est remboursée.
- Chaque personne peut utiliser une commande **une fois par heure** (modos compris, pas le streamer) ; un
  avertissement puis silence. `!commandes` liste celles qui sont actives.
- Au bout de **7 jours**, le bot la désactive tout seul et le dit dans le chat. Interface (Commandes) : supprimer, +7 jours.

```
 COMMANDES_PERSO=1   COMMANDE_PERSO_COUT=7000   COMMANDE_PERSO_JOURS=7   COMMANDE_PERSO_DELAI=3600
 COMMANDE_PERSO_VALIDATION=1   (0 : active tout de suite)
```

## Récompenses de points vocales

- « **Pose une question à Dantekos (vocal)** » : le bot répond avec sa voix et dans le chat.
- « **Dantekos lit ton message** » : le bot lit le texte du viewer (« Moustik dit : … »).

```
RECOMPENSE_VOIX=1            # nécessite IA_PROMPT=v1 et VOIX=1
RECOMPENSE_COUT=300          # question
RECOMPENSE_LIRE_COUT=200     # lecture (RECOMPENSE_LIRE=0 pour ne pas la créer)
RECOMPENSE_COOLDOWN=60
RECOMPENSE_MAX_CARACTERES=150
```

- Le bot crée les récompenses **désactivées** au premier démarrage : les activer dans le tableau de bord Twitch.
- Token streamer avec `channel:manage:redemptions` :
  `http://localhost:4343/oauth?scopes=channel:bot%20moderator:read:followers%20channel:manage:redemptions&force_verify=true`
- **Avec l'overlay (OVERLAY=1), la réponse ne va plus dans le chat** : une fenêtre s'ouvre à l'écran et le texte s'y écrit
  au rythme de la voix (dev : terminal Kali Linux avec la question en commande ; gaming : boîte de dialogue de RPG).
  `RECOMPENSE_CHAT=1` : aussi dans le chat. `!correction` sans « Répondre » corrige toujours la dernière réponse.
- Pas de filtre de contenu (Twitch modère déjà) ; `RECOMPENSE_FILTRE=1` remet le contrôle par le modèle. Texte vide
  ou voix éteinte : points remboursés. Pour la question, les jetons de contrôle sont neutralisés (anti-injection). Réponse dite par OmniVoice et écrite dans le chat. Même circuit prévu pour les bits.

## Mesures du 27/11 (Deck, extraits réels de 3-4 s)

| Étape | Temps |
| --- | --- |
| Whisper large-v3-turbo (Vulkan) | 2,7-3,7 s |
| Gemma 4 E4B, transcription | 2,5 s (13 s quand il doit être rechargé) |
| 3B entraîné, réponse (prompt ~400 tokens) | 4,4-5,4 s (23 s quand il doit être rechargé) |

Avec Whisper sur le GPU, le 3B et Gemma ne restent pas chargés ensemble dans les 9 Gio : Ollama recharge.
Pistes : un seul modèle de langage à la fois, réserve UMA à 4 Go dans le BIOS du Deck, réponses plus courtes.

## Chat partagé : bans repris (04/12)

Quand la chaîne partenaire d'un chat partagé bannit définitivement un compte, le bot le bannit aussi sur la chaîne
(`modules/ban_partage.py`, abonnement `channel.moderate` v2). Exclusions temporaires non reprises ; un viewer connu de
la chaîne (a déjà écrit dans le chat, ou a suivi) n'est jamais banni automatiquement : signalé dans le journal et dans
le fil de /admin. `BAN_PARTAGE=0` coupe tout.

Jeton streamer à refaire une fois (sur la machine du bot, connecté avec le compte de la chaîne) :
`http://localhost:4343/oauth?scopes=channel:bot%20moderator:read:followers%20channel:manage:redemptions%20moderator:manage:banned_users%20moderator:read:blocked_terms%20moderator:read:chat_settings%20moderator:read:unban_requests%20moderator:read:chat_messages%20moderator:read:warnings%20moderator:read:moderators%20moderator:read:vips&force_verify=true`

## Pubs Twitch au bon moment (06/12)

`modules/pubs.py`. Quand OBS passe sur la scène `PAUSE`, la page d'overlay ouverte dans OBS (source OVERLAY BOT, sans
`?elements`) envoie `POST /overlay/scene` (réservé à `ADMIN_IPS`) ; en live, le bot lance une pub de 3 min et l'annonce dans le chat. Une seule fois par tranche de 8 min. Pendant le live, il
lit aussi le planning des pubs chaque minute et prévient DanTek dans le chat 5 min avant une pub automatique.
Réglages : `PUBS=0`, `PUB_SCENE=PAUSE`, `PUB_AVANCE=300`, `PUB_DUREE=180` (30 à 180 s).

Jeton streamer à refaire une fois (sur la machine du bot, connecté avec le compte de la chaîne) ; le lien garde tous les
scopes précédents :
`http://localhost:4343/oauth?scopes=channel:bot%20moderator:read:followers%20channel:manage:redemptions%20channel:edit:commercial%20channel:read:ads%20moderator:manage:banned_users%20moderator:read:blocked_terms%20moderator:read:chat_settings%20moderator:read:unban_requests%20moderator:read:chat_messages%20moderator:read:warnings%20moderator:read:moderators%20moderator:read:vips&force_verify=true`

## Relance du chat muet (06/12)

`modules/relance.py`. En live, catégorie de jeu, quand personne n'a écrit dans le chat depuis 20 min, Dantekos pose
une question au chat (message + voix et fenêtre de l'overlay si la voix est branchée). Rien sur les scènes PAUSE et
FIN STREAM (scène signalée par l'overlay d'OBS). Origine : 01/12 au matin, 105 min sans message.
Réglages : `RELANCE=0`, `RELANCE_MINUTES=20`, `RELANCE_VOIX=0` (chat seulement), `RELANCE_SCENES=PAUSE,FIN STREAM`.

## Séries de visionnage (06/12)

`modules/series.py`. Quand un viewer partage sa série de visionnage (notification du chat `watch_streak`), Dantekos
dit à voix haute « Merci X pour ta série de N lives d'affilée ! X dit : … » avec le message du viewer (fenêtre
« Dantekos lit ton message »). Pas d'alerte à l'écran (choix de DanTek). Jamais de message dans le chat (choix de DanTek).
Essai : `/overlay/test?genre=serie&nom=Moustik&nombre=15&texte=...` (voix seulement). `SERIES=0` coupe tout.

## Planning des lives (06/12)

Section `[planning]` de `config/chaine.toml` : la commande `!planning` la relit à chaque fois, et la ligne
`{planning}` des faits la donne à l'IA (lue au démarrage du bot). À mettre à jour chaque semaine ou dès qu'un projet
est fini. Remplace les anciens faits « en live du lundi au vendredi », « Programme des lives » et « soirée du lundi ».

## Commande !raid (06/12)

`modules/raid.py`. Streamer et modos : `!raid` liste les chaînes suivies par DanTek qui sont en live (même univers dev
ou gaming d'abord, `RAID_MAX=5`). Le bot propose, il ne lance pas le raid. Scope `user:read:follows` ajouté au lien
de réautorisation du jeton streamer.

## !correction (06/12)

La commande de correction s'appelle `!correction` (demande de DanTek). `!corrige`, appris par le chat le 30/11, reste
accepté (alias, et en « Répondre » au message du bot), mais les textes du bot et de l'écran n'annoncent que
`!correction`.

## Sondages Twitch, au chat ou à l'oral (06/12)

`modules/sondage.py`. Ce sont les vrais sondages de Twitch (le chat vote dans l'interface de Twitch, une voix par
compte) ; Dantekos les annonce et lit le résultat à la voix, et le cadre « sondage » de la page principale de l'overlay
montre les votes en direct (gaming : en haut à gauche, sous le cadre des derniers ; dev : en haut à droite, au-dessus
du chat), puis le résultat pendant 12 s.

- Chat (streamer et modos) : `!sondage Quel boss ensuite ? | Le dragon | La forteresse | 3 min`, ou
  `!sondage Quel boss ensuite ? Le dragon ou la forteresse` (durée par défaut `SONDAGE_DUREE=120`) ;
  `!sondage fin` (résultat tout de suite), `!sondage annule` (retiré, sans résultat). Le chat ne reçoit que les
  erreurs : le reste est dit par Dantekos.
- Oral, touche des commandes (Alt+C, jamais envoyée à l'IA) : « sondage : quel boss ensuite ? Le dragon ou la
  forteresse, 3 minutes », « je voudrais un sondage sur le prochain boss, entre le dragon et la forteresse »,
  « fin du sondage », « annule le sondage ». La durée se dit à la fin (« 3 minutes », « pendant 30 secondes »).
  Durées comprises : « 3 minutes », « pendant 30 secondes », « deux minutes et demie », « une minute trente »,
  « 1 min 30 », « une demi-heure », « vous avez 3 minutes », ou juste après « sondage » (« un sondage de
  3 minutes : … ») ; une durée pas comprise est dite à DanTek, jamais transformée en choix. Une durée dans la
  question (« je finis le jeu en 30 minutes ? ») ou des durées comme choix (« 5 minutes, 10 minutes ») restent
  telles quelles. Seule une phrase sûre agit (07/12, après contre-vérification) : négation, question, délai
  (« le sondage finit quand ? », « fin du sondage dans deux minutes »), contre-ordre (« … non, attends,
  annule »), souvenir (« le sondage d'hier »), « sondage » pour autre chose (« ferme la fenêtre du sondage »)
  ou deux commandes (« envoie le Discord et lance un sondage … ») : rien n'est fait, ni sondage ni autre
  commande, et Dantekos dit « Je n'ai pas compris la commande. ». Une correction (« correction : … sondage
  … ») reste une correction. Un viewer ne peut pas créer de commande dont le nom contient « sondage ».
  Accepte / refuse à la voix : si le viewer n'a pas pu être prévenu dans le chat ou ses points pas rendus,
  Dantekos le dit (« C'est fait, mais … »).
- Oral, touche des questions (Alt+B) : la phrase reste reconnue avant l'IA (`voix/oral.py`), mais seuls des mots
  comme « Dantekos », « lance », « fais », « un » peuvent alors précéder « sondage », pour que « c'est quoi un
  sondage ? » reste une question pour l'IA.
- Limites de Twitch : question de 60 caractères, 2 à 5 choix de 25 caractères, 15 s à 30 min, chaîne affiliée.
- Scope `channel:manage:polls` ajouté au lien de réautorisation du jeton streamer (`ban_partage.lien_autorisation()`) :
  sans lui, Dantekos dit qu'il n'a pas encore le droit de lancer des sondages et le journal donne le lien.
- Aperçu : page de l'overlay avec `?demo=sondage` (et `&univers=dev`). `SONDAGES=0` coupe tout.

## Toutes les commandes à la voix (Alt+C, 06/12)

`voix/commandes_orales.py`, appelé par la touche des commandes après les sondages. Sans IA : la phrase transcrite est
comparée aux noms des commandes. Ce qui est pour les viewers part dans le chat (le même message que la commande) ; ce
qui est pour le streamer (accusé, erreur, liste d'attente, erreur de lecture de `!raid`) est dit par Dantekos. Jamais
les deux. **Dans le doute, rien n'est fait** et Dantekos dit « Je n'ai pas compris la commande. ».

| On dit (exemples) | Effet |
| --- | --- |
| « Discord », « envoie le lien du Discord » | message de `!discord` dans le chat |
| « Love » | message de `!love` |
| « Redonne l'argent », « rends-lui l'argent » | message de `!redonnelargent` (« rembourse » n'en est pas une forme : refuser une commande rembourse déjà les points) |
| « Planning », « c'est quand le prochain live ? » | message de `!planning` |
| « Les commandes », « liste des commandes » | message de `!commandes` |
| « Raid », « qui est en live ? » | message de `!raid` (chaînes suivies en live ; le bot ne lance pas le raid). Jeton ou droit Twitch manquant : Dantekos le dit, rien dans le chat |
| Nom d'une commande de viewer : « capitaine », « la commande capitaine » | son texte dans le chat (pas de délai pour le streamer) |
| « Correction : c'est Canberra », « la bonne réponse c'est 42 » | corrige la dernière réponse de l'IA (10 min) ; Dantekos : « Noté : Canberra. » |
| « Accepte capitaine », « refuse la commande de Capitaine_Pixel » | `!accepte` / `!refuse` (le viewer est prévenu dans le chat) |
| « Accepte » seul, « commandes en attente » | Dantekos dit les commandes en attente |
| « Sondage : … », « fin du sondage », « annule le sondage » | voir « Sondages Twitch » plus haut |

- Les mots autour ne comptent pas : « Dantekos », « euh », « envoie », « mets », « la commande », « point
  d'exclamation », « dans le chat », « s'il te plaît »… Une phrase libre ne marche que pour une commande du bot citée
  par son nom (« c'est quoi le planning de la semaine ? ») ou par une forme de plusieurs mots (« c'est quand le
  prochain live ? ») ; une commande de viewer se dit seule, avec des mots d'appel autour.
- Rien n'est fait (« pas compris ») : négation ou contre-ordre (« pas le Discord », « annule le raid », « accepte, euh
  non, refuse… », « supprime la commande capitaine ») ; deux commandes dans la même phrase (« Discord et planning »,
  « Commandes Discord ») ; « bonne réponse » sans « : » ni « c'est » (« bonne réponse Pseudo_Test ! » est une félicitation).
- Accepte / refuse (irréversible) : la cible doit être le nom exact d'une commande en attente ou le pseudo exact de son
  créateur, sans autre mot et sans tolérance aux fautes ; sinon rien n'est fait et Dantekos dit « Je ne sais pas de
  quelle commande tu parles. » puis la liste d'attente.
- Correction : si ce qui suit n'est pas une réponse (« correction acceptée », « c'est faux », « dans le chat »), rien
  n'est enregistré et Dantekos dit « Dis la bonne réponse juste après « correction ». ».
- Fautes de transcription : formes connues (« discorde », « raide », « rends l'argent ») et petite tolérance pour les
  noms d'au moins 5 lettres (« plannin », « capitain »), jamais pour accepte / refuse. Le nom d'une commande de viewer
  passe avant une forme parlée. Une commande de viewer dont le nom est un mot d'appel (`!merci`, `!go`, `!lien`…) ne
  marche pas à la voix.
- Journal : « Touche des commandes : « … » -> !discord » (avec ce que Dantekos a dit, s'il a parlé) ; négation :
  « … : négation ou contre-ordre, rien n'est fait » ; rien de reconnu : « Touche des commandes : « … » pas comprise ».
  Chat injoignable : Dantekos dit « Je n'arrive pas à écrire dans le chat. »
- Nouvelle commande du chat : son nom et ses formes parlées dans `FORMES`, son texte dans `_texte_du_chat`, son nom dans
  `RESERVEES` (`modules/commandes_perso.py`) ; un test vérifie que les deux listes suivent les commandes du chat.
- Tests : `tests/test_commandes_orales.py` (phrases réalistes et phrases piégées, faux bot : rien ne part sur Twitch).
