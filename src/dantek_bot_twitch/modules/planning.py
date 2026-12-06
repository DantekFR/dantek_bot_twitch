"""Planning des lives : commande !planning et ligne « {planning} » des faits de Dantekos (demande de DanTek, 02/12 et
06/12/2026 : « le planning du bot avec les projets et jeux en cours, mis à jour chaque semaine ou dès qu'on finit un
projet » ; l'IA s'en sert aussi pour ses réponses).

Une seule source : la section [planning] de config/chaine.toml. !planning la relit à chaque commande ; les faits de
l'IA sont lus au démarrage du bot (une mise à jour = un redémarrage, fait par le déploiement). Seulement les lives,
aucun autre horaire. Heures données avec « vers » : DanTek lance parfois plus tôt ou plus tard.
"""

import logging
import tomllib
from pathlib import Path

LOGGER = logging.getLogger("Planning")
ABREGES = {"lundi": "lun.", "mardi": "mar.", "mercredi": "mer.", "jeudi": "jeu.", "vendredi": "ven.",
           "samedi": "sam.", "dimanche": "dim."}
LIMITE = 450  # longueur d'un message de chat envoyé par le bot


def lives(section: dict | None) -> list[dict]:
    return [l for l in (section or {}).get("lives", [])
            if isinstance(l, dict) and str(l.get("jour", "")).strip() and str(l.get("quoi", "")).strip()]


def _ligne(l: dict, abrege: bool) -> str:
    jour = str(l["jour"]).strip()
    if abrege:
        jour = ABREGES.get(jour.lower(), jour)
    heure = str(l.get("heure", "")).strip()
    return f"{jour}{' ' + heure if heure else ''} : {str(l['quoi']).strip()}"


def texte_chat(section: dict | None) -> str | None:
    """Réponse de !planning, ou None s'il n'y a aucun live."""
    ls = lives(section)
    if not ls:
        return None
    horaire = str(section.get("horaire", "")).strip()
    note = str(section.get("note", "")).strip()
    message = (f"Planning des lives{' (' + horaire + ')' if horaire else ''} : "
               + " · ".join(_ligne(l, True) for l in ls) + (f" — {note}" if note else ""))
    return message if len(message) <= LIMITE else message[: LIMITE - 1] + "…"


def fait(section: dict | None) -> str:
    """Phrase donnée à l'IA (bloc des faits), vide s'il n'y a aucun live."""
    ls = lives(section)
    if not ls:
        return ""
    horaire = str(section.get("horaire", "")).strip()
    note = str(section.get("note", "")).strip()
    return (f"Planning des lives{' (' + horaire + ')' if horaire else ''} : "
            + " ; ".join(_ligne(l, False) for l in ls) + "." + (f" {note}" if note else ""))


def lire(path: Path) -> dict | None:
    """Section [planning] de chaine.toml (None si le fichier manque ou est illisible)."""
    try:
        return tomllib.loads(path.read_text(encoding="utf-8")).get("planning")
    except FileNotFoundError:
        return None
    except (OSError, tomllib.TOMLDecodeError) as exc:
        LOGGER.warning("Planning illisible (%s) : %s", path, exc)
        return None
