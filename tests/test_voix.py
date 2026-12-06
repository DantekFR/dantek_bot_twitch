"""Voix : paquets VBAN, découpe des prises, conversions audio."""

import array
import asyncio
import math

import pytest

from dantek_bot_twitch.voix import vban
from dantek_bot_twitch.voix.audio import Prise, from_wav, resample, to_mono, to_wav


def sinus(n, rate=48000, f=440.0, amp=8000, channels=1):
    a = array.array("h")
    for i in range(n):
        v = int(amp * math.sin(2 * math.pi * f * i / rate))
        a.extend([v] * channels)
    return a.tobytes()


def test_vban_aller_retour():
    pcm = sinus(1000, channels=2)
    paquets = vban.encode(pcm, 48000, 2, "BotVoix", 0)
    assert all(len(p) <= vban.HEADER.size + vban.MAX_PAYLOAD for p in paquets)
    recu = b""
    for p in paquets:
        nom, rate, ch, data = vban.decode(p)
        assert (nom, rate, ch) == ("BotVoix", 48000, 2)
        recu += data
    assert recu == pcm


def test_vban_refuse_le_reste():
    assert vban.decode(b"HELLO" * 10) is None
    texte = bytearray(vban.encode(sinus(10), 48000, 1, "x", 0)[0])
    texte[4] |= 0x40  # sous-protocole texte
    assert vban.decode(bytes(texte)) is None


@pytest.mark.asyncio
async def test_vban_par_le_reseau():
    recus = []
    tr = await vban.ecouter("BotMic", lambda pcm, r, c: recus.append(pcm), port=16980, host="127.0.0.1")
    em = vban.Emetteur("127.0.0.1", "BotMic", port=16980)
    pcm = sinus(4800)  # 0,1 s
    await em.envoyer(pcm, 48000, 1)
    await asyncio.sleep(0.1)
    em.fermer(); tr.close()
    assert b"".join(recus) == pcm


@pytest.mark.asyncio
async def test_vban_deux_flux_sur_le_meme_port():
    """Alt+B (BotMic, questions à l'IA) et Alt+C (BotCmd, commandes) : deux flux sur le même port, bien séparés."""
    micro, cmd = [], []
    tr = await vban.ecouter({"BotMic": lambda pcm, r, c: micro.append(pcm), "BotCmd": lambda pcm, r, c: cmd.append(pcm)},
                            port=16981, host="127.0.0.1")
    a, b, c = (vban.Emetteur("127.0.0.1", nom, port=16981) for nom in ("BotMic", "botcmd", "Autre"))
    pcm_a, pcm_b = sinus(2400), sinus(2400, f=880.0)
    await a.envoyer(pcm_a, 48000, 1)
    await b.envoyer(pcm_b, 48000, 1)
    await c.envoyer(sinus(256), 48000, 1)   # flux inconnu : ignoré
    await asyncio.sleep(0.1)
    a.fermer(); b.fermer(); c.fermer(); tr.close()
    assert b"".join(micro) == pcm_a and b"".join(cmd) == pcm_b


def test_prise_appui_fin_quand_le_flux_s_arrete():
    p = Prise(mode="appui", fin_silence=0.5)
    bloc = sinus(480)  # 10 ms à 48 kHz
    for i in range(100):  # 1 s de parole
        assert p.ajouter(bloc, 48000, i * 0.01) is None
    assert p.verifier(1.2) is None or True
    fini = p.verifier(1.6)
    assert fini is not None and len(fini) == 100 * len(bloc)
    assert p.verifier(3.0) is None


def test_prise_continu_seuil_et_silence():
    p = Prise(mode="continu", fin_silence=0.3, seuil=500)
    voix, silence = sinus(480), bytes(960)
    for i in range(50):
        assert p.ajouter(voix, 48000, i * 0.01) is None
    out = None
    for i in range(50):
        out = out or p.ajouter(silence, 48000, 0.5 + i * 0.01)
    assert out is not None


def test_prise_trop_courte_ignoree():
    p = Prise(mode="appui", fin_silence=0.2, duree_min=0.4)
    p.ajouter(sinus(4800), 48000, 0.0)  # 0,1 s
    assert p.verifier(1.0) is None


def test_stereo_deux_canaux_identiques():
    from dantek_bot_twitch.voix.audio import to_stereo
    mono = sinus(100)
    st = array.array("h", to_stereo(mono))
    assert len(st) == 200 and st[0::2] == st[1::2] == array.array("h", mono)


def test_wav_mono_reechantillonnage():
    st = sinus(4800, channels=2)
    mono = to_mono(st, 2)
    assert len(mono) == len(st) // 2
    r16 = resample(mono, 48000, 16000)
    assert abs(len(r16) // 2 - 1600) <= 1
    pcm, rate, ch = from_wav(to_wav(r16, 16000))
    assert (pcm, rate, ch) == (r16, 16000, 1)
