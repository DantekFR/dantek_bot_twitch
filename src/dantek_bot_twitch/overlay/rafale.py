"""Rafale de Cheer (18/12 : un viewer, ~140 Cheer de 10 à la suite = ~140 alertes, live arrêté 10 min).

Le premier Cheer d'un viewer s'affiche tout de suite. Les suivants, tant qu'il continue (moins de CALME secondes entre
deux Cheer), sont cumulés : une seule alerte « +N bits » quand il s'arrête, ou au plus tard toutes les MAX_ATTENTE
secondes pendant une longue rafale. Les Cheer de viewers différents ne se mélangent jamais.
"""

import asyncio
import logging
import time
from dataclasses import dataclass

LOGGER = logging.getLogger("Rafale")

CALME = 20.0        # secondes sans Cheer du même viewer = fin de rafale
MAX_ATTENTE = 60.0  # pendant une rafale, une alerte cumulée au moins toutes les 60 s


@dataclass
class _Groupe:
    nom: str
    dernier: float      # heure du dernier Cheer
    cumul: int = 0      # bits pas encore affichés
    nb: int = 0         # Cheer pas encore affichés
    debut: float = 0.0  # heure du premier Cheer pas encore affiché


class RafaleBits:
    def __init__(self, emettre, calme: float = CALME, max_attente: float = MAX_ATTENTE, horloge=time.monotonic):
        """emettre(nom, bits, nb_cheer) : affiche une alerte bits."""
        self.emettre, self.calme, self.max_attente, self.horloge = emettre, calme, max_attente, horloge
        self.groupes: dict[str, _Groupe] = {}
        self._tache: asyncio.Task | None = None

    def cheer(self, cle: str, nom: str, bits: int) -> None:
        maintenant = self.horloge()
        g = self.groupes.get(cle)
        if g is None:   # premier Cheer (ou première fois depuis le calme) : alerte tout de suite
            self.groupes[cle] = _Groupe(nom=nom, dernier=maintenant)
            self.emettre(nom, bits, 1)
        else:
            if g.nb == 0:
                g.debut = maintenant
            g.cumul, g.nb, g.dernier, g.nom = g.cumul + bits, g.nb + 1, maintenant, nom
        self._demarrer()

    def tic(self) -> None:
        """Émet les rafales finies ou trop longues, oublie les viewers calmes. Appelé chaque seconde."""
        maintenant = self.horloge()
        for cle, g in list(self.groupes.items()):
            calme = maintenant - g.dernier >= self.calme
            if g.nb and (calme or maintenant - g.debut >= self.max_attente):
                LOGGER.info("Rafale de %s : %d bits en %d Cheer", g.nom, g.cumul, g.nb)
                self.emettre(g.nom, g.cumul, g.nb)
                g.cumul, g.nb = 0, 0
            if calme and not g.nb:
                del self.groupes[cle]

    def _demarrer(self) -> None:
        if self._tache is None or self._tache.done():
            try:
                self._tache = asyncio.get_running_loop().create_task(self._boucle())
            except RuntimeError:   # pas de boucle (tests) : tic() appelé à la main
                self._tache = None

    async def _boucle(self) -> None:
        while self.groupes:
            await asyncio.sleep(1.0)
            try:
                self.tic()
            except Exception:
                LOGGER.exception("Rafale de Cheer")
