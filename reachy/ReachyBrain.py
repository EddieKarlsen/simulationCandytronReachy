"""
ReachyBrain.py - Reachys högnivå-logik

Orkestrerar hela interaktionsflödet:
  PTT-aktivering → STT → LLM-beslut → NED2-kommando → bekräftelse → IDLE
"""

import os
import time
import json
import datetime
import threading
from enum import Enum, auto
from typing import Dict, Optional

from config import ReachyConfig

_RESET_KEYWORDS = frozenset([
    "reset", "återställ", "återställ scenen", "nollställ", "börja om",
    "start over", "reset scene", "réinitialiser", "zurücksetzen",
    "réinitialise", "ripristina", "nulstil", "tilbakestill", "restablecer",
])

_SURPRISE_KEYWORDS = frozenset([
    # Svenska
    "överraska", "välj åt mig", "du väljer", "slumpa", "vad som helst",
    # Engelska
    "surprise me", "you choose", "pick for me", "random", "anything",
    # Tyska
    "überrasch mich", "du wählst", "egal was",
    # Franska
    "surprends moi", "choisis pour moi", "n'importe quoi",
    # Finska
    "yllätä minut", "valitse puolestani",
    # Italienska
    "sorprendimi", "scegli tu", "qualsiasi cosa",
    # Danska/Norska
    "overrask mig", "overrask meg", "du vælger", "du velger",
    # Spanska
    "sorpréndeme", "elige tú", "lo que sea",
])

_INVENTORY_KEYWORDS = frozenset([
    # Svenska
    "vad finns", "vad har du", "vad ser du", "vilka",
    "finns det", "lista", "visa", "berätta vad",
    # Engelska
    "what is", "what do you have", "what can", "what's available", "show me",
    # Tyska
    "was gibt", "was hast du", "zeig mir", "welche",
    # Franska
    "qu'est-ce", "qu'as-tu", "montre moi", "quels",
    # Finska
    "mitä on", "mitä sinulla", "näytä",
    # Italienska
    "cosa c'è", "cosa hai", "mostrami", "quali",
    # Danska
    "hvad er", "hvad har du", "vis mig", "hvilke",
    # Norska
    "hva er", "hva har du", "vis meg", "hvilke",
    # Kinesiska
    "有什么", "你有什么", "给我看", "哪些",
    # Spanska
    "qué hay", "qué tienes", "muéstrame", "cuáles",
])

