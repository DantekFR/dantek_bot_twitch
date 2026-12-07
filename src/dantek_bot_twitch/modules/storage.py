import sqlite3
import threading
import time
from pathlib import Path


def message_du_viewer(messages_json: str | None) -> str:
    """Le message du viewer auquel l'IA a répondu, retrouvé dans le prompt enregistré.

    Prompt v1 : le bloc « [MESSAGE DE <pseudo>] » est le DERNIER bloc du message user, juste après le séparateur de
    blocs (ligne vide) ou en tout début. On cherche donc la balise à cette place-là : un viewer qui écrit lui-même
    « [MESSAGE DE … » dans son message (une seule ligne) ne peut pas tromper la recherche. Ancien prompt sans
    balise : le message user entier.
    """
    import json
    try:
        messages = json.loads(messages_json or "[]")
    except ValueError:
        return ""
    contenus = [m.get("content") for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    if not contenus or not isinstance(contenus[-1], str):
        return ""
    contenu = contenus[-1]
    balise = "[MESSAGE DE "
    debut = contenu.rfind("\n\n" + balise)
    if debut != -1:
        debut += 2
    elif contenu.startswith(balise):
        debut = 0
    else:
        return contenu.strip()
    return contenu[debut:].partition("\n")[2].strip()


class Database:
    def __init__(self, db_path: str | Path) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self._migrate()

    def _migrate(self) -> None:
        with self._lock:
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS channel_facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT UNIQUE NOT NULL,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ai_conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    viewer_id TEXT NOT NULL,
                    viewer TEXT NOT NULL,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS viewer_memory (
                    viewer_id TEXT PRIMARY KEY,
                    viewer TEXT NOT NULL,
                    facts TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id TEXT NOT NULL,
                    viewer_id TEXT NOT NULL,
                    viewer TEXT NOT NULL,
                    text TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_conv_viewer
                    ON ai_conversations (viewer_id, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_chat_channel
                    ON chat_messages (channel_id, id DESC);
                CREATE INDEX IF NOT EXISTS idx_chat_viewer
                    ON chat_messages (viewer_id, id DESC);
                CREATE TABLE IF NOT EXISTS viewer_follows (
                    viewer_id TEXT PRIMARY KEY,
                    followed_at TEXT,
                    checked_at INTEGER NOT NULL
                );
                -- Anti-refollow : tous ceux qui ont déjà followé la chaîne (jamais retirés, même s'ils se désabonnent)
                CREATE TABLE IF NOT EXISTS follows_vus (
                    viewer_id TEXT PRIMARY KEY,
                    vu_le INTEGER NOT NULL
                );
                -- Apprentissage : chaque réponse de l'IA avec son prompt exact, et les corrections (!correction)
                CREATE TABLE IF NOT EXISTS ia_echanges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at INTEGER NOT NULL,
                    channel_id TEXT NOT NULL,
                    viewer_id TEXT NOT NULL,
                    viewer TEXT NOT NULL,
                    source TEXT NOT NULL,            -- chat | oral
                    model TEXT NOT NULL,
                    messages TEXT NOT NULL,          -- JSON : messages envoyés au modèle (prompt v1)
                    answer TEXT NOT NULL,
                    latency_ms INTEGER,
                    correction TEXT,                 -- bonne réponse donnée avec !correction
                    correction_by TEXT,
                    corrected_at INTEGER
                );
                CREATE INDEX IF NOT EXISTS idx_ia_echanges_date ON ia_echanges (created_at);
            """)
            # Prompt v1 : statut de l'auteur au moment du message, réponses du bot dans l'historique
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(chat_messages)")}
            for name, ddl in (("roles", "TEXT NOT NULL DEFAULT ''"),
                              ("sub_months", "INTEGER NOT NULL DEFAULT 0"),
                              ("is_bot", "INTEGER NOT NULL DEFAULT 0")):
                if name not in cols:
                    self.conn.execute(f"ALTER TABLE chat_messages ADD COLUMN {name} {ddl}")
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_viewer_name ON chat_messages (viewer COLLATE NOCASE, id DESC)")
            cols_ia = {r["name"] for r in self.conn.execute("PRAGMA table_info(ia_echanges)")}
            if "message_id" not in cols_ia:  # identifiant Twitch du message du bot (pour !correction en réponse)
                self.conn.execute("ALTER TABLE ia_echanges ADD COLUMN message_id TEXT")
            if "correction_by_id" not in cols_ia:  # identifiant Twitch du correcteur
                self.conn.execute("ALTER TABLE ia_echanges ADD COLUMN correction_by_id TEXT")
            if "source_message_id" not in cols_ia:  # identifiant Twitch du message du viewer (suppression par un modo)
                self.conn.execute("ALTER TABLE ia_echanges ADD COLUMN source_message_id TEXT")
            if "masque" not in cols_ia:  # 1 : message du viewer supprimé par la modération, jamais publié
                self.conn.execute("ALTER TABLE ia_echanges ADD COLUMN masque INTEGER NOT NULL DEFAULT 0")
            if "correction_message_id" not in cols_ia:  # identifiant Twitch du message « !correction »
                self.conn.execute("ALTER TABLE ia_echanges ADD COLUMN correction_message_id TEXT")
            if "retire" not in cols_ia:  # 1 : réponse ou correction supprimée par la modération
                self.conn.execute("ALTER TABLE ia_echanges ADD COLUMN retire INTEGER NOT NULL DEFAULT 0")
            # Commandes texte créées par les viewers avec leurs points (valables N jours)
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS commandes_perso (
                    nom TEXT PRIMARY KEY,
                    texte TEXT NOT NULL,
                    createur TEXT NOT NULL,
                    createur_id TEXT NOT NULL,
                    cree_le INTEGER NOT NULL,
                    expire_le INTEGER NOT NULL,
                    actif INTEGER NOT NULL DEFAULT 1,
                    utilisations INTEGER NOT NULL DEFAULT 0
                );
            """)
            # validation par DanTek : statut attente | active | refusee ; échange Twitch à valider ou rembourser
            cols_cp = {r["name"] for r in self.conn.execute("PRAGMA table_info(commandes_perso)")}
            for name, ddl in (("statut", "TEXT NOT NULL DEFAULT 'active'"), ("reward_id", "TEXT"),
                              ("redemption_id", "TEXT")):
                if name not in cols_cp:
                    self.conn.execute(f"ALTER TABLE commandes_perso ADD COLUMN {name} {ddl}")
            # Anniversaires (modules/anniversaires.py) : jour et mois donnés par le viewer (jamais l'année),
            # et anniversaires déjà fêtés (une seule fois chacun)
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS anniversaires (
                    viewer_id TEXT PRIMARY KEY,
                    viewer TEXT NOT NULL,
                    jour INTEGER NOT NULL,
                    mois INTEGER NOT NULL,
                    note_le INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS anniversaires_fetes (
                    viewer_id TEXT NOT NULL,
                    genre TEXT NOT NULL,
                    cle TEXT NOT NULL,
                    fete_le INTEGER NOT NULL,
                    PRIMARY KEY (viewer_id, genre, cle)
                );
            """)
            self.conn.commit()

    # --- Prompt v1 ---

    def log_chat_message_v1(self, channel_id: str, viewer_id: str, viewer: str, text: str,
                            roles: set[str] | None = None, sub_months: int = 0, is_bot: bool = False) -> None:
        """Comme log_chat_message, avec le statut (rôles Twitch en anglais) et le drapeau bot."""
        text = (text or "").strip()[:500]
        if not text:
            return
        with self._lock:
            self.conn.execute(
                "INSERT INTO chat_messages (channel_id, viewer_id, viewer, text, created_at, roles, sub_months, is_bot) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (str(channel_id or ""), str(viewer_id or ""), str(viewer or "viewer"), text, int(time.time()),
                 ",".join(sorted(roles or ())), int(sub_months or 0), 1 if is_bot else 0),
            )
            self.conn.commit()

    def history_rows(self, channel_id: str, since_ts: int, limit: int = 80) -> list[sqlite3.Row]:
        """Derniers messages du chat depuis since_ts (réponses du bot comprises), du plus ancien au plus récent."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT viewer, text, created_at, roles, sub_months, is_bot FROM chat_messages "
                "WHERE channel_id=? AND created_at>=? ORDER BY id DESC LIMIT ?",
                (str(channel_id or ""), int(since_ts), int(limit)),
            ).fetchall()
        return list(reversed(rows))

    def last_seen_before(self, viewer_id: str, before_ts: int) -> int | None:
        """Horodatage du dernier message du viewer avant before_ts (début du live en cours), ou None."""
        with self._lock:
            row = self.conn.execute(
                "SELECT MAX(created_at) AS t FROM chat_messages WHERE viewer_id=? AND created_at<? AND is_bot=0",
                (str(viewer_id), int(before_ts)),
            ).fetchone()
        return row["t"] if row and row["t"] else None

    def viewers_connus(self, channel_id: str, since_ts: int) -> list[tuple[str, str]]:
        """(viewer_id, dernier pseudo) des viewers qui ont écrit dans le chat depuis since_ts (bots exclus) :
        candidats pour reconnaître un viewer cité sans « @ »."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT viewer_id, viewer FROM chat_messages WHERE id IN (SELECT MAX(id) FROM chat_messages "
                "WHERE channel_id=? AND created_at>=? AND is_bot=0 AND viewer_id<>'' GROUP BY viewer_id)",
                (str(channel_id or ""), int(since_ts)),
            ).fetchall()
        return [(r["viewer_id"], r["viewer"]) for r in rows if r["viewer"]]

    def viewer_id_by_name(self, login: str) -> str | None:
        """Identifiant Twitch d'un pseudo déjà vu dans le chat (pour les viewers mentionnés avec @)."""
        with self._lock:
            row = self.conn.execute(
                "SELECT viewer_id, viewer FROM chat_messages WHERE viewer=? COLLATE NOCASE AND viewer_id<>'' "
                "AND is_bot=0 ORDER BY id DESC LIMIT 1",
                (str(login),),
            ).fetchone()
        return row["viewer_id"] if row else None

    # --- Apprentissage (journal des réponses de l'IA) ---

    def log_ia_echange(self, channel_id: str, viewer_id: str, viewer: str, source: str, model: str,
                       messages: list[dict], answer: str, latency_ms: int | None = None,
                       message_id: str | None = None, source_message_id: str | None = None) -> int:
        """message_id : le message du bot (pour !correction) ; source_message_id : celui du viewer (pour la modération)."""
        import json
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO ia_echanges (created_at, channel_id, viewer_id, viewer, source, model, messages, answer, "
                "latency_ms, message_id, source_message_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(time.time()), str(channel_id), str(viewer_id), str(viewer), source, model,
                 json.dumps(messages, ensure_ascii=False), answer, latency_ms, message_id, source_message_id or None),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def masquer_echanges(self, channel_id: str, message_id: str = "", viewer_id: str = "", tout: bool = False,
                         fenetre_s: int = 12 * 3600) -> int:
        """Suit la modération du chat pour l'admin et le dataset. Renvoie le nombre d'échanges touchés.

        - message_id supprimé par un modo : si c'est le message du viewer, son message est masqué (masque=1) ;
          si c'est la réponse du bot ou le message « !correction », la correction entière est retirée (retire=1).
        - viewer_id exclu (timeout, ban) : ses messages des `fenetre_s` dernières secondes sont masqués, et ses
          corrections de la même période retirées (Twitch efface ses messages récents du chat).
        - tout (chat vidé avec /clear) : même chose pour tous les messages du chat de la période.
        """
        if not (message_id or viewer_id or tout):
            return 0
        canal, depuis = str(channel_id), int(time.time()) - int(fenetre_s)
        with self._lock:
            if message_id:
                n = self.conn.execute("UPDATE ia_echanges SET masque=1 WHERE channel_id=? AND source_message_id=?",
                                      (canal, str(message_id))).rowcount
                n += self.conn.execute("UPDATE ia_echanges SET retire=1 WHERE channel_id=? AND (message_id=? OR "
                                       "correction_message_id=?)", (canal, str(message_id), str(message_id))).rowcount
            elif viewer_id:
                n = self.conn.execute("UPDATE ia_echanges SET masque=1 WHERE channel_id=? AND viewer_id=? AND "
                                      "source='chat' AND created_at>=?", (canal, str(viewer_id), depuis)).rowcount
                n += self.conn.execute("UPDATE ia_echanges SET retire=1 WHERE channel_id=? AND correction_by_id=? AND "
                                       "corrected_at>=?", (canal, str(viewer_id), depuis)).rowcount
            else:
                n = self.conn.execute("UPDATE ia_echanges SET masque=1 WHERE channel_id=? AND source='chat' AND "
                                      "created_at>=?", (canal, depuis)).rowcount
                n += self.conn.execute("UPDATE ia_echanges SET retire=1 WHERE channel_id=? AND corrected_at>=?",
                                       (canal, depuis)).rowcount
            self.conn.commit()
            return n

    def ia_echange_par_message(self, message_id: str) -> sqlite3.Row | None:
        """La réponse de l'IA correspondant à un message du bot (celui auquel on répond avec !correction)."""
        with self._lock:
            return self.conn.execute("SELECT * FROM ia_echanges WHERE message_id=? ORDER BY id DESC LIMIT 1",
                                     (str(message_id),)).fetchone()

    def dernier_ia_echange(self, channel_id: str, max_age_s: int = 600) -> sqlite3.Row | None:
        """La dernière réponse de l'IA dans ce chat (10 min max) : celle que !correction corrige."""
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM ia_echanges WHERE channel_id=? AND created_at>=? ORDER BY id DESC LIMIT 1",
                (str(channel_id), int(time.time()) - max_age_s),
            ).fetchone()

    def corriger_ia_echange(self, echange_id: int, correction: str, par: str, par_id: str = "",
                            message_id: str = "") -> None:
        """message_id : le message « !correction » dans le chat (s'il est supprimé par un modo, la correction est retirée)."""
        with self._lock:
            self.conn.execute(
                "UPDATE ia_echanges SET correction=?, correction_by=?, correction_by_id=?, corrected_at=?, "
                "correction_message_id=?, retire=0 WHERE id=?",
                (correction.strip()[:500], par, str(par_id or ""), int(time.time()), str(message_id or "") or None,
                 int(echange_id)),
            )
            self.conn.commit()

    # --- Corrections (relues par DanTek pour le dataset) ---

    def correction(self, echange_id: int) -> sqlite3.Row | None:
        """L'échange s'il a été corrigé (sinon None)."""
        with self._lock:
            return self.conn.execute("SELECT * FROM ia_echanges WHERE id=? AND correction IS NOT NULL",
                                     (int(echange_id),)).fetchone()

    def nombre_corrections(self, depuis_ts: int) -> int:
        """Corrections faites depuis depuis_ts (tableau de bord de l'admin)."""
        with self._lock:
            return int(self.conn.execute("SELECT COUNT(*) FROM ia_echanges WHERE correction IS NOT NULL AND corrected_at>=?",
                                         (int(depuis_ts),)).fetchone()[0])

    # --- Commandes texte des viewers ---

    def creer_commande(self, nom: str, texte: str, createur: str, createur_id: str, duree_s: int,
                       attente: bool = False, reward_id: str = "", redemption_id: str = "") -> bool:
        """Crée !nom (active tout de suite, ou en attente de validation par DanTek). False si une commande active
        ou en attente porte déjà ce nom (une commande expirée ou refusée peut être reprise)."""
        maintenant = int(time.time())
        with self._lock:
            row = self.conn.execute("SELECT actif, expire_le, statut FROM commandes_perso WHERE nom=?", (nom,)).fetchone()
            if row and (row["statut"] == "attente" or (row["actif"] and row["expire_le"] > maintenant)):
                return False
            self.conn.execute(
                "INSERT OR REPLACE INTO commandes_perso (nom, texte, createur, createur_id, cree_le, expire_le, actif, "
                "utilisations, statut, reward_id, redemption_id) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)",
                (nom, texte, createur, str(createur_id), maintenant, maintenant + int(duree_s), 0 if attente else 1,
                 "attente" if attente else "active", reward_id, redemption_id))
            self.conn.commit()
            return True

    def commande_du_viewer(self, createur_id: str = "", createur: str = "") -> dict | None:
        """Commande active ou en attente d'un viewer (par identifiant Twitch, sinon par pseudo) : une par personne."""
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM commandes_perso WHERE (createur_id=? AND ?<>'' OR createur=? COLLATE NOCASE) "
                "AND (statut='attente' OR (actif=1 AND expire_le>?)) ORDER BY cree_le DESC LIMIT 1",
                (str(createur_id), str(createur_id), str(createur), int(time.time()))).fetchone()
        return dict(row) if row else None

    def accepter_commande(self, nom: str, duree_s: int) -> dict | None:
        """Validation par DanTek : la commande devient active pour duree_s à partir de maintenant."""
        maintenant = int(time.time())
        with self._lock:
            row = self.conn.execute("SELECT * FROM commandes_perso WHERE nom=? AND statut='attente'", (nom,)).fetchone()
            if row is None:
                return None
            self.conn.execute("UPDATE commandes_perso SET statut='active', actif=1, cree_le=?, expire_le=? WHERE nom=?",
                              (maintenant, maintenant + int(duree_s), nom))
            self.conn.commit()
        return dict(row) | {"expire_le": maintenant + int(duree_s)}

    def refuser_commande(self, nom: str) -> dict | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM commandes_perso WHERE nom=? AND statut='attente'", (nom,)).fetchone()
            if row is None:
                return None
            self.conn.execute("UPDATE commandes_perso SET statut='refusee', actif=0 WHERE nom=?", (nom,))
            self.conn.commit()
        return dict(row)

    def commande_active(self, nom: str) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute("SELECT * FROM commandes_perso WHERE nom=? AND actif=1 AND expire_le>?",
                                     (nom, int(time.time()))).fetchone()

    def utiliser_commande(self, nom: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE commandes_perso SET utilisations=utilisations+1 WHERE nom=?", (nom,))
            self.conn.commit()

    def expirer_commandes(self) -> list[dict]:
        """Désactive les commandes arrivées au bout de leur durée ; renvoie celles qui viennent d'expirer."""
        with self._lock:
            rows = self.conn.execute("SELECT * FROM commandes_perso WHERE actif=1 AND expire_le<=?",
                                     (int(time.time()),)).fetchall()
            if rows:
                self.conn.execute("UPDATE commandes_perso SET actif=0 WHERE actif=1 AND expire_le<=?", (int(time.time()),))
                self.conn.commit()
        return [dict(r) for r in rows]

    def liste_commandes(self, toutes: bool = False) -> list[dict]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM commandes_perso " + ("" if toutes else "WHERE actif=1 AND expire_le>? ") +
                "ORDER BY statut='attente' DESC, actif DESC, expire_le DESC", () if toutes else (int(time.time()),)).fetchall()
        return [dict(r) for r in rows]

    def supprimer_commande(self, nom: str) -> bool:
        with self._lock:
            cur = self.conn.execute("UPDATE commandes_perso SET actif=0 WHERE nom=? AND actif=1", (nom,))
            self.conn.commit()
            return cur.rowcount == 1

    def prolonger_commande(self, nom: str, duree_s: int) -> bool:
        """Ajoute du temps (depuis maintenant si elle avait expiré) et la réactive."""
        maintenant = int(time.time())
        with self._lock:
            cur = self.conn.execute(
                "UPDATE commandes_perso SET expire_le=MAX(expire_le, ?)+?, actif=1 WHERE nom=? AND statut='active'",
                (maintenant, int(duree_s), nom))
            self.conn.commit()
            return cur.rowcount == 1

    def corrections_depuis(self, depuis_ts: int, limite: int = 100) -> list[dict]:
        """Corrections faites depuis depuis_ts, les plus récentes d'abord (interface d'admin).

        question : le message du viewer qui a amené la réponse corrigée (pour juger la correction), vide si la
        modération l'a supprimé (masque). retire : la réponse ou la correction a été supprimée par la modération.
        """
        with self._lock:
            rows = self.conn.execute(
                "SELECT e.id, e.viewer, e.messages, e.masque, e.retire, e.answer, e.correction, e.correction_by, e.correction_by_id, "
                "e.corrected_at, e.source "
                "FROM ia_echanges e WHERE e.correction IS NOT NULL AND e.corrected_at>=? "
                "ORDER BY e.corrected_at DESC LIMIT ?", (int(depuis_ts), int(limite))).fetchall()
        corrections = []
        for r in rows:
            c = dict(r)
            messages = c.pop("messages")
            c["masque"], c["retire"] = bool(c["masque"]), bool(c["retire"])
            c["question"] = "" if c["masque"] else message_du_viewer(messages)
            corrections.append(c)
        return corrections

    def echanges_recents(self, limite: int = 30) -> list[dict]:
        """Dernières réponses de l'IA (sans le prompt complet) : question vue côté viewer, réponse, correction."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT id, created_at, viewer, source, model, answer, correction, correction_by, latency_ms "
                "FROM ia_echanges ORDER BY id DESC LIMIT ?", (int(limite),)).fetchall()
        return [dict(r) for r in rows]

    def ia_echanges_depuis(self, since_ts: int) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM ia_echanges WHERE created_at>=? ORDER BY id", (int(since_ts),)).fetchall()

    def last_roles(self, viewer_id: str) -> tuple[set[str], int]:
        """Rôles et mois d'abonnement du dernier message connu du viewer (pour un viewer mentionné)."""
        with self._lock:
            row = self.conn.execute(
                "SELECT roles, sub_months FROM chat_messages WHERE viewer_id=? AND is_bot=0 ORDER BY id DESC LIMIT 1",
                (str(viewer_id),),
            ).fetchone()
        if not row:
            return set(), 0
        return set(filter(None, (row["roles"] or "").split(","))), int(row["sub_months"] or 0)

    def display_name(self, viewer_id: str) -> str | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT viewer FROM chat_messages WHERE viewer_id=? ORDER BY id DESC LIMIT 1", (str(viewer_id),)
            ).fetchone()
        return row["viewer"] if row else None

    def get_follow(self, viewer_id: str) -> tuple[str | None, int] | None:
        """(date de follow ISO ou None = ne suit pas, vérifié à) ; None si jamais vérifié."""
        with self._lock:
            row = self.conn.execute(
                "SELECT followed_at, checked_at FROM viewer_follows WHERE viewer_id=?", (str(viewer_id),)
            ).fetchone()
        return (row["followed_at"], row["checked_at"]) if row else None

    def set_follow(self, viewer_id: str, followed_at: str | None) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO viewer_follows (viewer_id, followed_at, checked_at) VALUES (?, ?, ?) "
                "ON CONFLICT(viewer_id) DO UPDATE SET followed_at=excluded.followed_at, checked_at=excluded.checked_at",
                (str(viewer_id), followed_at, int(time.time())),
            )
            self.conn.commit()

    # --- anniversaires ---

    def noter_anniversaire(self, viewer_id: str, viewer: str, jour: int, mois: int) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO anniversaires (viewer_id, viewer, jour, mois, note_le) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(viewer_id) DO UPDATE SET viewer=excluded.viewer, jour=excluded.jour, mois=excluded.mois, "
                "note_le=excluded.note_le",
                (str(viewer_id), str(viewer), int(jour), int(mois), int(time.time())),
            )
            self.conn.commit()

    def anniversaire(self, viewer_id: str) -> tuple[int, int] | None:
        """(jour, mois) noté par le viewer, ou None."""
        with self._lock:
            row = self.conn.execute("SELECT jour, mois FROM anniversaires WHERE viewer_id=?", (str(viewer_id),)).fetchone()
        return (row["jour"], row["mois"]) if row else None

    def effacer_anniversaire(self, viewer_id: str) -> bool:
        with self._lock:
            n = self.conn.execute("DELETE FROM anniversaires WHERE viewer_id=?", (str(viewer_id),)).rowcount
            self.conn.commit()
        return n > 0

    def marquer_fete(self, viewer_id: str, genre: str, cle: str) -> bool:
        """Note un anniversaire fêté ; False s'il l'avait déjà été (on ne le fête qu'une fois)."""
        with self._lock:
            n = self.conn.execute(
                "INSERT OR IGNORE INTO anniversaires_fetes (viewer_id, genre, cle, fete_le) VALUES (?, ?, ?, ?)",
                (str(viewer_id), str(genre), str(cle), int(time.time())),
            ).rowcount
            self.conn.commit()
        return n > 0

    # --- anti-refollow : un viewer qui se désabonne puis se réabonne ne repasse pas dans l'alerte ni « dernier follow » ---

    def follows_vus_vide(self) -> bool:
        with self._lock:
            return self.conn.execute("SELECT 1 FROM follows_vus LIMIT 1").fetchone() is None

    def follow_deja_vu(self, viewer_id: str) -> bool:
        with self._lock:
            return self.conn.execute("SELECT 1 FROM follows_vus WHERE viewer_id=?", (str(viewer_id),)).fetchone() is not None

    def noter_follow_vu(self, viewer_id: str) -> bool:
        """Retient un follower. True si c'est la première fois qu'on le voit (vrai nouveau follow)."""
        with self._lock:
            cur = self.conn.execute("INSERT OR IGNORE INTO follows_vus (viewer_id, vu_le) VALUES (?, ?)",
                                    (str(viewer_id), int(time.time())))
            self.conn.commit()
            return cur.rowcount == 1

    def noter_follows_vus(self, viewer_ids) -> int:
        """Retient plusieurs followers d'un coup (remplissage initial) ; renvoie le nombre de nouveaux."""
        maintenant = int(time.time())
        with self._lock:
            avant = self.conn.total_changes
            self.conn.executemany("INSERT OR IGNORE INTO follows_vus (viewer_id, vu_le) VALUES (?, ?)",
                                  [(str(v), maintenant) for v in viewer_ids])
            self.conn.commit()
            return self.conn.total_changes - avant

    def upsert_fact(self, key: str, value: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO channel_facts (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self.conn.commit()

    def facts_text(self) -> str:
        with self._lock:
            rows = self.conn.execute(
                "SELECT key, value FROM channel_facts"
            ).fetchall()
        return "\n".join(f" - {r['key']} : {r['value']}" for r in rows)

    def set_viewer_facts(self, viewer_id: str, viewer: str, facts: str) -> None:
        facts = (facts or "").strip()[:1000]
        now = int(time.time())
        with self._lock:
            self.conn.execute(
                "INSERT INTO viewer_memory (viewer_id, viewer, facts, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(viewer_id) DO UPDATE SET "
                "viewer=excluded.viewer, facts=excluded.facts, updated_at=excluded.updated_at",
                (str(viewer_id), str(viewer), facts, now),
            )
            self.conn.commit()

    def get_viewer_facts(self, viewer_id: str) -> str:
        with self._lock:
            row = self.conn.execute(
                "SELECT facts FROM viewer_memory WHERE viewer_id=?", (str(viewer_id),)
            ).fetchone()
        return (row["facts"] if row else "") or ""

    def log_chat_message(self, channel_id: str, viewer_id: str, viewer: str, text: str) -> None:
        text = (text or "").strip()[:500]
        if not text:
            return
        now = int(time.time())
        with self._lock:
            self.conn.execute(
                "INSERT INTO chat_messages (channel_id, viewer_id, viewer, text, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (str(channel_id or ""), str(viewer_id or ""), str(viewer or "viewer"), text, now),
            )
            self.conn.commit()
    
    def recent_chat_text(self, channel_id: str, limit: int = 20) -> str:
        limit = max(1, min(int(limit or 20), 20))
        with self._lock:
            rows = self.conn.execute(
                "SELECT viewer, text FROM chat_messages "
                "WHERE channel_id=? "
                "ORDER BY id DESC LIMIT ?",
                (str(channel_id or ""), limit),
            ).fetchall()
        lines = []
        for r in reversed(rows):
            v = (r["viewer"] or "viewer").strip()[:40]
            t = (r["text"] or "").strip()[:120]
            if t:
                lines.append(f"{v}: {t}")
        return "\n".join(lines)[:800]

    def search_chat(self, query: str, limit: int = 10) -> list[str]:
        query = (query or "").strip()[:100]
        if not query:
            return []
        limit = max(1, min(int(limit or 10), 20))
        with self._lock:
            rows = self.conn.execute(
                "SELECT viewer, text FROM chat_messages "
                "WHERE text LIKE ? ORDER BY id DESC LIMIT ?",
                (f"%{query}%", limit),
            ).fetchall()
        return [f"{(r['viewer'] or 'viewer')}: {(r['text'] or '')[:160]}" for r in rows]

    def log_exchange(self, viewer_id: str, viewer: str, question: str, answer: str) -> None:
        question = (question or "").strip()[:500]
        answer = (answer or "").strip()[:500]
        now = int(time.time())
        with self._lock:
            self.conn.execute(
                "INSERT INTO ai_conversations (viewer_id, viewer, question, answer, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (str(viewer_id), str(viewer), question, answer, now),
            )
            self.conn.commit()

    def recent_exchanges(self, viewer_id: str, limit: int = 20) -> list[str]:
        limit = max(1, min(int(limit or 20), 50))
        with self._lock:
            rows = self.conn.execute(
                "SELECT viewer, question, answer FROM ai_conversations "
                "WHERE viewer_id=? ORDER BY created_at DESC LIMIT ?",
                (str(viewer_id), limit),
            ).fetchall()
        return [f"{r['viewer']} a demandé : {r['question']} -> {r['answer']}" for r in reversed(rows)]

    def close(self) -> None:
        try:
            with self._lock:
                self.conn.close()
        except Exception:
            pass
