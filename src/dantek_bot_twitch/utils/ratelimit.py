"""Délais anti-spam par viewer (votes, corrections). Le streamer n'y est pas soumis ; les modos et VIP, si."""

import time


class Delai:
    """Un viewer ne peut refaire l'action qu'après `secondes`. Un seul avertissement par attente (pas de spam du bot)."""

    def __init__(self, secondes: float, horloge=time.monotonic) -> None:
        self.secondes = float(secondes)
        self._horloge = horloge
        self._dernier: dict[str, float] = {}
        self._averti: set[str] = set()

    def restant(self, viewer_id: str) -> float:
        t = self._dernier.get(str(viewer_id))
        if t is None:
            return 0.0
        return max(0.0, self.secondes - (self._horloge() - t))

    def essayer(self, viewer_id: str, roles: set[str] | None = None) -> tuple[bool, bool]:
        """(autorisé, avertir). Autorisé : l'action est comptée et le délai repart. Sinon `avertir` n'est vrai
        qu'à la première tentative de l'attente en cours."""
        vid = str(viewer_id)
        if roles and "broadcaster" in roles:
            return True, False
        if self.restant(vid) > 0:
            avertir = vid not in self._averti
            self._averti.add(vid)
            return False, avertir
        self._dernier[vid] = self._horloge()
        self._averti.discard(vid)
        return True, False

    def annuler(self, viewer_id: str) -> None:
        """L'action n'a pas compté (vote invalide…) : le viewer peut réessayer tout de suite."""
        self._dernier.pop(str(viewer_id), None)
        self._averti.discard(str(viewer_id))


def en_clair(secondes: float) -> str:
    s = int(secondes + 0.999)
    return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"
