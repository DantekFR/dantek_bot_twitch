"""Viewers cités dans un message SANS « @ » : pseudo écrit tel quel (« pixel_nomadetv »), dit à voix haute et
retranscrit (« Pixel Nomade TV »), ou surnom donné par le streamer (config/surnoms.toml, non versionné).

Sert à donner à l'IA le profil (résumé de fin de live, dernier passage…) des viewers dont on parle, pas seulement
de celui qui pose la question. Les @mentions restent gérées à part (repondeur.MENTION_RE).
"""

import re
import unicodedata

SUFFIXES = ("officiel", "twitch", "live", "tv", "yt", "fr")
LONGUEUR_MIN = 5      # en dessous, trop de faux positifs (« kiwi », « pix »…) : passer par les surnoms
MAX_CITES = 3


def _sans_accents(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))


def compact(texte: str) -> str:
    """« Pixel Nomade TV ! » -> « pixelnomadetv » (minuscules, sans accents, lettres et chiffres seulement)."""
    return re.sub(r"[^a-z0-9]", "", _sans_accents(texte).lower())


def mots(texte: str) -> str:
    """« Tu salues Kiwi, s'il te plaît » -> « tu salues kiwi s il te plait » (pour les surnoms)."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", _sans_accents(texte).lower()).split())


def cles(pseudo: str) -> set[str]:
    """Formes reconnues d'un pseudo : complet compacté, et sans suffixe ni chiffres finaux
    (« pixel_nomadetv » -> {« pixelnomadetv », « pixelnomade »} ; « moustik42 » -> {…, « moustik »})."""
    plein = compact(pseudo)
    racine = plein
    change = True
    while change:
        change = False
        sans_chiffres = racine.rstrip("0123456789")
        if sans_chiffres != racine and len(sans_chiffres) >= LONGUEUR_MIN:
            racine, change = sans_chiffres, True
        for s in SUFFIXES:
            if racine.endswith(s) and len(racine) - len(s) >= LONGUEUR_MIN:
                racine, change = racine[: -len(s)], True
                break
    return {k for k in (plein, racine) if len(k) >= LONGUEUR_MIN}


def viewers_cites(message: str, connus: list[tuple[str, str]], surnoms: dict[str, str] | None = None,
                  exclus: set[str] | None = None, maximum: int = MAX_CITES) -> list[tuple[str, str]]:
    """Viewers (viewer_id, pseudo) cités dans le message, dans l'ordre où ils apparaissent.

    connus : (viewer_id, pseudo) des viewers déjà vus dans le chat ; surnoms : {surnom: pseudo} ;
    exclus : viewer_id à ignorer (l'auteur, le streamer, le bot)."""
    exclus = exclus or set()
    texte_compact, texte_mots = compact(message), f" {mots(message)} "
    par_pseudo = {p.lower(): (vid, p) for vid, p in connus}
    trouves: dict[str, tuple[int, str]] = {}   # viewer_id -> (position, pseudo)

    def retenir(vid, pseudo, pos):
        if vid in exclus or pos < 0:
            return
        if vid not in trouves or pos < trouves[vid][0]:
            trouves[vid] = (pos, pseudo)

    for vid, pseudo in connus:
        for k in cles(pseudo):
            retenir(vid, pseudo, texte_compact.find(k))
    for surnom, pseudo in (surnoms or {}).items():
        cible = par_pseudo.get(str(pseudo).lower())
        s = mots(str(surnom))
        if cible and s:
            i = texte_mots.find(f" {s} ")
            if i >= 0:
                # position approchée dans le texte compacté (même ordre d'apparition)
                retenir(cible[0], cible[1], len(compact(texte_mots[:i])))
    return [(vid, p) for vid, (_, p) in sorted(trouves.items(), key=lambda x: x[1][0])][:maximum]
