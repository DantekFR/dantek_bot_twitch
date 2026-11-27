"""Écrit les résumés de fin de live dans la base du bot (table viewer_memory), avec une sauvegarde des anciens.

  uv run python scripts/appliquer_resumes.py resumes.json
resumes.json : {"resumes": [{"viewer_id": "...", "nom": "...", "resume": "..."}]}
Un résumé vide n'efface pas l'ancien (le modèle n'a rien trouvé de nouveau). Le bot en marche lit la base à chaque
réponse : pas besoin de le relancer.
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
db = Database(data / "dantek_bot.db")

sauvegarde = {}
ecrits = 0
for r in resumes:
    texte = " ".join(str(r.get("resume") or "").split())
    if not texte:
        continue
    sauvegarde[r["viewer_id"]] = db.get_viewer_facts(r["viewer_id"])
    db.set_viewer_facts(r["viewer_id"], r.get("nom") or "viewer", texte)
    ecrits += 1
(data / "resumes_sauvegardes").mkdir(exist_ok=True)
(data / "resumes_sauvegardes" / f"avant_{time.strftime('%Y%m%d_%H%M%S')}.json").write_text(
    json.dumps(sauvegarde, ensure_ascii=False, indent=1), encoding="utf-8")
db.close()
print(f"{ecrits} résumés écrits ({len(resumes) - ecrits} sans changement)")
