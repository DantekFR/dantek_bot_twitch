"""Écrit les résumés de fin de live dans la base du bot (table viewer_memory), avec une sauvegarde des anciens.

  uv run python scripts/appliquer_resumes.py resumes.json [--remplacer]
resumes.json : {"resumes": [{"viewer_id": "...", "nom": "...", "resume": "..."}]}
Sans --remplacer, un résumé vide n'efface pas l'ancien. Avec --remplacer (mémoire datée du PC, qui fait foi),
un résumé vide efface l'ancien (faits ponctuels expirés, plus rien de notable). Le bot en marche lit la base à
chaque réponse : pas besoin de le relancer.
"""

import json
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

from dantek_bot_twitch.config import ROOT
from dantek_bot_twitch.modules.storage import Database

load_dotenv()
data = Path(os.getenv("DATA_DIR", ROOT / "data"))
resumes = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))["resumes"]
remplacer = "--remplacer" in sys.argv[2:]
db = Database(data / "dantek_bot.db")

sauvegarde = {}
ecrits = effaces = 0
for r in resumes:
    texte = " ".join(str(r.get("resume") or "").split())
    ancien = db.get_viewer_facts(r["viewer_id"])
    if texte == ancien or (not texte and (not remplacer or not ancien)):
        continue
    sauvegarde[r["viewer_id"]] = ancien
    db.set_viewer_facts(r["viewer_id"], r.get("nom") or "viewer", texte)
    if texte:
        ecrits += 1
    else:
        effaces += 1
(data / "resumes_sauvegardes").mkdir(exist_ok=True)
(data / "resumes_sauvegardes" / f"avant_{time.strftime('%Y%m%d_%H%M%S')}.json").write_text(
    json.dumps(sauvegarde, ensure_ascii=False, indent=1), encoding="utf-8")
db.close()
print(f"{ecrits} résumés écrits, {effaces} effacés, {len(resumes) - ecrits - effaces} sans changement")
