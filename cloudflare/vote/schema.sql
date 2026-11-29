-- Base D1 de la page de vote (à coller dans la console D1 du tableau de bord Cloudflare)
CREATE TABLE IF NOT EXISTS etat (
  cle TEXT PRIMARY KEY,
  valeur TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS corrections (
  id INTEGER PRIMARY KEY,          -- numéro de la correction côté bot (ia_echanges.id)
  -- viewer et message : ajoutés le 29/11/2026 (le Worker complète tout seul une base créée avant)
  viewer TEXT NOT NULL DEFAULT '', -- le viewer qui avait écrit à Dantekos
  message TEXT NOT NULL DEFAULT '', -- son message, qui a amené la réponse corrigée
  reponse TEXT NOT NULL,           -- ce que Dantekos avait dit
  correction TEXT NOT NULL,
  par TEXT NOT NULL,               -- pseudo du correcteur
  par_id TEXT NOT NULL DEFAULT '', -- identifiant Twitch du correcteur (pas de vote pour soi)
  corrige_le INTEGER NOT NULL,
  semaine INTEGER NOT NULL         -- lundi 00:00 (heure de Paris) de la semaine, en horodatage Unix
);
CREATE TABLE IF NOT EXISTS votes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  correction_id INTEGER NOT NULL,
  votant_id TEXT NOT NULL,
  votant TEXT NOT NULL,
  cree_le INTEGER NOT NULL,
  UNIQUE (correction_id, votant_id)
);
CREATE INDEX IF NOT EXISTS idx_corrections_semaine ON corrections (semaine);
