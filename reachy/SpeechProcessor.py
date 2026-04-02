"""
SpeechProcessor.py - Tal till text för Reachy

Transkriberar ett ljudklipp till råtext.
Returnerar alltid råtext — ingen intent-logik här.
"""

from typing import Optional
from config import ReachyConfig


class SpeechProcessor:
    """
    ANSVAR:
    - Ta emot ett PTT-event och returnera transkriberad text
    - Sim-läge: textinput direkt i terminalen
    - Real-läge: spela in via sounddevice och transkribera med Whisper
      (stöd för auto-språkdetektering: svenska + engelska)

    ANVÄNDER:
    - SimConfig (sim_mode_audio, speech_timeout_s, whisper_model, whisper_language)
    - sounddevice + openai-whisper (enbart i real-läge)

    INTE ANSVARIG FÖR:
    - PTT-detektion (PTTDetector)
    - Intent-parsning (ReachyBrain + A2A_Bridge)
    - LLM-kommunikation
    """

    def __init__(self, config: ReachyConfig):
        self._config = config
        # Whisper-modellen laddas lazy vid första real-läge anrop
        self._whisper_model = None

    def transcribe(self, timeout_s: Optional[float] = None) -> Optional[str]:
        """
        Spelar in och transkriberar tal.

        Args:
            timeout_s: Max inspelningstid i sekunder.
                       None → använder config.speech_timeout_s

        Returns:
            Transkriberad råtext, eller None om inget fångades.
        """
        timeout = timeout_s if timeout_s is not None else self._config.speech_timeout_s

        if self._config.sim_mode_audio:
            return self._sim_transcribe()
        else:
            return self._real_transcribe(timeout)

    # ── Sim-läge ────────────────────────────────────────────────────────────

    def _sim_transcribe(self) -> Optional[str]:
        """
        Sim-läge: läser en textrad från terminalen som simulerat tal.
        Kallas från en bakgrundstråd i ReachyBrain, så input() blockerar
        inte main loop.
        """
        print("[STT] Vad vill du ha? > ", end="", flush=True)
        try:
            text = input().strip()
            return text if text else None
        except (EOFError, KeyboardInterrupt):
            return None

    # ── Real-läge ───────────────────────────────────────────────────────────

    def _real_transcribe(self, timeout_s: float) -> Optional[str]:
        """
        Real-läge: spelar in via mikrofon och kör Whisper STT.

        Whisper sätter language=None för auto-detektering — det innebär att
        svenska och engelska väljs automatiskt utan konfiguration.

        Kräver: pip install openai-whisper sounddevice
        """
        try:
            import sounddevice as sd
            import whisper
            import numpy as np
        except ImportError as exc:
            print(f"[STT] Saknat paket: {exc}. Installera: pip install openai-whisper sounddevice")
            return None

        # Ladda modell vid första anrop — tar några sekunder
        if self._whisper_model is None:
            print(f"[STT] Laddar Whisper-modell '{self._config.whisper_model}'...")
            self._whisper_model = whisper.load_model(self._config.whisper_model)
            print("[STT] Whisper redo")

        whisper_rate = 16_000  # Whisper kräver 16 kHz

        # Använd konfigurerad enhet (eller systemets default om None)
        device = self._config.audio_input_device
        device_info = sd.query_devices(device=device, kind="input")
        native_rate = int(device_info["default_samplerate"])
        print(f"[STT] Spelar in i {timeout_s:.0f}s på enhet {device} ({device_info['name']}) @ {native_rate} Hz...")
        audio = sd.rec(
            int(timeout_s * native_rate),
            samplerate=native_rate,
            channels=1,
            dtype="float32",
            device=device,
        )
        sd.wait()
        print(f"[STT] Inspelning klar — max amplitud: {float(np.max(np.abs(audio))):.4f}")

        rms = float(np.sqrt(np.mean(audio ** 2)))
        if rms < 0.001:
            print("[STT] Varning: väldigt tyst ljud — mikrofon kanske inte fungerar?")

        # Resampla till 16 kHz om enheten spelade in på annan frekvens
        flat = audio.flatten()
        if native_rate != whisper_rate:
            from scipy.signal import resample_poly
            import math
            g = math.gcd(whisper_rate, native_rate)
            flat = resample_poly(flat, whisper_rate // g, native_rate // g).astype("float32")

        result = self._whisper_model.transcribe(
            flat,
            language=self._config.whisper_language,  # None = auto-detektering
            fp16=False,
        )
        text = result.get("text", "").strip()
        detected_lang = result.get("language", "?")
        print(f"[STT] Transkriberat ({detected_lang}): '{text}'")
        return text if text else None
