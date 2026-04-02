"""
ReachyBrain.py - Reachys högnivå-logik

Orkestrerar hela interaktionsflödet:
  PTT-aktivering → STT → LLM-beslut → NED2-kommando → bekräftelse → IDLE
"""

import time
import threading
from enum import Enum, auto
from typing import Dict, Optional

from config import ReachyConfig

_INVENTORY_KEYWORDS = frozenset([
    "vad finns", "vad har du", "vad ser du", "vilka",
    "finns det", "lista", "visa", "berätta vad",
    "what is", "what do you have", "what can",
])

from reachy.PTTDetector import PTTDetector
from reachy.SpeechProcessor import SpeechProcessor
from reachy.A2A_Bridge import A2A_Bridge, LLMDecision
from reachy.ReachyInterface import ReachyInterface


class ReachyState(Enum):
    IDLE             = auto()  # Väntar på PTT-aktivering
    LISTENING        = auto()  # PTT aktiv, STT körs i bakgrundstråd
    INVENTORY_QUERY  = auto()  # Användaren frågade vad som finns — svarar direkt utan LLM
    THINKING         = auto()  # LLM-anrop körs i bakgrundstråd
    COMMANDING       = auto()  # Skickar pick-kommando till NED2
    WAITING_FOR_NED2 = auto()  # Väntar på SUCCESS eller ERROR från NED2
    CONFIRMING       = auto()  # Berättar för användaren vad som hände
    ERROR            = auto()  # Oväntat fel — återställs till IDLE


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
    - ReachyInterface (confirm, look_at, set_expression — aldrig SDK/MuJoCo direkt)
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

        # Delade resultat mellan bakgrundstrådar och update()-loopen
        self._transcription: Optional[str] = None
        self._llm_decision: Optional[LLMDecision] = None
        # None = okänt, True = NED2 lyckades, False = NED2 misslyckades
        self._ned2_success: Optional[bool] = None

        self._worker: Optional[threading.Thread] = None
        # Snapshot av get_available_objects() tagen i _handle_listening,
        # precis innan LLM-tråden spawnas. Stabilt underlag — ändras inte
        # av tf_mgr-uppdateringar medan LLM-anropet pågår.
        self._cached_detected_names: list[str] = []
        # Tidsstämpel när kommandot skickades till NED2.
        # Används för att skilja "NED2 lyckades och resettat" från
        # "NED2 misslyckades direkt" i _handle_waiting_for_ned2.
        self._command_sent_time: float = 0.0

    def start(self) -> None:
        """Startar PTT-detektorn. Anropas av RobotKernel vid init."""
        self._ptt.start()
        print("[Reachy] Redo — tryck Enter i terminalen för att aktivera (sim-läge)")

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
        self._reachy.confirm("Jag lyssnar...")
        self._transcription = None
        self._llm_decision = None
        self._ned2_success = None
        # Pausa PTT-trådens stdin-läsning innan STT tar över stdin
        self._ptt.pause_stdin()
        self._reachy.set_listening(True)
        self._transition(ReachyState.LISTENING)
        self._reachy.speak("Vad vill du ha?")
        # Rensa telemetri-raden så att input()-prompten inte blandas med status
        print("\r" + " " * 80 + "\r", end="", flush=True)
        self._spawn_worker(self._worker_transcribe)

    def _handle_listening(self) -> None:
        if self._is_worker_alive():
            return  # STT-tråden är fortfarande aktiv

        if not self._transcription:
            self._reachy.confirm("Jag uppfattade inget — försök igen.")
            self._reachy.set_expression("neutral")
            self._reset_and_go_idle()
            return

        print(f"[Brain] Transkription: '{self._transcription}'")

        # Klassificera intent lokalt — ingen API-runda för enkla frågor
        if self._is_inventory_query(self._transcription):
            self._transition(ReachyState.INVENTORY_QUERY)
            return

        # Pick-intent: kräver LLM för att välja rätt objekt
        self._cached_detected_names = (
            self._tf_mgr.get_available_objects()
            or self._tf_mgr.get_recently_detected_objects()
        )
        if not self._cached_detected_names:
            self._reachy.confirm("Jag ser inget godis på bordet just nu.")
            self._reachy.set_expression("sad")
            self._reset_and_go_idle()
            return

        # Namnmatchning: om användaren nämner ett specifikt godisnamn direkt →
        # hoppa över LLM och gå direkt till COMMANDING.
        direct_match = self._match_object_name(self._transcription, self._cached_detected_names)
        if direct_match:
            self._llm_decision = LLMDecision(
                chosen_object=direct_match,
                reasoning="Direkt namnmatchning — inget LLM-anrop behövdes.",
                confidence="high",
            )
            self._reachy.set_expression("happy")
            self._transition(ReachyState.COMMANDING)
            return

        self._reachy.set_expression("thinking")
        self._transition(ReachyState.THINKING)
        self._spawn_worker(self._worker_llm)

    def _handle_thinking(self) -> None:
        if self._is_worker_alive():
            return  # LLM-tråden är fortfarande aktiv

        if self._llm_decision is not None and self._llm_decision.chosen_object is not None:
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
            self._reachy.confirm(f"Jag hämtar {obj} till dig!")
            self._reachy.set_expression("happy")
            self._transition(ReachyState.WAITING_FOR_NED2)
        else:
            # NED2 är upptagen — försöker igen nästa update-cykel
            self._reachy.confirm("NED2 är inte redo ännu, väntar...")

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
            # innan vi tolkar det som tyst fel — annars kan vi missa ett SUCCESS som
            # redan hann återställas till WAITING_FOR_COMMAND.
            linger = getattr(self._config, "sm_success_linger_s", 2.0)
            if time.time() - self._command_sent_time > linger + 1.0:
                self._ned2_success = False
                self._transition(ReachyState.CONFIRMING)

    def _handle_confirming(self) -> None:
        if self._ned2_success is True:
            obj = self._llm_decision.chosen_object if self._llm_decision else "objektet"
            self._reachy.confirm(f"Klart! {obj} är levererat till din dryck.")
            self._reachy.set_expression("happy")
        elif self._ned2_success is False:
            self._reachy.confirm("Tyvärr misslyckades jag — försök igen.")
            self._reachy.set_expression("sad")
        else:
            # LLM hittade inget lämpligt — tala ut LLM:ens förklaring om den finns
            if self._llm_decision is not None and self._llm_decision.reasoning:
                self._reachy.confirm(self._llm_decision.reasoning)
            else:
                self._reachy.confirm("Jag hittade inget passande godis för det du bad om.")
            self._reachy.set_expression("neutral")

        self._reset_and_go_idle()

    def _handle_error(self) -> None:
        self._reachy.confirm("Ett oväntat fel inträffade — återställer.")
        self._reachy.set_expression("sad")
        self._reset_and_go_idle()

    def _handle_inventory_query(self) -> None:
        """Svarar direkt på frågor om vad som finns tillgängligt — ingen LLM behövs."""
        # Föredra stabila (3-frame) objekt; fall back på senaste YOLO-snapshot
        # om stabilitetsfiltraret ännu inte hunnit fyllas.
        objects = self._tf_mgr.get_available_objects() or self._tf_mgr.get_recently_detected_objects()
        if not objects:
            self._reachy.confirm("Just nu ser jag inget godis på bordet.")
            self._reachy.set_expression("sad")
        elif len(objects) == 1:
            self._reachy.confirm(f"Jag ser {objects[0]} på bordet.")
            self._reachy.set_expression("happy")
        else:
            names = ", ".join(objects[:-1]) + f" och {objects[-1]}"
            self._reachy.confirm(f"Jag ser {names} på bordet.")
            self._reachy.set_expression("happy")
        self._reset_and_go_idle()

    # ── Bakgrundstrådar ─────────────────────────────────────────────────────

    def _worker_transcribe(self) -> None:
        """Kör STT i bakgrundstråd. Skriver till self._transcription."""
        try:
            self._transcription = self._stt.transcribe(self._config.speech_timeout_s)
        except Exception as exc:
            print(f"[STT] FEL i transkribering: {exc}")
            self._transcription = None
        finally:
            # Frigör stdin och återställer PTT-flaggan när STT är klar
            self._ptt.reset()
            self._reachy.set_listening(False)

    def _worker_llm(self) -> None:
        """Kör LLM-anrop i bakgrundstråd. Skriver till self._llm_decision."""
        self._llm_decision = self._a2a.decide(
            user_text=self._transcription,
            detected_objects=self._cached_detected_names,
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

    def _transition(self, new_state: ReachyState) -> None:
        self._state = new_state

    def _reset_and_go_idle(self) -> None:
        """Återställer all intern state och går till IDLE."""
        self._ptt.reset()
        self._transcription = None
        self._llm_decision = None
        self._ned2_success = None
        self._state = ReachyState.IDLE
