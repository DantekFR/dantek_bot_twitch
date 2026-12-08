"""VBAN (protocole audio réseau de Voicemeeter) : recevoir le micro (Voicemeeter, sur cette machine ou une autre), renvoyer la voix du bot.

Seul le format utile ici est géré : audio PCM 16 bits. Un paquet = en-tête de 28 octets + échantillons.
Référence : spécification VBAN de VB-Audio (sous-protocole audio, codec PCM).
"""

import asyncio
import logging
import struct
from collections.abc import Callable

LOGGER = logging.getLogger("VBAN")

PORT = 6980
HEADER = struct.Struct("<4sBBBB16sI")   # 'VBAN', SR|proto, samples-1, canaux-1, format|codec, nom, compteur
MAX_PAYLOAD = 1436
SAMPLE_RATES = [6000, 12000, 24000, 48000, 96000, 192000, 384000, 8000, 16000, 32000, 64000, 128000, 256000,
                512000, 11025, 22050, 44100, 88200, 176400, 352800, 705600]
FMT_INT16 = 0x01


def encode(pcm16: bytes, rate: int, channels: int, stream: str, counter: int) -> list[bytes]:
    """Découpe du PCM 16 bits entrelacé en paquets VBAN (≤ 256 échantillons par canal et ≤ 1436 octets)."""
    sr = SAMPLE_RATES.index(rate)
    frame = 2 * channels
    per_packet = min(256, MAX_PAYLOAD // frame)
    name = stream.encode("ascii", "ignore")[:16].ljust(16, b"\0")
    out = []
    for i in range(0, len(pcm16), per_packet * frame):
        chunk = pcm16[i:i + per_packet * frame]
        n = len(chunk) // frame
        if n == 0:
            break
        out.append(HEADER.pack(b"VBAN", sr & 0x1F, n - 1, channels - 1, FMT_INT16, name, counter & 0xFFFFFFFF)
                   + chunk[:n * frame])
        counter += 1
    return out


def decode(packet: bytes) -> tuple[str, int, int, bytes] | None:
    """(nom du flux, fréquence, canaux, PCM 16 bits) ; None si ce n'est pas de l'audio PCM 16 bits."""
    if len(packet) < HEADER.size or packet[:4] != b"VBAN":
        return None
    _, sr_proto, _samples, ch, fmt, name, _counter = HEADER.unpack_from(packet)
    if sr_proto >> 5 != 0 or (fmt & 0x07) != FMT_INT16 or (fmt & 0xF0) != 0:
        return None  # autre sous-protocole (texte, série) ou autre format
    idx = sr_proto & 0x1F
    if idx >= len(SAMPLE_RATES):
        return None
    return name.rstrip(b"\0").decode("ascii", "ignore"), SAMPLE_RATES[idx], ch + 1, packet[HEADER.size:]


class Recepteur(asyncio.DatagramProtocol):
    """Reçoit un flux VBAN nommé et passe chaque bloc PCM à on_audio(pcm16, rate, channels) ; plusieurs flux sur le
    même port : {nom: on_audio} (BotMic pour les questions à l'IA, BotCmd pour les commandes)."""

    def __init__(self, stream: str | dict[str, Callable[[bytes, int, int], None]],
                 on_audio: Callable[[bytes, int, int], None] | None = None, source_ip: str | None = None):
        self.flux = {nom.lower(): f for nom, f in (stream if isinstance(stream, dict) else {stream: on_audio}).items()}
        self.source_ip = source_ip

    def datagram_received(self, data: bytes, addr) -> None:
        if self.source_ip and addr[0] != self.source_ip:
            return  # n'accepte que la source attendue (VOIX_VBAN_SOURCE)
        d = decode(data)
        f = self.flux.get(d[0].lower()) if d else None
        if f:
            f(d[3], d[1], d[2])


async def ecouter(stream: str | dict, on_audio=None, port: int = PORT, source_ip: str | None = None,
                  host: str = "0.0.0.0"):
    """Écoute un flux (stream, on_audio) ou plusieurs ({nom: on_audio}) sur un seul port UDP."""
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: Recepteur(stream, on_audio, source_ip),
                                                       local_addr=(host, port))
    noms = " et ".join(f"« {n} »" for n in (stream if isinstance(stream, dict) else [stream]))
    LOGGER.info("Écoute VBAN %s sur le port %d%s", noms, port, f" (source {source_ip})" if source_ip else "")
    return transport


class Emetteur:
    """Envoie du PCM 16 bits en VBAN, au rythme réel (sinon Voicemeeter saute des paquets)."""

    def __init__(self, host: str, stream: str, port: int = PORT):
        self.addr = (host, port)
        self.stream = stream
        self.counter = 0
        self.transport = None

    async def ouvrir(self):
        loop = asyncio.get_running_loop()
        self.transport, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, remote_addr=self.addr)

    async def envoyer(self, pcm16: bytes, rate: int, channels: int = 1) -> None:
        # Socket neuve à chaque phrase, fermée à la fin (08/12/2026) : après une coupure réseau (box éteinte, Wi-Fi
        # perdu), la socket UDP gardée depuis le lancement restait « ouverte » sans plus rien envoyer, sans erreur
        # -> bot muet jusqu'à sa relance. Socket locale : deux phrases simultanées ne se coupent pas l'une l'autre.
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(asyncio.DatagramProtocol, remote_addr=self.addr)
        try:
            packets = encode(pcm16, rate, channels, self.stream, self.counter)
            self.counter += len(packets)
            t0 = loop.time()
            sent = 0
            for p in packets:
                transport.sendto(p)
                sent += (len(p) - HEADER.size) // (2 * channels)
                ahead = sent / rate - (loop.time() - t0)
                if ahead > 0.02:
                    await asyncio.sleep(ahead - 0.01)
            await asyncio.sleep(0.05)  # laisser partir les derniers paquets
        finally:
            transport.close()

    def fermer(self):
        if self.transport is not None:
            self.transport.close()
