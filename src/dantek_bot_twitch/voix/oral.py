"""Le streamer parle au bot à l'oral : micro (VBAN) -> prise -> STT -> IA (prompt v1) -> chat et/ou TTS -> VBAN.

Activé par VOIX=1 dans .env (nécessite IA_PROMPT=v1). Réglages :
  VOIX_STT=whisper|gemma        WHISPER_URL=http://192.168.1.38:8178   VOIX_GEMMA_MODEL=hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M
  VOIX_TTS=aucun|http           TTS_URL=http://127.0.0.1:8179          VOIX_TTS_VOIX=<nom de la voix>
  VOIX_MODE=appui|continu       (appui : le flux n'arrive que pendant l'appui du bouton dans Voicemeeter)
  VOIX_VBAN_ENTREE=BotMic       VOIX_VBAN_SOURCE=<IP du PC fixe>  (flux du micro reçu)
  VOIX_VBAN_SORTIE=BotVoix      VOIX_VBAN_DEST=<IP du PC fixe>    (voix du bot renvoyée vers Voicemeeter/OBS)
  VOIX_CHAT=1                   la réponse est aussi écrite dans le chat
  VOIX_VBAN_COMMANDE=BotCmd     2e flux du micro, la touche des commandes (vide : pas de touche des commandes)
Chaque échange est chronométré (STT, IA, TTS, total jusqu'au début de la voix) dans le journal.
Deux touches : Alt+B (flux BotMic) pour une question à l'IA ; Alt+C (flux BotCmd) pour une commande au bot (toutes
les commandes du chat et les sondages, voix/commandes_orales.py), qui ne part jamais à l'IA : une commande pas
comprise, Dantekos le dit.
"""

import asyncio
import logging
import os
import re
import time
from dataclasses import dataclass

from dantek_bot_twitch.ia.repondeur import Auteur
from dantek_bot_twitch.voix.texte_oral import texte_pour_la_voix
from dantek_bot_twitch.voix import commandes_orales, vban
from dantek_bot_twitch.voix.audio import Prise, from_wav, resample, rms, to_mono, to_stereo, to_wav
from dantek_bot_twitch.voix.stt import creer_stt
from dantek_bot_twitch.voix.tts import creer_tts

LOGGER = logging.getLogger("Oral")

# Micro ouvert sans parler : en dessous, la prise est ignorée (voix parlée de DanTek bien au-dessus)
RMS_MIN = float(os.getenv("VOIX_RMS_MIN", "300"))
# Phrases que Whisper invente sur du silence ou du bruit (sous-titres de ses données d'entraînement)
HALLUCINATIONS = re.compile(r"sous-titr|radio-canada|amara\.org|merci d'avoir regard|abonnez-vous|"
                            r"thanks? for watching|subtitles by", re.IGNORECASE)
# Touche des commandes : phrase dite quand aucune commande ne correspond (ce qui a été entendu s'affiche dans sa fenêtre)
PAS_COMPRIS = "Je n'ai pas compris la commande."


@dataclass
class ConfigVoix:
    stt: str = "whisper"
    whisper_url: str = "http://192.168.1.38:8178"
    gemma_model: str = "hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M"
    tts: str = "aucun"
    tts_url: str = ""
    tts_url_dev: str = ""  # TTS_URL_DEV : voix des lives dev (OmniVoice, PC) ; TTS_URL reste celle des lives jeu
    tts_voix: str = ""
    mode: str = "appui"
    entree: str = "BotMic"
    source: str | None = None
    sortie: str = "BotVoix"
    dest: str | None = None
    chat: bool = True
    commande: str = "BotCmd"   # 2e flux VBAN (Alt+C) : commandes au bot, jamais envoyées à l'IA ; "" : désactivé

    @classmethod
    def depuis_env(cls) -> "ConfigVoix":
        e = os.getenv
        return cls(stt=e("VOIX_STT", "whisper"), whisper_url=e("WHISPER_URL", cls.whisper_url),
                   gemma_model=e("VOIX_GEMMA_MODEL", cls.gemma_model), tts=e("VOIX_TTS", "aucun"),
                   tts_url=e("TTS_URL", ""), tts_url_dev=e("TTS_URL_DEV", ""), tts_voix=e("VOIX_TTS_VOIX", ""), mode=e("VOIX_MODE", "appui"),
                   entree=e("VOIX_VBAN_ENTREE", "BotMic"), source=e("VOIX_VBAN_SOURCE") or None,
                   sortie=e("VOIX_VBAN_SORTIE", "BotVoix"), dest=e("VOIX_VBAN_DEST") or None,
                   chat=e("VOIX_CHAT", "1") == "1", commande=e("VOIX_VBAN_COMMANDE", "BotCmd").strip())


