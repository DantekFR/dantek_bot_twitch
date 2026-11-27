"""Petits outils audio sans dépendance : WAV, mono, rééchantillonnage, découpe des prises."""

import array
import io
import struct
import wave


def to_wav(pcm16: bytes, rate: int, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm16)
    return buf.getvalue()


def from_wav(data: bytes) -> tuple[bytes, int, int]:
    """(PCM 16 bits, fréquence, canaux). Refuse autre chose que du 16 bits."""
    with wave.open(io.BytesIO(data), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("WAV 16 bits attendu")
        return w.readframes(w.getnframes()), w.getframerate(), w.getnchannels()


def to_mono(pcm16: bytes, channels: int) -> bytes:
    if channels == 1:
        return pcm16
    a = array.array("h", pcm16)
    return array.array("h", (sum(a[i:i + channels]) // channels for i in range(0, len(a), channels))).tobytes()


def to_stereo(mono16: bytes) -> bytes:
    """Duplique un flux mono sur deux canaux entrelacés (gauche = droite)."""
    a = array.array("h", mono16)
    out = array.array("h", bytes(4 * len(a)))
    out[0::2] = a
    out[1::2] = a
    return out.tobytes()


def resample(pcm16: bytes, src: int, dst: int) -> bytes:
    """Rééchantillonnage linéaire mono (suffisant pour la voix vers Whisper 16 kHz ou Voicemeeter 48 kHz)."""
    if src == dst:
        return pcm16
    a = array.array("h", pcm16)
    n = int(len(a) * dst / src)
    out = array.array("h", bytes(2 * n))
    ratio = src / dst
    for i in range(n):
        x = i * ratio
        j = int(x)
        f = x - j
        b = a[j + 1] if j + 1 < len(a) else a[j]
        out[i] = int(a[j] * (1 - f) + b * f)
    return out.tobytes()


def rms(pcm16: bytes) -> float:
    a = array.array("h", pcm16)
    return (sum(s * s for s in a) / len(a)) ** 0.5 if a else 0.0


class Prise:
    """Assemble les blocs reçus en une prise (une phrase).

    Mode « appui » (push-to-talk) : le flux VBAN n'arrive que pendant l'appui (bouton macro de Voicemeeter
    qui active le flux) ; une prise se termine quand plus rien n'arrive depuis `fin_silence` secondes.
    Mode « continu » : le flux arrive tout le temps ; une prise commence au-dessus de `seuil` (RMS) et se
    termine après `fin_silence` secondes sous le seuil.
    """

    def __init__(self, mode: str = "appui", fin_silence: float = 0.5, seuil: float = 500.0,
                 duree_min: float = 0.4, duree_max: float = 20.0):
        self.mode = mode
        self.fin_silence = fin_silence
        self.seuil = seuil
        self.duree_min = duree_min
        self.duree_max = duree_max
        self.rate = 16000
        self._buf = bytearray()
        self._silence = 0.0
        self._last = None

    def ajouter(self, pcm_mono: bytes, rate: int, t: float) -> bytes | None:
        """Ajoute un bloc reçu à l'instant t ; renvoie une prise terminée (PCM mono) quand il y en a une."""
        fini = None
        if self.mode == "appui" and self._last is not None and t - self._last > self.fin_silence:
            fini = self._terminer()
        self.rate = rate
        self._last = t
        if self.mode == "continu":
            dur = len(pcm_mono) / 2 / rate
            if rms(pcm_mono) >= self.seuil:
                self._buf += pcm_mono
                self._silence = 0.0
            elif self._buf:
                self._buf += pcm_mono
                self._silence += dur
                if self._silence >= self.fin_silence:
                    return self._terminer()
        else:
            self._buf += pcm_mono
        if len(self._buf) / 2 / rate >= self.duree_max:
            return self._terminer()
        return fini

    def verifier(self, t: float) -> bytes | None:
        """À appeler régulièrement : termine la prise en mode appui quand le flux s'est arrêté."""
        if self.mode == "appui" and self._buf and self._last is not None and t - self._last > self.fin_silence:
            return self._terminer()
        return None

    def _terminer(self) -> bytes | None:
        data, self._buf, self._silence = bytes(self._buf), bytearray(), 0.0
        return data if len(data) / 2 / self.rate >= self.duree_min else None
