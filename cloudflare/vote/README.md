# Page de vote des corrections (Cloudflare Worker + D1)

Les viewers votent pour les meilleures corrections de la semaine sur une page en ligne (connexion Twitch, un vote
par correction, jamais pour la sienne). Le bot envoie les corrections et récupère les votes toutes les minutes :
rien n'est ouvert sur le réseau de DanTek. `!vote` dans le chat donne seulement le lien et affiche le top 3 à l'écran.

Fichiers : `worker.js` (page + API, un seul fichier), `schema.sql` (base D1), `test.mjs` (tests, `node --test`),
`essai_local.mjs` (page d'essai sur http://localhost:8792 avec des données d'exemple), `faux_d1.mjs` (D1 imité en local).

## Mise en ligne (tableau de bord Cloudflare, sans rien installer)

1. Compte Cloudflare gratuit (créé par DanTek).
2. **Storage & Databases → D1 → Create** : `dantek-vote`. Onglet **Console** : coller `schema.sql`, exécuter.
3. **Compute → Workers & Pages → Create → Worker** : nom `dantek-vote`, puis **Edit code** : remplacer tout par
   `worker.js`, **Deploy**. Adresse : `https://dantek-vote.<compte>.workers.dev`.
4. Worker → **Settings → Bindings** : ajouter la base D1 avec le nom de variable `DB`.
   **Settings → Variables and Secrets** : `TWITCH_CLIENT_ID` (texte : l'identifiant de l'application Twitch du bot)
   et `CLE_BOT` (**secret** : une longue clé au hasard, la même que `VOTE_CLE` du bot).
5. Console développeur Twitch (dev.twitch.tv → Applications → l'application du bot) : ajouter l'adresse de la page,
   avec le `/` final, dans **OAuth Redirect URLs**.
6. `.env` du portable : `VOTE_URL=https://dantek-vote.<compte>.workers.dev` et `VOTE_CLE=<la même clé>`, puis relancer
   le bot. Le journal dit « Page de vote en ligne : … », et `!vote` donne le lien.

Mise à jour de la page : recoller `worker.js` dans **Edit code** et **Deploy** (les votes restent dans D1).
