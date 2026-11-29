"""Agent de la voix : le bouton « Lancer / Arrêter la voix » du panneau du bot (/admin) passe par ce petit programme.

Il tourne sur la machine du serveur de voix (outils_pc/serveur_tts) et écoute sur 127.0.0.1:8180 seulement.
  - Tout sur un seul ordinateur : rien d'autre à faire, le bot le joint sur http://127.0.0.1:8180.
  - Bot sur une autre machine : AGENT_VOIX_SSH=<hôte SSH de la machine du bot> ; l'agent garde un tunnel
    (ssh -R 8180) pour que le bot le joigne sur son propre 127.0.0.1:8180. Rien n'est ouvert sur le réseau.

Ce qu'il lance (variables d'environnement, ou valeurs par défaut ci-dessous) :
  AGENT_VOIX_LANCER   commande qui démarre le serveur de voix (et rend la main)
  AGENT_VOIX_ARRETER  commande qui l'arrête
  TTS_URL             adresse du serveur de voix, pour savoir s'il tourne (http://127.0.0.1:8179)

  GET  /etat     {"serveur": true|false, "action": null|"lancer"|"arreter", "depuis": ts, "resultat": "..."}
  POST /lancer   POST /arreter

Lancer sans fenêtre (Windows) : pythonw agent_voix.py ; Linux : python3 agent_voix.py &
Un seul exemplaire à la fois. Journal : agent_voix.log à côté de ce script.
"""

import json
import logging
import os
import shlex
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ICI = Path(__file__).parent
PORT = int(os.getenv("AGENT_VOIX_PORT", "8180"))
TTS_URL = os.getenv("TTS_URL", "http://127.0.0.1:8179").rstrip("/")
SSH = os.getenv("AGENT_VOIX_SSH", "")
WINDOWS = sys.platform == "win32"
SANS_FENETRE = 0x08000000 if WINDOWS else 0  # CREATE_NO_WINDOW

# Par défaut : le serveur de voix de ce dépôt, lancé dans WSL (Windows) ou directement (Linux)
_SERVEUR = (ICI / "serveur_tts").resolve()
if WINDOWS:
    _DEFAUT_LANCER = f'powershell -NoProfile -ExecutionPolicy Bypass -File "{ICI / "voix_bot.ps1"}"'
    _DEFAUT_ARRETER = f'powershell -NoProfile -ExecutionPolicy Bypass -File "{ICI / "voix_bot.ps1"}" -Arreter'
else:
    _DEFAUT_LANCER = f'sh -c "nohup {_SERVEUR / "lancer.sh"} >/dev/null 2>&1 &"'
    _DEFAUT_ARRETER = "pkill -f serveur_tts.py"
LANCER = os.getenv("AGENT_VOIX_LANCER", _DEFAUT_LANCER)
ARRETER = os.getenv("AGENT_VOIX_ARRETER", _DEFAUT_ARRETER)

logging.basicConfig(filename=ICI / "agent_voix.log", level=logging.INFO,
                    format="[%(asctime)s] %(message)s", encoding="utf-8")
LOG = logging.getLogger()

ETAT = {"action": None, "depuis": 0.0, "resultat": ""}
VERROU = threading.Lock()


def serveur_en_marche() -> bool:
    try:
        with urllib.request.urlopen(f"{TTS_URL}/", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def executer(action: str) -> None:
    commande = LANCER if action == "lancer" else ARRETER
    LOG.info("Panneau : %s la voix (%s)", "lance" if action == "lancer" else "arrête", commande)
    # sortie dans un fichier, pas un tuyau : un serveur lancé par la commande en hériterait,
    # et on attendrait sa fin (jamais) au lieu de celle de la commande
    fichier = ICI / "agent_voix_derniere.txt"
    try:
        with open(fichier, "wb") as f:
            p = subprocess.run(commande if WINDOWS else shlex.split(commande), stdout=f, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, timeout=180, creationflags=SANS_FENETRE)
        ETAT["resultat"] = " ".join(fichier.read_bytes().decode("utf-8", "replace").split())[-300:]
        LOG.info("%s terminé (code %s) : %s", action, p.returncode, ETAT["resultat"])
    except Exception as exc:
        ETAT["resultat"] = f"erreur : {exc}"
        LOG.error("%s : %s", action, exc)
    finally:
        if action == "lancer":  # le serveur met ~30 s à charger le modèle : on attend qu'il réponde
            fin = time.time() + 120
            while time.time() < fin and not serveur_en_marche():
                time.sleep(3)
        with VERROU:
            ETAT["action"] = None


class Requetes(BaseHTTPRequestHandler):
    def log_message(self, *a):  # pas de journal d'accès (le panneau interroge souvent)
        pass

    def _json(self, code: int, data: dict) -> None:
        corps = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def do_GET(self):
        if self.path.rstrip("/") != "/etat":
            return self._json(404, {"erreur": "inconnu"})
        self._json(200, {"serveur": serveur_en_marche(), "action": ETAT["action"], "depuis": ETAT["depuis"],
                         "resultat": ETAT["resultat"]})

    def do_POST(self):
        action = self.path.strip("/")
        if action not in ("lancer", "arreter"):
            return self._json(404, {"erreur": "inconnu"})
        with VERROU:
            if ETAT["action"]:
                return self._json(409, {"erreur": f"déjà en cours : {ETAT['action']}"})
            ETAT.update(action=action, depuis=time.time(), resultat="")
        threading.Thread(target=executer, args=(action,), daemon=True).start()
        self._json(202, {"ok": True, "action": action})


def tunnel() -> None:
    """Garde ouvert ssh -R vers la machine du bot (relancé s'il tombe : machine éteinte, Wi-Fi coupé…)."""
    while True:
        p = subprocess.Popen(["ssh", "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
                              "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
                              "-R", f"{PORT}:127.0.0.1:{PORT}", SSH],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=SANS_FENETRE)
        LOG.info("Tunnel vers %s ouvert (pid %s)", SSH, p.pid)
        p.wait()
        LOG.info("Tunnel fermé (code %s), nouvel essai dans 20 s", p.returncode)
        time.sleep(20)


def un_seul_exemplaire():
    """Garde un verrou tant que l'agent tourne ; renvoie None si un autre agent tourne déjà."""
    if WINDOWS:
        import ctypes

        m = ctypes.windll.kernel32.CreateMutexW(None, False, "DantekAgentVoix")
        return None if ctypes.windll.kernel32.GetLastError() == 183 else m
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.bind("\0dantek_agent_voix")  # socket abstraite : libérée à la fin du processus
        return s
    except OSError:
        return None


def main() -> None:
    verrou = un_seul_exemplaire()
    if verrou is None:
        sys.exit(0)
    if SSH:
        threading.Thread(target=tunnel, daemon=True).start()
    serveur = ThreadingHTTPServer(("127.0.0.1", PORT), Requetes)
    LOG.info("Agent voix prêt sur 127.0.0.1:%d (tunnel : %s)", PORT, SSH or "aucun, tout sur cet ordinateur")
    serveur.serve_forever()


if __name__ == "__main__":
    main()