# Fraser per språk — används av ReachyBrain._phrase()
_PHRASES: dict = {
    "sv": {
        "listening":        "Jag lyssnar...",
        "what_do_you_want": "Vad vill du ha?",
        "no_speech":        "Jag uppfattade inget — försök igen.",
        "no_candy":         "Jag ser inget godis på bordet just nu.",
        "fetching":         "Jag hämtar {obj} till dig!",
        "done":             "Klart! {obj} är levererat.",
        "failed":           "Tyvärr misslyckades jag — försök igen.",
        "no_match":         "Jag hittade inget passande godis för det du bad om.",
        "ned2_busy":        "NED2 är inte redo ännu, väntar...",
        "error":            "Ett oväntat fel inträffade — återställer.",
        "see_objects":      "Jag ser {names} på bordet.",
        "see_one":          "Jag ser {name} på bordet.",
        "see_none":         "Just nu ser jag inget godis på bordet.",
        "lang_switched":    "Jag byter till svenska!",
        "surprise_intro":   "Blunda... Jag väljer åt dig!",
        "surprise_reveal":  "Det blev {obj}! Hoppas du gillar det.",
        "queue_next":       "Hämtar {obj} härnäst...",
        "queue_done":       "Alla dina beställningar är nu klara!",
    },
    "en": {
        "listening":        "I'm listening...",
        "what_do_you_want": "What would you like?",
        "no_speech":        "I didn't catch that — please try again.",
        "no_candy":         "I don't see any candy on the table right now.",
        "fetching":         "I'm getting {obj} for you!",
        "done":             "Done! {obj} has been delivered.",
        "failed":           "I'm sorry, I failed — please try again.",
        "no_match":         "I couldn't find a suitable candy for your request.",
        "ned2_busy":        "NED2 isn't ready yet, waiting...",
        "error":            "An unexpected error occurred — resetting.",
        "see_objects":      "I can see {names} on the table.",
        "see_one":          "I can see {name} on the table.",
        "see_none":         "I don't see any candy on the table right now.",
        "lang_switched":    "Switching to English!",
        "surprise_intro":   "Close your eyes... I'm choosing for you!",
        "surprise_reveal":  "It's {obj}! Hope you enjoy it.",
        "queue_next":       "Now getting {obj}...",
        "queue_done":       "All your orders are done!",
    },
    "de": {
        "listening":        "Ich höre zu...",
        "what_do_you_want": "Was möchtest du?",
        "no_speech":        "Ich habe nichts verstanden — bitte versuche es erneut.",
        "no_candy":         "Ich sehe gerade keine Süßigkeiten auf dem Tisch.",
        "fetching":         "Ich hole {obj} für dich!",
        "done":             "Fertig! {obj} wurde geliefert.",
        "failed":           "Es tut mir leid, es hat nicht geklappt — bitte versuche es erneut.",
        "no_match":         "Ich konnte keine passende Süßigkeit für deine Anfrage finden.",
        "ned2_busy":        "NED2 ist noch nicht bereit, warte...",
        "error":            "Ein unerwarteter Fehler ist aufgetreten — setze zurück.",
        "see_objects":      "Ich sehe {names} auf dem Tisch.",
        "see_one":          "Ich sehe {name} auf dem Tisch.",
        "see_none":         "Ich sehe gerade keine Süßigkeiten auf dem Tisch.",
        "lang_switched":    "Ich wechsle zu Deutsch!",
    },
    "fr": {
        "listening":        "Je vous écoute...",
        "what_do_you_want": "Que voulez-vous?",
        "no_speech":        "Je n'ai rien compris — veuillez réessayer.",
        "no_candy":         "Je ne vois aucun bonbon sur la table en ce moment.",
        "fetching":         "Je vais chercher {obj} pour vous!",
        "done":             "C'est fait! {obj} a été livré.",
        "failed":           "Je suis désolé, j'ai échoué — veuillez réessayer.",
        "no_match":         "Je n'ai pas trouvé de bonbon adapté à votre demande.",
        "ned2_busy":        "NED2 n'est pas encore prêt, attente...",
        "error":            "Une erreur inattendue s'est produite — réinitialisation.",
        "see_objects":      "Je vois {names} sur la table.",
        "see_one":          "Je vois {name} sur la table.",
        "see_none":         "Je ne vois aucun bonbon sur la table en ce moment.",
        "lang_switched":    "Je passe au français!",
    },
    "fi": {
        "listening":        "Kuuntelen...",
        "what_do_you_want": "Mitä haluaisit?",
        "no_speech":        "En kuullut mitään — yritä uudelleen.",
        "no_candy":         "En näe makeisia pöydällä juuri nyt.",
        "fetching":         "Haen {obj} sinulle!",
        "done":             "Valmis! {obj} on toimitettu.",
        "failed":           "Olen pahoillani, epäonnistuin — yritä uudelleen.",
        "no_match":         "En löytänyt sopivaa makeista pyyntöösi.",
        "ned2_busy":        "NED2 ei ole vielä valmis, odotan...",
        "error":            "Odottamaton virhe tapahtui — nollataan.",
        "see_objects":      "Näen {names} pöydällä.",
        "see_one":          "Näen {name} pöydällä.",
        "see_none":         "En näe makeisia pöydällä juuri nyt.",
        "lang_switched":    "Vaihdan suomeksi!",
    },
    "it": {
        "listening":        "Sto ascoltando...",
        "what_do_you_want": "Cosa vorresti?",
        "no_speech":        "Non ho capito — riprova.",
        "no_candy":         "Non vedo nessun dolcetto sul tavolo in questo momento.",
        "fetching":         "Vado a prendere {obj} per te!",
        "done":             "Fatto! {obj} è stato consegnato.",
        "failed":           "Mi dispiace, ho fallito — riprova.",
        "no_match":         "Non ho trovato un dolcetto adatto alla tua richiesta.",
        "ned2_busy":        "NED2 non è ancora pronto, aspetto...",
        "error":            "Si è verificato un errore imprevisto — ripristino.",
        "see_objects":      "Vedo {names} sul tavolo.",
        "see_one":          "Vedo {name} sul tavolo.",
        "see_none":         "Non vedo nessun dolcetto sul tavolo in questo momento.",
        "lang_switched":    "Passo all'italiano!",
    },
    "da": {
        "listening":        "Jeg lytter...",
        "what_do_you_want": "Hvad vil du have?",
        "no_speech":        "Jeg forstod ingenting — prøv igen.",
        "no_candy":         "Jeg ser ingen slik på bordet lige nu.",
        "fetching":         "Jeg henter {obj} til dig!",
        "done":             "Færdig! {obj} er leveret.",
        "failed":           "Jeg er ked af det, det lykkedes ikke — prøv igen.",
        "no_match":         "Jeg kunne ikke finde en passende slik til din anmodning.",
        "ned2_busy":        "NED2 er ikke klar endnu, venter...",
        "error":            "Der opstod en uventet fejl — nulstiller.",
        "see_objects":      "Jeg kan se {names} på bordet.",
        "see_one":          "Jeg kan se {name} på bordet.",
        "see_none":         "Jeg ser ingen slik på bordet lige nu.",
        "lang_switched":    "Skifter til dansk!",
    },
    "no": {
        "listening":        "Jeg lytter...",
        "what_do_you_want": "Hva vil du ha?",
        "no_speech":        "Jeg forstod ingenting — prøv igjen.",
        "no_candy":         "Jeg ser ingen godteri på bordet akkurat nå.",
        "fetching":         "Jeg henter {obj} til deg!",
        "done":             "Ferdig! {obj} er levert.",
        "failed":           "Beklager, jeg mislyktes — prøv igjen.",
        "no_match":         "Jeg fant ikke et passende godteri for forespørselen din.",
        "ned2_busy":        "NED2 er ikke klar ennå, venter...",
        "error":            "En uventet feil oppstod — tilbakestiller.",
        "see_objects":      "Jeg kan se {names} på bordet.",
        "see_one":          "Jeg kan se {name} på bordet.",
        "see_none":         "Jeg ser ingen godteri på bordet akkurat nå.",
        "lang_switched":    "Bytter til norsk!",
    },
    "zh": {
        "listening":        "我在听...",
        "what_do_you_want": "您想要什么？",
        "no_speech":        "我没有听到任何内容，请再试一次。",
        "no_candy":         "我现在看不到桌上有任何糖果。",
        "fetching":         "我去给您拿 {obj}！",
        "done":             "完成！{obj} 已送达。",
        "failed":           "很抱歉，我失败了，请再试一次。",
        "no_match":         "我找不到适合您要求的糖果。",
        "ned2_busy":        "NED2 还没准备好，等待中...",
        "error":            "发生意外错误，正在重置。",
        "see_objects":      "我看到桌上有 {names}。",
        "see_one":          "我看到桌上有 {name}。",
        "see_none":         "我现在看不到桌上有任何糖果。",
        "lang_switched":    "切换到中文！",
    },
    "es": {
        "listening":        "Te escucho...",
        "what_do_you_want": "¿Qué quieres?",
        "no_speech":        "No entendí nada — inténtalo de nuevo.",
        "no_candy":         "No veo ningún dulce en la mesa ahora mismo.",
        "fetching":         "¡Voy a buscar {obj} para ti!",
        "done":             "¡Listo! {obj} ha sido entregado.",
        "failed":           "Lo siento, fallé — inténtalo de nuevo.",
        "no_match":         "No encontré ningún dulce adecuado para tu solicitud.",
        "ned2_busy":        "NED2 aún no está listo, esperando...",
        "error":            "Ocurrió un error inesperado — reiniciando.",
        "see_objects":      "Puedo ver {names} en la mesa.",
        "see_one":          "Puedo ver {name} en la mesa.",
        "see_none":         "No veo ningún dulce en la mesa ahora mismo.",
        "lang_switched":    "¡Cambiando al español!",
    },
}

