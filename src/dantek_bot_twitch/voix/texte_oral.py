"""Texte envoyé à la voix du bot : ce qu'un humain dirait à voix haute, pas une lecture caractère par caractère.

Cas vus en live :
- 30/11 : « aaaaaaaa… » (plus de 100 lettres) lu tel quel : la voix part en « bruit de bateau » ;
- 02/12 : « PewPewPew » envoyé 28 fois : il faut l'imiter comme un humain, « Pew Pew Pew », pas tout lire.
Le texte affiché à l'écran ne passe pas par ici : il reste celui du viewer.
"""

import re

MAX_REPETITIONS = 3      # au-delà, une répétition n'apporte plus rien à l'oral
MAX_N_GRAMME = 4         # séries de 1 à 4 mots répétées (« lol mdr lol mdr… »)
MOT_MAX = 30             # un « mot » plus long est du tapage au clavier : coupé

_LETTRES = re.compile(r"(\D)\1{%d,}" % MAX_REPETITIONS)   # pas les chiffres : « 1000000 » reste tel quel
_MOTIF = re.compile(r"(.{2,}?)\1{2,}", re.IGNORECASE | re.DOTALL)


def _cle(mot: str) -> str:
    """Comparaison des mots : sans casse ni ponctuation autour (« Pew », « pew! » = même mot)."""
    return re.sub(r"^\W+|\W+$", "", mot).casefold() or mot


def _deplier(mot: str) -> list[str]:
    """« PewPewPew » -> [Pew, Pew, Pew] ; « hahahaha » -> [ha, ha, ha] (motif répété au moins 3 fois)."""
    m = _MOTIF.fullmatch(mot)
    if not m:
        return [mot]
    motif = m.group(1)
    return [motif] * min(MAX_REPETITIONS, len(mot) // len(motif))


def _limiter_series(mots: list[str]) -> list[str]:
    """Une même suite de 1 à 4 mots répétée d'affilée : gardée 3 fois au plus."""
    for n in range(1, MAX_N_GRAMME + 1):
        out, i = [], 0
        while i < len(mots):
            bloc = [_cle(m) for m in mots[i:i + n]]
            if len(bloc) < n:
                out.extend(mots[i:]); break
            k = 1
            while [_cle(m) for m in mots[i + k * n:i + (k + 1) * n]] == bloc:
                k += 1
            out.extend(mots[i:i + n * min(k, MAX_REPETITIONS)])
            i += n * k
        mots = out
    return mots


def texte_pour_la_voix(texte: str) -> str:
    """Ramène un texte à ce qu'un humain lirait : lettres et ponctuation répétées réduites à 3, motifs collés
    dépliés (« PewPewPew »), séries de mots répétées limitées à 3, mots interminables coupés."""
    texte = _LETTRES.sub(lambda m: m.group(1) * MAX_REPETITIONS, texte or "")
    mots = [p for mot in texte.split() for p in _deplier(mot)]
    mots = [m if len(m) <= MOT_MAX else m[:MOT_MAX] for m in mots]
    return " ".join(_limiter_series(mots))
