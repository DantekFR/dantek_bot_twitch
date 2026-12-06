"""Exporte les réponses de l'IA (prompt exact + réponse + correction éventuelle) pour la boucle d'apprentissage.

  uv run python scripts/exporter_echanges.py sortie.json --depuis <horodatage Unix>
Le JSON part sur le PC (relecture par le gros modèle, revue par DanTek). Données des viewers : à ne jamais
pousser telles quelles dans un dépôt public.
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
p.add_argument("--depuis", type=int, default=0)
a = p.parse_args()
load_dotenv()
db = Path(os.getenv("DATA_DIR", ROOT / "data")) / "dantek_bot.db"
c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
c.row_factory = sqlite3.Row
try:
    rows = c.execute("SELECT * FROM ia_echanges WHERE created_at>=? ORDER BY id", (a.depuis,)).fetchall()
except sqlite3.OperationalError:  # table pas encore créée (bot jamais lancé avec cette version)
    rows = []
out = [{
    "id": r["id"], "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(r["created_at"])), "source": r["source"],
    "viewer": r["viewer"], "model": r["model"], "messages": json.loads(r["messages"]), "answer": r["answer"],
    "latency_ms": r["latency_ms"], "correction": r["correction"], "correction_by": r["correction_by"],
} for r in rows]
Path(a.sortie).write_text(json.dumps({"exporte_le": int(time.time()), "echanges": out}, ensure_ascii=False, indent=1),
                          encoding="utf-8")
print(f"{len(out)} échanges exportés ({sum(1 for e in out if e['correction'])} corrigés avec !correction) -> {a.sortie}")