from reachy.PTTDetector import PTTDetector
from reachy.SpeechProcessor import SpeechProcessor
from reachy.A2A_Bridge import A2A_Bridge, LLMDecision
from reachy.ReachyInterface import ReachyInterface


class ReachyState(Enum):
    IDLE             = auto()  # Väntar på PTT-aktivering
    LISTENING        = auto()  # PTT aktiv, STT körs i bakgrundstråd
    INVENTORY_QUERY  = auto()  # Användaren frågade vad som finns - svarar direkt utan LLM
    THINKING         = auto()  # LLM-anrop körs i bakgrundstråd
    COMMANDING       = auto()  # Skickar pick-kommando till NED2
    WAITING_FOR_NED2 = auto()  # Väntar på SUCCESS eller ERROR från NED2
    CONFIRMING       = auto()  # Berättar för användaren vad som hände
    ERROR            = auto()  # Oväntat fel - återställs till IDLE


class ReachyBrain:
    """
    ANSVAR:
    - Orkestrera flödet: PTT → STT → LLM → NED2-kommando → bekräftelse
    - Hålla Reachys interna FSM (ReachyState)
    - Koordinera PTTDetector, SpeechProcessor och A2A_Bridge
    - Skicka pick-kommando till NED2 StateMachine via send_command()
    - Rapportera resultat tillbaka till användaren via terminal (sim)

    ANVÄNDER:
    - PTTDetector (aktiverings-event)
    - SpeechProcessor (tal → text, körs i bakgrundstråd)
    - A2A_Bridge (text + scen → LLM-beslut, körs i bakgrundstråd)
    - ReachyInterface (confirm, look_at, set_expression - aldrig SDK/MuJoCo direkt)
    - TransformManager.get_available_objects() för aktuellt objekt-inventarie
    - ned2_state_machine.send_command() för att beordra NED2
    - ned2_state_machine.get_current_state() för att läsa NED2-status
    - SimConfig (reachy_sm_rate)

    INTE ANSVARIG FÖR:
    - IK-beräkningar
    - Gripper-kontroll
    - Koordinatberäkningar
    - Hur NED2 rör sig
    """

    def __init__(
        self,
        config: ReachyConfig,
        ptt_detector: PTTDetector,
        speech_processor: SpeechProcessor,
        a2a_bridge: A2A_Bridge,
        ned2_state_machine,
        tf_manager,  # TFManagerAdapter
        reachy_interface: ReachyInterface,
    ):
        self._config = config
        self._ptt = ptt_detector
        self._stt = speech_processor
        self._a2a = a2a_bridge
        self._ned2_sm = ned2_state_machine
        self._tf_mgr = tf_manager
        self._reachy = reachy_interface

        self._state: ReachyState = ReachyState.IDLE
        self._last_update: float = 0.0
        self._current_lang: str = list(_PHRASES.keys())[0]  # startar med sv

        # Delade resultat mellan bakgrundstrådar och update()-loopen
        self._transcription: Optional[str] = None
        self._detected_language: Optional[str] = None
        self._llm_decision: Optional[LLMDecision] = None
        # None = okänt, True = NED2 lyckades, False = NED2 misslyckades
        self._ned2_success: Optional[bool] = None

        self._worker: Optional[threading.Thread] = None
        self._cached_detected_names: list[str] = []
        self._command_sent_time: float = 0.0
        # Vilket inputläge som PTT trigga: "mic" eller "text"
        self._pending_input_mode: str = "mic"

        # Köhantering: objekt som väntar på att hämtas efter nuvarande
        self._command_queue: list[str] = []

        # Lokalt minne — hur många gånger varje godis har beställts
        self._candy_stats: dict = self._load_candy_stats()

        # NLU-loggning (rapport-stöd)
        self._request_start_time: float = 0.0
        self._request_path: str = ""          # KW | KW_SURPRISE | LLM | INV | RESET | …
        self._nlu_log_path: str = self._init_nlu_log()

    def start(self) -> None:
        """Startar PTT-detektorn. Anropas av RobotKernel vid init."""
        self._ptt.start()
        print("[Reachy] Redo - tryck Enter i terminalen för att aktivera (sim-läge)")

    def stop(self) -> None:
        """Stoppar PTT-detektorn."""
        self._ptt.stop()

    def update(self) -> None:
        """
        Stegar FSM framåt. Anropas av RobotKernel på reachy_sm_rate Hz.
        Läser tillgängliga objekt direkt från TransformManager vid behov.
        """
        now = time.time()
        if now - self._last_update < 1.0 / self._config.reachy_sm_rate:
            return
        self._last_update = now

        if self._state == ReachyState.IDLE:
            self._handle_idle()
        elif self._state == ReachyState.LISTENING:
            self._handle_listening()
        elif self._state == ReachyState.INVENTORY_QUERY:
            self._handle_inventory_query()
        elif self._state == ReachyState.THINKING:
            self._handle_thinking()
        elif self._state == ReachyState.COMMANDING:
            self._handle_commanding()
        elif self._state == ReachyState.WAITING_FOR_NED2:
            self._handle_waiting_for_ned2()
        elif self._state == ReachyState.CONFIRMING:
            self._handle_confirming()
        elif self._state == ReachyState.ERROR:
            self._handle_error()

    def get_state(self) -> ReachyState:
        return self._state

    def get_status(self) -> Dict:
        return {
            "state": self._state.name,
            "worker_alive": self._is_worker_alive(),
        }

    # ── State Handlers ──────────────────────────────────────────────────────

    def _handle_idle(self) -> None:
        if not self._ptt.is_active():
            return
        self._reachy.set_expression("thinking")
        self._reachy.confirm(self._phrase("listening"))
        self._transcription = None
        self._detected_language = None
        self._llm_decision = None
        self._ned2_success = None
        self._request_start_time = time.time()
        self._request_path = ""
        # Spara vilket inputläge (mic/text) som PTT trigga — används av worker
        self._pending_input_mode = self._ptt.get_pending_mode()
        # Pausa PTT-trådens stdin-läsning innan STT tar över stdin
        self._ptt.pause_stdin()
        self._reachy.set_listening(True)
        self._transition(ReachyState.LISTENING)
        self._reachy.speak(self._phrase("what_do_you_want"))
        # Rensa telemetri-raden så att input()-prompten inte blandas med status
        print("\r" + " " * 80 + "\r", end="", flush=True)
        self._spawn_worker(self._worker_transcribe)

    def _handle_listening(self) -> None:
        if self._is_worker_alive():
            return  # STT-tråden är fortfarande aktiv

        if not self._transcription:
            self._request_path = "NO_SPEECH"
            self._log_interaction(outcome="no_speech")
            self._reachy.confirm(self._phrase("no_speech"))
            self._reachy.set_expression("neutral")
            self._reset_and_go_idle()
            return

        # Byt språk om ett nytt detekterades
        # Normalisera "zh-cn"/"zh-tw" → "zh" så fraser-tabellen matchar
        raw_lang = self._detected_language
        if raw_lang and raw_lang.startswith("zh"):
            raw_lang = "zh"
        if raw_lang and raw_lang != self._current_lang:
            if raw_lang in _PHRASES:
                self._current_lang = raw_lang
                self._reachy.set_language(self._detected_language)
                self._reachy.confirm(_PHRASES[raw_lang]["lang_switched"])
            else:
                # Okänt språk — byt röst om möjligt men behåll fraser och current_lang
                print(f"[Brain] Okänt språk '{raw_lang}' — behåller '{self._current_lang}' för fraser")
                self._reachy.set_language(self._detected_language)

        # Klassificera intent lokalt - ingen API-runda för enkla frågor
        if self._is_reset_command(self._transcription):
            self._request_path = "RESET"
            print("[Brain] Återställer MuJoCo-scen...")
            self._reachy.set_expression("thinking")
            ok = self._ned2_sm.reset_scene()
            if ok:
                print("[Brain] Scenåterställning lyckades.")
                self._reachy.set_expression("happy")
            else:
                print("[Brain] Scenåterställning misslyckades — /reset saknas på NED2-servern?")
                self._reachy.set_expression("sad")
            self._log_interaction(outcome="reset_ok" if ok else "reset_fail")
            self._reset_and_go_idle()
            return

        if self._is_inventory_query(self._transcription):
            self._request_path = "INV"
            self._transition(ReachyState.INVENTORY_QUERY)
            return

        # Pick-intent: kräver LLM eller direkt matchning
        self._cached_detected_names = (
            self._tf_mgr.get_available_objects()
            or self._tf_mgr.get_recently_detected_objects()
        )
        if not self._cached_detected_names:
            self._request_path = "NO_CANDY"
            self._log_interaction(outcome="no_candy")
            self._reachy.confirm(self._phrase("no_candy"))
            self._reachy.set_expression("sad")
            self._reset_and_go_idle()
            return

        # Överraskningsläge: användaren vill bli överraskad → slumpmässigt val
        if self._is_surprise_request(self._transcription):
            import random
            self._request_path = "KW_SURPRISE"
            chosen = random.choice(self._cached_detected_names)
            self._reachy.confirm(self._phrase("surprise_intro"))
            self._llm_decision = LLMDecision(
                chosen_object=chosen,
                chosen_objects=[chosen],
                reasoning=self._phrase("surprise_reveal", obj=chosen),
                confidence="high",
            )
            self._reachy.set_expression("happy")
            self._transition(ReachyState.COMMANDING)
            return

        # Direkt namnmatchning: hittar ALLA godisar som nämns i texten → kö
        direct_matches = self._match_all_object_names(self._transcription, self._cached_detected_names)
        if direct_matches:
            self._request_path = "KW"
            self._command_queue = direct_matches[1:]  # resten hamnar i kön
            self._llm_decision = LLMDecision(
                chosen_object=direct_matches[0],
                chosen_objects=direct_matches,
                reasoning="Direkt namnmatchning.",
                confidence="high",
            )
            self._reachy.set_expression("happy")
            self._transition(ReachyState.COMMANDING)
            return

        self._request_path = "LLM"
        self._reachy.set_expression("thinking")
        self._transition(ReachyState.THINKING)
        self._spawn_worker(self._worker_llm)

    def _handle_thinking(self) -> None:
        if self._is_worker_alive():
            return  # LLM-tråden är fortfarande aktiv

        if self._llm_decision is not None and self._llm_decision.chosen_object is not None:
            # Populera kön om LLM returnerade flera objekt
            if len(self._llm_decision.chosen_objects) > 1:
                self._command_queue = list(self._llm_decision.chosen_objects[1:])
            self._transition(ReachyState.COMMANDING)
        else:
            self._transition(ReachyState.CONFIRMING)

    def _handle_commanding(self) -> None:
        if self._llm_decision is None:
            self._transition(ReachyState.ERROR)
            return

        obj = self._llm_decision.chosen_object
        sent = self._ned2_sm.send_command(
            command=f"plocka {obj}",
            object_type=obj,
            target="goal_zone",
        )
        if sent:
            self._command_sent_time = time.time()
            self._reachy.confirm(self._phrase("fetching", obj=obj))
            self._reachy.set_expression("happy")
            self._transition(ReachyState.WAITING_FOR_NED2)
        else:
            # NED2 är upptagen - försöker igen nästa update-cykel
            self._reachy.confirm(self._phrase("ned2_busy"))

    def _handle_waiting_for_ned2(self) -> None:
        from ned2_adapter import NED2State

        ned2_state = self._ned2_sm.get_current_state()

        if ned2_state == NED2State.SUCCESS:
            self._ned2_success = True
            self._transition(ReachyState.CONFIRMING)
        elif ned2_state == NED2State.ERROR:
            self._ned2_success = False
            self._transition(ReachyState.CONFIRMING)
        elif ned2_state == NED2State.WAITING_FOR_COMMAND:
            # NED2 är tillbaka i vänteläge. Vänta minst sm_success_linger_s + marginal
            # innan vi tolkar det som tyst fel - annars kan vi missa ett SUCCESS som
            # redan hann återställas till WAITING_FOR_COMMAND.
            linger = getattr(self._config, "sm_success_linger_s", 2.0)
            if time.time() - self._command_sent_time > linger + 1.0:
                self._ned2_success = False
                self._transition(ReachyState.CONFIRMING)

    def _handle_confirming(self) -> None:
        if self._ned2_success is True:
            obj = self._llm_decision.chosen_object if self._llm_decision else "?"
            self._record_pick(obj)

            if self._command_queue:
                # Fler objekt kvar i kön — hämta nästa
                next_obj = self._command_queue.pop(0)
                self._reachy.confirm(self._phrase("queue_next", obj=next_obj))
                self._llm_decision = LLMDecision(
                    chosen_object=next_obj,
                    chosen_objects=[next_obj],
                    reasoning="",
                    confidence="high",
                )
                self._ned2_success = None
                self._transition(ReachyState.COMMANDING)
                return

            # Allt klart
            self._log_interaction(picked=obj, outcome="ok")
            if self._llm_decision and self._llm_decision.reasoning and \
               self._llm_decision.reasoning not in ("Direkt namnmatchning.", ""):
                self._reachy.confirm(self._llm_decision.reasoning)
            else:
                self._reachy.confirm(self._phrase("done", obj=obj))
            self._reachy.set_expression("happy")

        elif self._ned2_success is False:
            obj = self._llm_decision.chosen_object if self._llm_decision else None
            self._log_interaction(picked=obj, outcome="ned2_fail")
            self._reachy.confirm(self._phrase("failed"))
            self._reachy.set_expression("sad")
        else:
            # LLM hittade inget lämpligt
            self._log_interaction(outcome="no_match")
            if self._llm_decision is not None and self._llm_decision.reasoning:
                self._reachy.confirm(self._llm_decision.reasoning)
            else:
                self._reachy.confirm(self._phrase("no_match"))
            self._reachy.set_expression("neutral")

        self._reset_and_go_idle()

    def _handle_error(self) -> None:
        if not self._request_path:
            self._request_path = "ERROR"
        self._log_interaction(outcome="error")
        self._reachy.confirm(self._phrase("error"))
        self._reachy.set_expression("sad")
        self._reset_and_go_idle()

    def _handle_inventory_query(self) -> None:
        """Svarar direkt på frågor om vad som finns tillgängligt - ingen LLM behövs."""
        objects = self._tf_mgr.get_available_objects() or self._tf_mgr.get_recently_detected_objects()
        if not objects:
            self._reachy.confirm(self._phrase("see_none"))
            self._reachy.set_expression("sad")
        elif len(objects) == 1:
            self._reachy.confirm(self._phrase("see_one", name=objects[0]))
            self._reachy.set_expression("happy")
        else:
            names = ", ".join(objects[:-1]) + f" och {objects[-1]}"
            self._reachy.confirm(self._phrase("see_objects", names=names))
            self._reachy.set_expression("happy")
        self._log_interaction(outcome="inv_ok")
        self._reset_and_go_idle()

    # ── Bakgrundstrådar ─────────────────────────────────────────────────────

    def _worker_transcribe(self) -> None:
        """Kör STT i bakgrundstråd. Skriver till self._transcription och self._detected_language."""
        self._transcription, self._detected_language = self._stt.transcribe(
            self._config.speech_timeout_s,
            force_mode=self._pending_input_mode,
        )
        # Frigör stdin och återställer PTT-flaggan när STT är klar
        self._ptt.reset()
        self._reachy.set_listening(False)

    def _worker_llm(self) -> None:
        """Kör LLM-anrop i bakgrundstråd. Skriver till self._llm_decision."""
        self._llm_decision = self._a2a.decide(
            user_text=self._transcription,
            detected_objects=self._cached_detected_names,
            language=self._current_lang,
            candy_stats=self._candy_stats,
        )

    # ── Hjälpmetoder ────────────────────────────────────────────────────────

    def _spawn_worker(self, target) -> None:
        self._worker = threading.Thread(
            target=target,
            daemon=True,
            name=f"ReachyBrain-{target.__name__}",
        )
        self._worker.start()

    def _is_worker_alive(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def _match_object_name(self, text: str, available: list) -> Optional[str]:
        """
        Kollar om texten nämner ett specifikt godisnamn ur available-listan.
        Returnerar det matchade namnet (med korrekt case) eller None.

        Exempel som matchar: "ge mig en dumle", "dumle tack", "jag vill ha Dumle"
        Exempel som INTE matchar: "ge mig en godis", "något gott"
        """
        lower = text.lower()
        unique = list(dict.fromkeys(available))   # bevara ordning, ta bort dubblett
        for name in unique:
            if name.lower() in lower:
                return name
        return None

    def _is_surprise_request(self, text: str) -> bool:
        """Returnerar True om användaren vill bli överraskad."""
        lower = text.lower()
        return any(kw in lower for kw in _SURPRISE_KEYWORDS)

    def _match_all_object_names(self, text: str, available: list) -> list[str]:
        """
        Hittar ALLA godisar som nämns i texten och returnerar dem i ordning.
        Används för köbeställningar som "ge mig en Dumle och en Ahlgrens bilar".
        """
        lower = text.lower()
        return [name for name in dict.fromkeys(available) if name.lower() in lower]

    def _load_candy_stats(self) -> dict:
        """Laddar candy_memory.json från projektroten. Returnerar tom dict om filen saknas."""
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "candy_memory.json",
        )
        self._candy_stats_path = path
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    return json.load(f)
            except Exception as exc:
                print(f"[Brain] Kunde inte läsa candy_memory.json: {exc}")
        return {}

    def _save_candy_stats(self) -> None:
        """Sparar candy_memory.json till projektroten."""
        try:
            with open(self._candy_stats_path, "w", encoding="utf-8") as f:
                json.dump(self._candy_stats, f, ensure_ascii=False, indent=2)
        except Exception as exc:
            print(f"[Brain] Kunde inte spara candy_memory.json: {exc}")

    def _record_pick(self, name: str) -> None:
        """Registrerar en lyckad hämtning och sparar till minnet."""
        self._candy_stats[name] = self._candy_stats.get(name, 0) + 1
        self._save_candy_stats()
        top = sorted(self._candy_stats.items(), key=lambda x: x[1], reverse=True)[0]
        print(f"[Brain] Candy-minne: {name} +1 | Favorit: {top[0]} ({top[1]}×)")

    def _is_reset_command(self, text: str) -> bool:
        """Returnerar True om användaren vill återställa MuJoCo-scenen."""
        lower = text.lower()
        return any(kw in lower for kw in _RESET_KEYWORDS)

    def _is_inventory_query(self, text: str) -> bool:
        """
        Avgör lokalt om texten är en inventariefråga snarare än ett pick-kommando.

        Nyckelord som indikerar att användaren vill veta VAD som finns,
        inte att de vill ha något hämtat. Inget API-anrop behövs.

        Exempel som matchar: "vad finns det", "vilka godisar har du",
        "visa vad som finns", "vad ser du", "lista godis"
        """
        lower = text.lower()
        return any(kw in lower for kw in _INVENTORY_KEYWORDS)

    # ── NLU-loggning ────────────────────────────────────────────────────────

    def _init_nlu_log(self) -> str:
        """Skapar nlu_logs/-mappen och returnerar sökväg till sessionens loggfil."""
        log_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "nlu_logs",
        )
        os.makedirs(log_dir, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(log_dir, f"nlu_{ts}.jsonl")
        print(f"[NLU] Loggfil: {path}")
        return path

    def _log_interaction(self, picked: Optional[str] = None, outcome: str = "") -> None:
        """
        Loggar en komplett interaktion till konsol och JSONL-fil.

        Fält relevanta för NLU-testutvärdering:
          query          — exakt inmatad text
          detected_lang  — vad langdetect trodde (→ LANG_OK)
          active_lang    — vilket språk som användes för svar
          path           — KW | KW_SURPRISE | LLM | INV | RESET | NO_SPEECH | NO_CANDY
          picked         — vilket godis som levererades (→ PICKED)
          all_chosen     — alla godis som LLM/KW valde (multi-pick)
          outcome        — ok | no_match | ned2_fail | no_candy | no_speech | inv_ok | …
          total_s        — tid från PTT-aktivering till loggpunkten
          llm_reasoning  — LLM:ens motivering om path=LLM
          available      — vilka objekt som var synliga i scenen
        """
        elapsed = time.time() - self._request_start_time if self._request_start_time else 0.0
        entry = {
            "ts":            datetime.datetime.now().isoformat(timespec="seconds"),
            "query":         self._transcription,
            "detected_lang": self._detected_language,
            "active_lang":   self._current_lang,
            "path":          self._request_path,
            "picked":        picked,
            "all_chosen":    list(self._llm_decision.chosen_objects) if self._llm_decision else [],
            "outcome":       outcome,
            "total_s":       round(elapsed, 2),
            "llm_reasoning": self._llm_decision.reasoning if self._llm_decision else None,
            "available":     list(self._cached_detected_names),
        }
        # Konsol-sammanfattning
        print(
            f"\n[NLU] ─────────────────────────────────────────────────────\n"
            f"  Query        : {entry['query']}\n"
            f"  Detected lang: {entry['detected_lang']}  →  aktiv: {entry['active_lang']}\n"
            f"  Path         : {entry['path']}\n"
            f"  Picked       : {entry['picked']}   all={entry['all_chosen']}\n"
            f"  Outcome      : {entry['outcome']}\n"
            f"  Tid          : {entry['total_s']:.2f}s\n"
            f"────────────────────────────────────────────────────────────\n"
        )
        # Skriv till JSONL-fil
        try:
            with open(self._nlu_log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception as exc:
            print(f"[Brain] Kunde inte skriva NLU-logg: {exc}")

    def _phrase(self, key: str, **kwargs) -> str:
        """
        Hämtar en fras på aktuellt språk.
        Faller tillbaka på svenska om nyckeln saknas för det aktiva språket.
        kwargs används för strängformatering, t.ex. _phrase("fetching", obj="Dumle").
        """
        lang_dict = _PHRASES.get(self._current_lang, _PHRASES["sv"])
        text = lang_dict.get(key, _PHRASES["sv"].get(key, key))
        return text.format(**kwargs) if kwargs else text

    def _transition(self, new_state: ReachyState) -> None:
        self._state = new_state

    def _reset_and_go_idle(self) -> None:
        """Återställer all intern state och går till IDLE."""
        self._ptt.reset()
        self._transcription = None
        self._llm_decision = None
        self._ned2_success = None
        self._command_queue = []
        self._state = ReachyState.IDLE
