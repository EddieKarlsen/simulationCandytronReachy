"""
PTTDetector.py - Push-to-Talk aktivering för Reachy

Sim-läge:  Enter-tangent i terminalen togglar PTT
Real-läge: Knapp-event från ESP32 BLE HID (eller annan hårdvara) - stub
"""

import time
import threading
from config import ReachyConfig


class PTTDetector:
    """
    ANSVAR:
    - Detektera när användaren aktiverar PTT (Push-to-Talk)
    - Exponera is_active() för ReachyBrain att polla
    - Köra lyssnandet i bakgrundstråd (blockerar aldrig main loop)
    - Pausa stdin-läsningen medan SpeechProcessor är aktiv

    ANVÄNDER:
    - SimConfig (sim_mode_audio)
    - threading (bakgrundstråd)

    INTE ANSVARIG FÖR:
    - Vad användaren säger (SpeechProcessor)
    - LLM-kommunikation (A2A_Bridge)
    - NED2-kommandon (ReachyBrain)
    """

    def __init__(self, config: ReachyConfig):
        self._config = config
        self._active: bool = False
        # _stdin_paused: True medan SpeechProcessor äger stdin
        self._stdin_paused: bool = False
        self._running: bool = False
        self._thread: threading.Thread | None = None
        # "mic" eller "text" — vilket inputläge som triggades senast
        self._pending_mode: str = "mic"

    def start(self) -> None:
        """Startar bakgrundstråden för PTT-detektion."""
        self._running = True
        self._thread = threading.Thread(
            target=self._monitor_loop,
            daemon=True,
            name="PTTDetector",
        )
        self._thread.start()

    def stop(self) -> None:
        """Stoppar bakgrundstråden."""
        self._running = False

    def is_active(self) -> bool:
        """True om PTT är aktiverat och ReachyBrain ska börja lyssna."""
        return self._active

    def pause_stdin(self) -> None:
        """
        Låser PTT-tråden från att anropa input() igen.
        Anropas av ReachyBrain precis innan SpeechProcessor.transcribe() startar,
        så att de två inte tävlar om stdin.
        """
        self._stdin_paused = True

    def get_pending_mode(self) -> str:
        """Returnerar vilket inputläge som senast trigga PTT: 'mic' eller 'text'."""
        return self._pending_mode

    def reset(self) -> None:
        """
        Återställer PTT-status och frigör stdin-låset.
        Anropas av ReachyBrain när en hel interaktionscykel är klar
        (oavsett om det gick bra eller dåligt).
        """
        self._active = False
        self._stdin_paused = False
        self._pending_mode = "mic"

    # ── Interna trådar ──────────────────────────────────────────────────────

    def _monitor_loop(self) -> None:
        if self._config.sim_mode_audio:
            self._sim_monitor()
        else:
            self._real_monitor()

    def _sim_monitor(self) -> None:
        """
        Sim-läge: En tom Enter-tangenttryckning aktiverar PTT.
        'r' + Enter återställer scenen.
        Tråden pausar sig självt medan SpeechProcessor äger stdin
        för att undvika att de två input()-anropen kolliderar.
        """
        print("\n[PTT] Sim-läge - tryck Enter för att prata med Reachy\n")
        while self._running:
            if self._stdin_paused:
                time.sleep(0.05)
                continue
            try:
                input()  # Blockerar tills Enter trycks
            except (EOFError, KeyboardInterrupt):
                break

            # Kontrollera igen - kan ha blivit pausad medan vi väntade
            if self._stdin_paused or not self._running:
                continue

            self._active = True

    def _real_monitor(self) -> None:
        """
        Real-läge: Lyssnar på tangenter via pynput (blockerar inte stdin).

        Enter → mikrofon
        T     → textinmatning (bara i hybrid_mode_audio)

        Framtida utökning: byt Key.enter mot F13 för ESP32 BLE HID-knapp.
        """
        try:
            from pynput import keyboard
        except ImportError:
            print("[PTT] pynput saknas - installera med: pixi install")
            return

        hybrid = self._config.hybrid_mode_audio
        if hybrid:
            print("\n[PTT] Tryck Enter för att tala | T för att skriva\n")
        else:
            print("\n[PTT] Tryck Enter för att prata med Reachy\n")

        def on_press(key):
            if not self._running:
                return False  # stoppar lyssnaren
            if self._stdin_paused:
                return
            if key == keyboard.Key.enter:
                self._pending_mode = "mic"
                self._active = True
            elif hybrid:
                try:
                    char = key.char
                except AttributeError:
                    char = None
                if char and char.lower() == "t":
                    self._pending_mode = "text"
                    self._active = True

        with keyboard.Listener(on_press=on_press) as listener:
            while self._running:
                time.sleep(0.1)
            listener.stop()