class Oral:
    def __init__(self, bot, cfg: ConfigVoix):
        self.bot = bot
        self.cfg = cfg
        self.stt = creer_stt(cfg.stt, cfg.whisper_url, bot.config.ollama_url, cfg.gemma_model)
        self.tts = creer_tts(cfg.tts, cfg.tts_url, cfg.tts_voix, cfg.tts_url_dev,
                             lambda: getattr(bot, "categorie_chaine", "") or getattr(getattr(bot, "live", None),
                                                                                    "category", "") or "")
        self.prise = Prise(mode=cfg.mode)
        self.prise_cmd = Prise(mode=cfg.mode)   # touche des commandes (Alt+C, flux cfg.commande)
        self.file: asyncio.Queue[tuple[bytes, int, bool]] = asyncio.Queue()   # (pcm, fréquence, commande ?)
        self.emetteur = vban.Emetteur(cfg.dest, cfg.sortie) if cfg.dest else None
        self._transport = None
        self._tasks: list[asyncio.Task] = []

    async def demarrer(self):
        flux = {self.cfg.entree: self._audio}
        if self.cfg.commande and self.cfg.commande.lower() != self.cfg.entree.lower():
            flux[self.cfg.commande] = self._audio_commande
        self._transport = await vban.ecouter(flux, source_ip=self.cfg.source)
        self._tasks = [asyncio.create_task(self._veille()), asyncio.create_task(self._traiter())]
        LOGGER.info("Oral prêt : STT %s, TTS %s, mode %s, sortie %s", self.stt.nom, self.tts.nom, self.cfg.mode,
                    f"{self.cfg.dest} « {self.cfg.sortie} »" if self.emetteur else "aucune")

    def arreter(self):
        for t in self._tasks:
            t.cancel()
        if self._transport:
            self._transport.close()
        if self.emetteur:
            self.emetteur.fermer()

    def _audio(self, pcm16: bytes, rate: int, channels: int, commande: bool = False):
        prise = self.prise_cmd if commande else self.prise
        fini = prise.ajouter(to_mono(pcm16, channels), rate, time.monotonic())
        if fini:
            self.file.put_nowait((fini, prise.rate, commande))

    def _audio_commande(self, pcm16: bytes, rate: int, channels: int):
        self._audio(pcm16, rate, channels, commande=True)

    def _verifier(self, t: float):
        """Termine les prises dont le flux s'est arrêté (touche relâchée), sur les deux touches."""
        for prise, commande in ((self.prise, False), (self.prise_cmd, True)):
            fini = prise.verifier(t)
            if fini:
                self.file.put_nowait((fini, prise.rate, commande))

    async def _veille(self):
        while True:
            await asyncio.sleep(0.1)
            self._verifier(time.monotonic())

    def _etat(self, etape: str, texte: str = "", **details) -> None:
        """Panneau privé de DanTek (overlay /overlay/tekia) : où en est la demande."""
        overlay = getattr(self.bot, "overlay", None)
        if overlay is not None and hasattr(overlay, "tekia"):
            overlay.tekia(etape, texte, **details)

    async def _traiter(self):
        while True:
            pcm, rate, commande = await self.file.get()
            niveau = rms(pcm)
            if niveau < RMS_MIN:  # bouton allumé sans parler : Whisper inventerait une phrase
                LOGGER.info("Prise de %.1f s trop silencieuse (RMS %.0f) : ignorée.", len(pcm) / 2 / rate, niveau)
                self._etat("rien", "prise trop silencieuse : micro coupé ou bouton relâché trop tôt ?")
                continue
            self._etat("ecoute", "", commande=commande, duree=round(len(pcm) / 2 / rate, 1))
            try:
                await self.echange(to_wav(resample(pcm, rate, 16000), 16000), len(pcm) / 2 / rate, commande)
            except Exception as exc:
                LOGGER.exception("Échange oral en erreur : %s", exc)
                self._etat("erreur", f"erreur du bot : {exc}"[:200])

    async def parler(self, texte: str, affiche: str | None = None, **contexte) -> bool:
        """Dit un texte avec la voix du bot (OmniVoice -> VBAN -> Voicemeeter -> OBS). False si la voix est absente.
        `affiche` : texte montré dans la fenêtre de l'overlay (par défaut le texte dit) ; `contexte` : qui demande,
        quelle question, quel mode (repondre, lire, oral, sondage, commande) pour la fenêtre."""
        if not self.emetteur:
            return False
        audio, _ = await self.tts.dire(texte_pour_la_voix(texte))  # l'écran garde le texte d'origine
        if not audio:
            return False
        await self._jouer(audio, affiche if affiche is not None else texte, **contexte)
        return True

    async def _jouer(self, audio: bytes, texte: str, **contexte) -> None:
        """Envoie la voix vers Voicemeeter ; la fenêtre « Dantekos parle » de l'overlay suit la durée de l'audio."""
        pcm, r, ch = from_wav(audio)
        # stéréo (même voix à gauche et à droite) : un flux mono n'arrive que sur le canal gauche de Voicemeeter
        stereo = to_stereo(resample(to_mono(pcm, ch), r, 48000))
        overlay = getattr(self.bot, "overlay", None)
        if overlay is not None:
            overlay.parle(texte, len(stereo) / (48000 * 2 * 2), **contexte)
        await self.emetteur.envoyer(stereo, 48000, 2)

    # Mots de la chaîne que la transcription doit écrire correctement (en plus des viewers du live et des surnoms)
    VOCABULAIRE_FIXE = ["DanTek", "Tekia", "DanTekos", "Rust", "Rustlings", "stream kit", "chat_terminal", "OBS",
                        "Twitch", "Discord", "Steam Deck", "Crimson Desert", "Baldur's Gate 3", "Path of Exile 2",
                        "Wardogs", "Zelephs"]

    def vocabulaire(self) -> str:
        """Phrase de vocabulaire pour la transcription : mots de la chaîne, viewers vus dans ce live, surnoms."""
        mots = list(self.VOCABULAIRE_FIXE)
        try:
            rep = getattr(self.bot, "repondeur", None)
            if rep is not None:
                mots += list(rep.chaine.surnoms.keys())
            live = getattr(self.bot, "live", None)
            depuis = int(live.started_at.timestamp()) if live is not None and live.started_at else int(time.time()) - 3600
            owner = str(getattr(self.bot.config, "owner_id", "") or "")
            mots += [nom for _, nom in self.bot.storage.viewers_connus(owner, depuis)][:40]
        except Exception as exc:
            LOGGER.debug("Vocabulaire de transcription : %s", exc)
        vus, out = set(), []
        for m in mots:
            if m and m.casefold() not in vus:
                vus.add(m.casefold())
                out.append(m)
        return "Live Twitch de DanTek. " + ", ".join(out) + "."

    async def echange(self, wav16k: bytes, duree: float, commande: bool = False) -> dict:
        """Une demande orale complète ; renvoie les temps mesurés (aussi utilisé par scripts/essai_voix.py).
        commande=True : touche des commandes (Alt+C), la phrase ne part jamais à l'IA."""
        t0 = time.time()
        texte, t_stt = await self.stt.transcrire(wav16k, self.vocabulaire())
        if texte and HALLUCINATIONS.search(texte):
            LOGGER.info("Hallucination de Whisper ignorée : « %s »", texte)
            texte = ""
        if not re.search(r"\w", texte or ""):  # « ... » ou ponctuation seule
            texte = ""
        if not texte:
            LOGGER.info("Prise de %.1f s%s : rien compris.", duree, " (touche des commandes)" if commande else "")
            self._etat("rien", "rien compris", stt_s=round(t_stt, 1))
            return {"texte": "", "stt_s": t_stt}
        if commande:
            self._etat("commande", texte, stt_s=round(t_stt, 1))
            return await self._commande(texte, t_stt)
        # Alt+B, filet de sécurité : « Dantekos, lance un sondage : … », « fin du sondage » restent des commandes
        sondages = getattr(self.bot, "sondages", None)
        if sondages is not None and await sondages.oral(texte):
            return {"texte": texte, "stt_s": round(t_stt, 2), "commande": "sondage"}
        rep = self.bot.repondeur
        owner = str(self.bot.config.owner_id)
        nom = self.bot.storage.display_name(owner) or "DanTek"
        # le streamer s'adresse au bot : même forme qu'une mention dans le chat (prompt v1, pas encore de bloc oral)
        message = f"@{rep.chaine.bot_name} {texte}"
        self._etat("reflechit", texte, stt_s=round(t_stt, 1))
        t1 = time.time()
        inputs = await rep.build_inputs(Auteur(owner, nom, {"broadcaster"}), message, owner)
        # la question dite entre dans l'historique du chat, comme une mention écrite : la suivante a son contexte
        # (09/12 : « comment on dit "reste" en anglais ? » puis « Pseudo » seul -> « Salut, je suis Dantekos_Bot »)
        try:
            self.bot.storage.log_chat_message_v1(owner, owner, nom, message, {"broadcaster"}, 0, False)
        except Exception as exc:
            LOGGER.warning("Oral : question non gardée dans l'historique (%s)", exc)
        msgs = rep.messages(inputs)
        from dantek_bot_twitch.ia.repondeur import PRIO_ORAL
        reponse = await rep.ask(msgs, PRIO_ORAL)
        t_ia = time.time() - t1
        mesures = {"texte": texte, "reponse": reponse, "duree_s": round(duree, 2), "stt_s": round(t_stt, 2),
                   "ia_s": round(t_ia, 2)}
        if not reponse:
            LOGGER.warning("Oral : pas de réponse de l'IA pour « %s »", texte)
            self._etat("erreur", "pas de réponse de l'IA (modèle du Deck éteint ou trop lent ?)", ia_s=round(t_ia, 1))
            return mesures
        envoye = None
        if self.cfg.chat:
            chat = getattr(self.bot, "commandes", None)
            if chat is not None:
                envoi = f"@{nom} {reponse}"
                envoye = await chat._send_bot_message(envoi, owner)
        # dite à voix haute : tout le live l'a entendue, elle entre dans l'historique de tous (envoyée dans le chat
        # ou non). « (à voix haute) » en tête : ce n'est pas une réponse « @pseudo » réservée à l'auteur.
        try:
            self.bot.storage.log_chat_message_v1(owner, str(self.bot.config.bot_id), rep.chaine.bot_name,
                                                 f"(à voix haute) @{nom} {reponse}", {"bot"}, 0, True)
        except Exception as exc:
            LOGGER.warning("Oral : réponse non gardée dans l'historique (%s)", exc)
        rep.journaliser(owner, owner, nom, "oral", msgs, reponse, message_id=envoye)
        self._etat("voix", reponse, ia_s=round(t_ia, 1))
        audio, t_tts = await self.tts.dire(texte_pour_la_voix(reponse))
        mesures["tts_s"] = round(t_tts, 2)
        mesures["avant_voix_s"] = round(time.time() - t0, 2)
        if audio and self.emetteur:
            await self._jouer(audio, reponse, mode="oral", auteur=nom, question=texte)
        else:
            self._etat("erreur", "réponse prête mais pas de voix (serveur de voix éteint ?) : " + reponse,
                       tts_s=round(t_tts, 1))
        self.bot.storage.log_exchange(owner, nom, f"[oral] {texte}", reponse)
        LOGGER.info("Oral : « %s » -> « %s » | STT %.1f s, IA %.1f s, TTS %.1f s, avant la voix %.1f s",
                    texte, reponse, t_stt, t_ia, t_tts, mesures["avant_voix_s"])
        return mesures

    async def _commande(self, texte: str, t_stt: float) -> dict:
        """Touche des commandes (Alt+C) : la phrase ne part jamais à l'IA. Sondage lancé, fini ou annulé
        (modules/sondage.py), sinon n'importe quelle commande du chat (voix/commandes_orales.py) ; rien de reconnu :
        Dantekos dit qu'il n'a pas compris, et sa fenêtre montre ce qu'il a entendu."""
        mesures = {"texte": texte, "stt_s": round(t_stt, 2), "commande": None}
        # prédictions (paris en points, 13/12) : « prédiction : … », « ferme les paris », « résultat : oui »
        predictions = getattr(self.bot, "predictions", None)
        if predictions is not None and not commandes_orales.hors_sondage(texte):
            action = await predictions.oral(texte)
            if action == "doute":
                nom = self.bot.storage.display_name(str(self.bot.config.owner_id)) or "DanTek"
                await self.parler(PAS_COMPRIS, mode="commande", auteur=nom, question=texte)
                return mesures
            if action:
                mesures["commande"] = "prediction"
                return mesures
        sondages = getattr(self.bot, "sondages", None)
        # négation avant « sondage », correction ou accepte / refuse en tête : pas un sondage (commandes_orales)
        action = ""
        if sondages is not None and not commandes_orales.hors_sondage(texte):
            action = await sondages.oral(texte, strict=False)
        if action and action != "doute":
            mesures["commande"] = "sondage"
            return mesures
        # « doute » : la phrase parle de sondage sans être sûre (« le sondage finit quand ? », « envoie le Discord et
        # lance un sondage … ») : rien n'est fait, pas même une autre commande citée dans la phrase
        effet = None if action == "doute" else await commandes_orales.traiter(self.bot, texte)
        if effet is not None:
            mesures["commande"] = effet.commande
            self._etat("compris", f"Commande {effet.commande}")
            if effet.voix:  # accusé ou erreur pour DanTek ; ce qui est pour les viewers est déjà dans le chat
                await self.parler(effet.voix, mode="commande", auteur=commandes_orales.nom_streamer(self.bot),
                                  question=texte)
            return mesures
        LOGGER.info("Touche des commandes : « %s » pas comprise", texte)
        self._etat("compris", "Aucune commande reconnue" if action != "doute" else "Sondage : phrase pas sûre, rien n'est fait",
                   ko=True)
        nom = self.bot.storage.display_name(str(self.bot.config.owner_id)) or "DanTek"
        await self.parler(PAS_COMPRIS, mode="commande", auteur=nom, question=texte)
        return mesures
