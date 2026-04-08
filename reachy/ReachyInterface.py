"""
ReachyInterface.py - Hårdvaruabstraktion för Reachy Mini

Definierar kontraktet för all Reachy-hårdvaruåtkomst.
Kärnlogiken (ReachyBrain) anropar alltid ReachyInterface -
aldrig MuJoCo eller Reachy SDK direkt.

Sim-läge:  MuJoCo-aktuatorer + terminal-output
Real-läge: Reachy Mini SDK (reachy_mini, redan installerat)
"""

import math
import time
import threading
from typing import Optional
import numpy as np

from config import ReachyConfig


class ReachyInterface:
    """
    ANSVAR:
    - Abstrakt hårdvarugränssnitt för Reachy Mini
    - Exponera look_at(), confirm(), get_camera_frame(), set_expression()
    - Dölja skillnaden mellan MuJoCo (sim) och Reachy SDK (real)

    ANVÄNDER:
    - SimConfig (sim_mode_reachy, aktuatornamn)
    - RobotInterface (enbart i sim-läge, för aktuator-access och kameraframe)
    - reachy_mini SDK (enbart i real-läge)

    INTE ANSVARIG FÖR:
    - Beslutslogik (ReachyBrain)
    - STT / PTT
    - NED2-kommandon
    """

    def __init__(self, config: ReachyConfig, robot_interface=None):
        """
        Args:
            config:           SimConfig med sim_mode_reachy och aktuatornamn
            robot_interface:  RobotInterface-instansen (krävs i sim-läge,
                              ignoreras i real-läge)
        """
        self._config = config
        self._robot = robot_interface   # Används enbart i sim
        self._movement_manager = None
        self._recorded_moves = None
        self._piper_voice = None       # initieras i bakgrundstråd vid start
        self._tts_unavailable = False  # sätts True om Piper saknas
        self._tts_lock = threading.Lock()    # förhindrar överlappande tal
        self._piper_load_lock = threading.Lock()  # förhindrar dubbel laddning
        # Ladda Piper-rösten direkt i bakgrunden så första anropet inte dröjer
        threading.Thread(target=self._get_piper_voice, daemon=True, name="PiperPreload").start()

        if not config.sim_mode_reachy:
            self._reachy_sdk = self._init_real()
        else:
            self._reachy_sdk = None

    # ── Publik API ───────────────────────────────────────────────────────────

    def look_at(self, x: float, y: float, z: float) -> None:
        """
        Riktar Reachys huvud mot en punkt i world frame.

        Sim:  Beräknar yaw-vinkel via atan2 och sätter reachy_yaw_body.
              Stewart-plattformen (tilt) lämnas som framtida förbättring.
        Real: Delegerar till reachy.head.look_at(x, y, z).

        Args:
            x, y, z: Målpunkt i world frame (meter)
        """
        if self._config.sim_mode_reachy:
            self._sim_look_at(x, y, z)
        else:
            self._real_look_at(x, y, z)

    def confirm(self, text: str) -> None:
        """Skriver till terminalen och talar via Piper TTS."""
        print(f"[Reachy] {text}")
        if not self._tts_unavailable:
            threading.Thread(target=self._tts_worker, args=(text,), daemon=True).start()

    def speak(self, text: str) -> None:
        """Talar via Piper TTS utan att skriva till terminalen."""
        if not self._tts_unavailable:
            threading.Thread(target=self._tts_worker, args=(text,), daemon=True).start()

    def set_expression(self, state: str) -> None:
        """
        Sätter Reachys uttryck via antennerna.

        Fördefinierade states:
          "happy"    - antenner uppåt
          "thinking" - antenner halvvägs
          "sad"      - antenner nedåt
          "neutral"  - antenner i viloläge (0 rad)

        Sim:  Styr reachy_right/left_antenna-aktuatorerna.
        Real: TODO - Reachy SDK expression API.

        Args:
            state: "happy" | "thinking" | "sad" | "neutral"
        """
        if self._config.sim_mode_reachy:
            self._sim_set_expression(state)
        else:
            self._real_set_expression(state)

    def get_camera_frame(self) -> Optional[np.ndarray]:
        """
        Hämtar en frame från Reachys ögonkamera.

        Sim:  Renderar via RobotInterface (reachy_eye_camera).
        Real: TODO - OpenCV VideoCapture eller ROS2 topic.

        Returns:
            RGB-frame som np.ndarray, eller None vid fel.
        """
        if self._config.sim_mode_reachy:
            return self._sim_get_camera_frame()
        else:
            return self._real_get_camera_frame()

    # ── Sim-implementationer ─────────────────────────────────────────────────

    def _sim_look_at(self, x: float, y: float, z: float) -> None:
        """
        Beräknar yaw-vinkel till målpunkten och sätter reachy_yaw_body.

        Reachy's bas antas ligga nära origo i world frame.
        Yaw = atan2(y, x) - roterar runt Z-axeln mot målet.
        Stewart-plattformens tilt (nick) är ej implementerat ännu.
        """
        if self._robot is None:
            return

        yaw = math.atan2(y, x)
        self._robot.set_actuator(self._config.reachy_actuator_yaw, yaw)

    def _sim_set_expression(self, state: str) -> None:
        """Styr antennerna som ett enkelt uttrycksregister."""
        if self._robot is None:
            return

        # Antennvinklar (rad) per uttrycksläge
        antenna_positions = {
            "happy":    1.0,
            "thinking": 0.4,
            "sad":     -0.8,
            "neutral":  0.0,
        }
        angle = antenna_positions.get(state, 0.0)
        self._robot.set_actuator(self._config.reachy_actuator_antenna_right,  angle)
        self._robot.set_actuator(self._config.reachy_actuator_antenna_left,  -angle)

    def _sim_get_camera_frame(self) -> Optional[np.ndarray]:
        """Renderar Reachys ögonkamera via RobotInterface."""
        if self._robot is None:
            return None
        return self._robot.get_camera_frame("reachy")

    # ── Real-implementationer ────────────────────────────────────────────────

    def set_language(self, lang_code: str) -> None:
        """
        Byter TTS-röst till den som matchar lang_code.

        Slår upp röstfil i config.language_voice_map. Om ingen mappning finns
        för språket lämnas nuvarande röst oförändrad.
        Rösten laddas i bakgrunden — pågående tal påverkas inte.

        Args:
            lang_code: ISO 639-1-kod, t.ex. "sv", "en", "fr"
        """
        voice_name = self._config.language_voice_map.get(lang_code)
        if voice_name is None:
            print(f"[TTS] Ingen röst konfigurerad för '{lang_code}' — behåller nuvarande")
            return
        if voice_name == self._config.piper_voice:
            return  # redan rätt röst
        print(f"[TTS] Byter röst: {self._config.piper_voice} → {voice_name}")
        self._config.piper_voice = voice_name
        self._piper_voice = None          # tvinga omladdning vid nästa anrop
        self._tts_unavailable = False
        threading.Thread(target=self._get_piper_voice, daemon=True, name="PiperReload").start()

    def set_listening(self, listening: bool) -> None:
        """
        Aktiverar/deaktiverar lyssningsläge i MovementManager.

        Under lyssnning fryses antennerna och andningen pausas.
        No-op i sim-läge eller om MovementManager inte är initierad.
        """
        if self._movement_manager is not None:
            self._movement_manager.set_listening(listening)

    def shutdown(self) -> None:
        """
        Sätter Reachy i sovläge och kopplar ned SDK-klienten.

        Anropas av reachy_node.py vid avslut (KeyboardInterrupt eller normalt).
        Sim-läge: no-op.
        """
        if self._config.sim_mode_reachy or self._reachy_sdk is None:
            return
        if self._movement_manager is not None:
            self._movement_manager.stop()
        try:
            self._reachy_sdk.goto_sleep()
        except Exception as exc:
            print(f"[ReachyInterface] goto_sleep-fel vid avslut: {exc}")
        finally:
            try:
                self._reachy_sdk.client.disconnect()
            except Exception:
                pass

    def _init_real(self):
        """
        Initierar Reachy Mini SDK vid uppstart i real-läge.

        Kräver att reachy-mini-daemon körs (pixi run daemon-sim eller på riktigt hårdvara).
        Ansluter till localhost (sim) eller reachy-mini.local (hårdvara) automatiskt.
        Kallar wake_up() så att roboten går till startposition direkt.
        """
        try:
            from reachy_mini.reachy_mini import ReachyMini
            reachy = ReachyMini(connection_mode="auto")
            print("[ReachyInterface] Ansluten till Reachy Mini SDK")
            reachy.wake_up()
            print("[ReachyInterface] Reachy vaknad")
        except Exception as exc:
            print(f"[ReachyInterface] Kunde inte ansluta till Reachy Mini: {exc}")
            print("[ReachyInterface] Faller tillbaka till sim-läge")
            self._config.sim_mode_reachy = True
            return None

        # Starta MovementManager - ger andning, mjuka övergångar och antennfrysning
        try:
            from reachy.movement.moves import MovementManager
            self._movement_manager = MovementManager(reachy)
            self._movement_manager.start()
            print("[ReachyInterface] MovementManager startad")
        except Exception as exc:
            print(f"[ReachyInterface] MovementManager kunde inte startas: {exc}")
            self._movement_manager = None

        # Ladda emotions-biblioteket från reachy_mini SDK
        try:
            from reachy_mini.motion.recorded_move import RecordedMoves
            self._recorded_moves = RecordedMoves("pollen-robotics/reachy-mini-emotions-library")
            print("[ReachyInterface] Emotions-bibliotek laddat")
        except Exception as exc:
            print(f"[ReachyInterface] Emotions-bibliotek ej tillgängligt: {exc}")
            self._recorded_moves = None

        return reachy

    def _real_look_at(self, x: float, y: float, z: float) -> None:
        """
        Riktar huvudet mot en punkt i Reachys referensram via SDK.

        Använder look_at_world() som beräknar rätt 4×4-pose och skickar
        till daemonen. duration=0.3s ger responsiv men mjuk rörelse.
        """
        if self._reachy_sdk is None:
            return
        try:
            self._reachy_sdk.look_at_world(x, y, z, duration=0.3)
        except Exception as exc:
            print(f"[ReachyInterface] look_at_world-fel: {exc}")

    def _tts_worker(self, text: str) -> None:
        """Syntetiserar och spelar upp text via Piper. Körs i bakgrundstråd."""
        voice = self._get_piper_voice()
        if voice is None:
            return
        try:
            import subprocess
            import tempfile
            import os
            import wave
            # Dubbelkoll — en annan tråd kan ha satt flaggan sedan vi fick voice
            if self._tts_unavailable:
                return
            chunks = list(voice.synthesize(text))
            if not chunks:
                print(f"[TTS] Piper genererade inget ljud för: '{text[:40]}'")
                return
            audio = np.concatenate([
                np.frombuffer(c.audio_int16_bytes, dtype=np.int16) for c in chunks
            ])
            rate = chunks[0].sample_rate
            # Skriv till temporär WAV-fil och spela via paplay (respekterar PipeWire)
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                tmppath = tmp.name
            try:
                with wave.open(tmppath, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(rate)
                    wf.writeframes(audio.tobytes())
                with self._tts_lock:
                    subprocess.run(["paplay", tmppath], check=True)
            finally:
                os.unlink(tmppath)
        except ImportError as exc:
            # Saknad modul (t.ex. g2pw för kinesisk TTS) — markera rösten som otillgänglig
            # så att vi slutar försöka. set_language() återställer flaggan vid nästa språkbyte.
            print(f"[TTS] Fel vid uppspelning: {exc}")
            self._tts_unavailable = True
            self._piper_voice = None
        except Exception as exc:
            print(f"[TTS] Fel vid uppspelning: {exc}")

    def _get_piper_voice(self):
        """Initierar Piper-rösten med lock mot dubbel laddning."""
        if self._tts_unavailable:
            return None
        if self._piper_voice is not None:
            return self._piper_voice
        with self._piper_load_lock:
            if self._piper_voice is not None:  # dubbelkoll efter lock
                return self._piper_voice
            try:
                import os
                from piper.voice import PiperVoice
                voices_dir = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    self._config.piper_voices_dir,
                )
                model_path = os.path.join(voices_dir, f"{self._config.piper_voice}.onnx")
                self._piper_voice = PiperVoice.load(model_path)
                print(f"[TTS] Piper-röst laddad: {self._config.piper_voice}")
            except Exception as exc:
                print(f"[TTS] Piper ej tillgänglig ({exc}) - kör utan tal")
                self._tts_unavailable = True
        return self._piper_voice

    def _real_set_expression(self, state: str) -> None:
        """
        Spelar upp en inspelad känslorörelse via MovementManager.

        Mappar de fyra interna states till emotions-biblioteketsnamn.
        Faller tillbaka på antennvinklar om MovementManager eller
        emotions-biblioteket inte är tillgängliga.
        """
        if self._reachy_sdk is None:
            return

        # Mappning från interna states till emotions-bibliotekets namn
        EMOTION_MAP = {
            "happy":    "enthusiastic1",
            "thinking": "thoughtful1",
            "sad":      "downcast1",
            "neutral":  None,  # låt andningen ta över
        }

        emotion_name = EMOTION_MAP.get(state)

        if emotion_name and self._movement_manager is not None and self._recorded_moves is not None:
            try:
                from reachy.movement.emotion_moves import EmotionQueueMove
                self._movement_manager.queue_move(EmotionQueueMove(emotion_name, self._recorded_moves))
                return
            except Exception as exc:
                print(f"[ReachyInterface] EmotionQueueMove-fel ({emotion_name}): {exc}")

        # Fallback: enkla antennvinklar om emotions ej är tillgängliga
        antenna_positions = {
            "happy":    [1.0,  1.0],
            "thinking": [0.4,  0.4],
            "sad":      [-0.8, -0.8],
            "neutral":  [0.0,  0.0],
        }
        angles = antenna_positions.get(state, [0.0, 0.0])
        try:
            self._reachy_sdk.goto_target(antennas=angles, duration=0.3, body_yaw=None)
        except Exception as exc:
            print(f"[ReachyInterface] set_expression-fel: {exc}")

    def _real_get_camera_frame(self) -> Optional[np.ndarray]:
        """
        Hämtar en frame från Reachys ögonkamera via SDK.

        camera.read() returnerar BGR numpy array (OpenCV-format), samma som
        sim-varianten - inga konverteringar behövs av mottagaren.
        """
        if self._reachy_sdk is None:
            return None
        try:
            cam = self._reachy_sdk.media.camera
            if cam is None:
                return None
            return cam.read()
        except Exception as exc:
            print(f"[ReachyInterface] camera read-fel: {exc}")
            return None
