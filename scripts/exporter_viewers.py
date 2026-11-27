"""Exporte, pour les résumés de fin de live, les messages de chaque viewer qui a écrit depuis une date.

Tourne sur la machine du bot (lecture seule de la base). Le JSON part ensuite sur le PC qui fait les résumés.
  uv run python scripts/exporter_viewers.py sortie.json --depuis 0            # tout l'historique
  uv run python scripts/exporter_viewers.py sortie.json --depuis 1764230400   # viewers actifs depuis ce moment
Exclut le streamer et le bot. Un viewer doit avoir au moins --min-messages messages au total.
"""

import argparse
import json
import os
import sqlite3
import time
from pathlib import Path

from dotenv import load_dotenv

from dantek_bot_twitch.config import ROOT

p = argparse.ArgumentParser()
p.add_argument("sortie")
p.add_argument("--depuis", type=int, default=0, help="horodatage Unix : viewers ayant écrit depuis")
p.add_argument("--min-messages", type=int, default=3)
p.add_argument("--max-messages", type=int, default=200, help="derniers messages gardés par viewer")
a = p.parse_args()

load_dotenv()
owner, bot_id = os.environ["OWNER_ID"], os.environ["BOT_ID"]
db = Path(os.getenv("DATA_DIR", ROOT / "data")) / "dantek_bot.db"
c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
c.row_factory = sqlite3.Row

# comptes de bots : pas de résumé (VIEWERS_EXCLUS dans .env pour en ajouter)
BOTS = {"wizebot", "nightbot", "streamelements", "moobot", "streamlabs", "fossabot", "soundalerts", "sery_bot",
        "botrixoficial", "dantekos_bot", "commanderroot", "streamstickers"} | {
    b.strip().lower() for b in os.getenv("VIEWERS_EXCLUS", "").split(",") if b.strip()}

actifs = [r["viewer_id"] for r in c.execute(
    "SELECT viewer_id FROM chat_messages WHERE is_bot=0 AND viewer_id NOT IN ('', ?, ?) "
    "GROUP BY viewer_id HAVING MAX(created_at) >= ? AND COUNT(*) >= ?", (owner, bot_id, a.depuis, a.min_messages))]

out = []
for vid in actifs:
    msgs = c.execute("SELECT viewer, text, created_at FROM chat_messages WHERE viewer_id=? AND is_bot=0 "
                     "ORDER BY id DESC LIMIT ?", (vid, a.max_messages)).fetchall()
    if (msgs[0]["viewer"] or "").lower() in BOTS:
        continue
    mem = c.execute("SELECT facts FROM viewer_memory WHERE viewer_id=?", (vid,)).fetchone()
    questions = c.execute("SELECT question FROM ai_conversations WHERE viewer_id=? ORDER BY created_at DESC LIMIT 30",
                          (vid,)).fetchall()
    out.append({
        "viewer_id": vid,
        "nom": msgs[0]["viewer"],
        "ancien_resume": (mem["facts"] if mem else "") or "",
        "messages": [m["text"] for m in reversed(msgs)],
        "dates": [time.strftime("%Y-%m-%d", time.localtime(m["created_at"])) for m in reversed(msgs)],
        "questions_au_bot": [q["question"] for q in reversed(questions)],
        "premier": time.strftime("%Y-%m-%d", time.localtime(min(m["created_at"] for m in msgs))),
        "dernier": time.strftime("%Y-%m-%d", time.localtime(max(m["created_at"] for m in msgs))),
    })
Path(a.sortie).write_text(json.dumps({"exporte_le": int(time.time()), "viewers": out}, ensure_ascii=False, indent=1),
                          encoding="utf-8")
print(f"{len(out)} viewers exportés -> {a.sortie}")
