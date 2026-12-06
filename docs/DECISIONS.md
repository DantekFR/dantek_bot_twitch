# Journal des décisions techniques

Format : date — décision — contexte — conséquence.

## 2026-10-09 — Toolchain uv en user-space
SteamOS est immuable (racine read-only). uv installe son binaire et ses CPython
dans ~/.local, sans root. Conséquence : zéro risque sur la machine de jeu,
lockfile reproductible.

## 2026-10-09 — Repo public, main + tags par live
Construire en public = portfolio vivant. Tags v0.x = épisodes du Dev du Vendredi.

## 2026-10-09 — Abandon IRC (twitchio 2) au profit d'EventSub (twitchio 3)
En live : les scopes IRC chat:read/chat:edit ne suffisent pas à la v3,
qui reçoit le chat via EventSub et envoie via Helix.
Conséquence : AutoBot, subscriptions, serveur OAuth local :4343.

## 2026-10-09 — App OAuth détenue par le compte streamer
Une app créée par le compte bot bloque l'autorisation channel:bot du streamer
(hors équipe de l'app). L'app appartient donc à dantekfr ; dantekos_bot
n'en est qu'un utilisateur.

## 2026-10-09 — Compte bot dédié : dantekos_bot
La v0.1 parlait avec le token du streamer (démo). v0.2 : identité séparée,
messages du bot distinguables, future modération possible.

## 2026-10-09 — Tokens en mémoire (temporaire)
AutoBot sans base : ré-autorisation via :4343 à chaque restart.
Accepté pour la démo ; persistance SQLite = épisode suivant.

## Persistance des tokens en JSON plutôt qu'en SQLite
Deux entrées seulement (bot, streamer), lues au démarrage et réécrites à chaque
refresh. Un fichier data/tokens.json en 0600, écrit de façon atomique (fichier
.tmp puis replace), suffit. Conséquence : les secrets restent séparés de la
mémoire du chat.

## Refresh proactif des tokens
twitchio peut faire tourner un refresh token sans qu'on le persiste. Une boucle
toutes les 60 s rafraîchit tout token à moins de 10 min d'expiration et
l'enregistre aussitôt. Conséquence : plus de ré-autorisation après un restart.

## Contexte du live via Helix /channels
Toutes les 5 min, le jeu et le titre du live sont écrits dans channel_facts.
Conséquence : l'IA connaît le jeu en cours sans saisie manuelle.

## Découpage main.py / bot.py
main.py ne fait que démarrer ; la classe Bot vit dans bot.py. Les chemins de
data/ sont centralisés dans config.py (DATA_DIR) et injectés dans Database et
TokenStore.

## À trancher (prochains épisodes)
- Récompenses VRAM → commandes custom forgées en live (file d'attente)
- Modération auto · Mémo (Ollama) · overlay maison

## 2026-11-26 — Le bot quitte le Steam Deck
Le Deck ne garde qu'Ollama (le modèle) ; le bot passe sur un PC portable, la voix sur le PC de stream (RTX 4070).
Conséquence : l'adresse de chaque service est un réglage du .env (OLLAMA_URL, TTS_URL, WHISPER_URL, VBAN).

## 2026-11-27 — Modèle entraîné pour la chaîne (prompt v1)
Gemma 4 E4B entraîné (QLoRA) dans entrainement_llm_twitch gagne l'examen de passage (18/20 en Q5). Le bot construit
exactement le même prompt que l'entraînement (copie conforme vérifiée par les tests).

## 2026-11-27 — Pas d'entraînement en live : un cycle par semaine
Les viewers corrigent le bot toute la semaine (!correction, !vote) ; entraînement le week-end ; résultat en live le
lundi. Les exemples tirés du vrai chat restent privés (data/live/ ignoré par git).

## 2026-11-28 — Overlay et panneau servis par le bot
Une page web pour toutes les sources OBS (alertes maison, chat, derniers events, fenêtre « Dantekos parle », top 3),
deux univers (gaming or / dev bleu), et un panneau de gestion. Remplace StreamElements pour les alertes.
Sons : synthétisés ou CC0 (docs/CREDITS.md), aucun son ni logo repris d'un jeu ou d'un logiciel.

## 2026-11-29 — Branche « tout-en-un » : un seul ordinateur par défaut
Le dépôt doit pouvoir être testé chez soi sans Steam Deck. Par défaut tout écoute sur 127.0.0.1 (overlay, panneau,
Ollama, voix) ; l'installation sur plusieurs machines n'est qu'un jeu de réglages (outils_pc/plusieurs_machines).
Le serveur de voix et l'agent du bouton « Lancer / Arrêter la voix » entrent dans le dépôt (outils_pc/).
main garde la version Steam Deck d'origine.
