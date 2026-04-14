"""
SpeechProcessor.py - Tal till text för Reachy

Transkriberar ett ljudklipp till råtext.
Returnerar alltid råtext - ingen intent-logik här.
"""

from typing import Optional, Tuple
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

    def transcribe(
        self,
        timeout_s: Optional[float] = None,
        force_mode: Optional[str] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Spelar in och transkriberar tal.

        Args:
            timeout_s:   Max inspelningstid i sekunder.
                         None → använder config.speech_timeout_s
            force_mode:  "mic" eller "text" — åsidosätter sim_mode_audio.
                         Används av hybrid_mode_audio för att välja kanal per anrop.
                         None → faller tillbaka på sim_mode_audio-flaggan.

        Returns:
            Tuple (text, språkkod) — t.ex. ("ge mig en dumle", "sv").
            text är None om inget fångades. språkkod är None om ej detekterbar.
        """
        timeout = timeout_s if timeout_s is not None else self._config.speech_timeout_s

        use_text = self._config.sim_mode_audio
        if force_mode == "text":
            use_text = True
        elif force_mode == "mic":
            use_text = False

        if use_text:
            return self._sim_transcribe()
        else:
            return self._real_transcribe(timeout)

    # ── Sim-läge ────────────────────────────────────────────────────────────

    def _sim_transcribe(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Sim-läge: läser en textrad från terminalen som simulerat tal.
        Kallas från en bakgrundstråd i ReachyBrain, så input() blockerar
        inte main loop.
        Detekterar språk via langdetect om tillgängligt.
        """
        print("[STT] Vad vill du ha? > ", end="", flush=True)
        try:
            text = input().strip()
            if not text:
                return None, None
            lang = None
            try:
                from langdetect import detect_langs
                # 85% konfidens räcker som skydd — inget ordantal-krav
                # (korta fraser som "mitä sinulla" och kinesiska tecken ska fungera)
                results = detect_langs(text)
                if results and results[0].prob >= 0.85:
                    lang = results[0].lang
                    print(f"[STT] Detekterat språk: {lang} ({results[0].prob:.0%})")
                else:
                    probs = ", ".join(f"{r.lang}:{r.prob:.0%}" for r in results[:3])
                    print(f"[STT] Språk osäkert ({probs}) — behåller nuvarande")
            except Exception:
                pass
            return text, lang
        except (EOFError, KeyboardInterrupt):
            return None, None

    # ── Real-läge ───────────────────────────────────────────────────────────

    def _real_transcribe(self, timeout_s: float) -> Tuple[Optional[str], Optional[str]]:
        """
        Real-läge: spelar in via mikrofon och kör faster-whisper STT.

        Använder faster-whisper (4-5x snabbare än openai-whisper, int8-kvantisering).
        VAD stoppar inspelningen automatiskt efter whisper_vad_silence_s tystnad
        så att vi inte alltid behöver vänta full timeout_s.

        Kräver: faster-whisper, sounddevice, webrtcvad (valfritt för VAD)
        """
        try:
            import sounddevice as sd
            import numpy as np
        except ImportError as exc:
            print(f"[STT] Saknat paket: {exc}")
            return None, None

        # Ladda faster-whisper-modell vid första anrop
        if self._whisper_model is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                print("[STT] faster-whisper saknas — kör: pixi install")
                return None, None
            print(f"[STT] Laddar faster-whisper '{self._config.whisper_model}'...")
            # cpu_threads=2 begränsar CPU-användning; compute_type="int8" sparar RAM
            # Försök lokal cache först — ladda annars ner automatiskt (publik modell, ingen token krävs)
            try:
                self._whisper_model = WhisperModel(
                    self._config.whisper_model,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=2,
                    local_files_only=True,
                )
            except Exception:
                print(
                    f"[STT] Modell saknas i lokal cache — laddar ner "
                    f"'Systran/faster-whisper-{self._config.whisper_model}' från HuggingFace..."
                )
                try:
                    self._whisper_model = WhisperModel(
                        self._config.whisper_model,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=2,
                    )
                    print(f"[STT] Modell nedladdad och cachad i ~/.cache/huggingface/hub/")
                except Exception as exc:
                    print(f"[STT] Kunde inte ladda ner modellen: {exc}")
                    return None, None
            print("[STT] faster-whisper redo")

        WHISPER_RATE = 16_000  # Whisper kräver 16 kHz

        # Hämta enhetens native samplerate — undviker paInvalidSampleRate
        input_device = getattr(self._config, "whisper_input_device", None)
        device_info = sd.query_devices(device=input_device, kind="input")
        native_rate = int(device_info["default_samplerate"])
        record_rate = native_rate
        print(f"[STT] Mikrofon native samplerate: {native_rate} Hz")

        frame_ms = 30         # VAD jobbar i 30ms-frames
        frame_samples = record_rate * frame_ms // 1000

        audio_chunks: list = []
        silence_frames = 0
        speech_started = False
        max_silence_frames = (
            int(self._config.whisper_vad_silence_s * 1000 / frame_ms)
            if self._config.whisper_vad_silence_s is not None
            else None
        )

        # Försök ladda webrtcvad — faller tillbaka på fast timeout om det saknas
        # webrtcvad kräver exakt 16/32/48 kHz; används bara om native_rate matchar
        vad = None
        vad_rate = None
        if max_silence_frames is not None and native_rate in (16000, 32000, 48000):
            try:
                import webrtcvad
                vad = webrtcvad.Vad(2)  # aggressivitetsnivå 0-3
                vad_rate = native_rate
            except ImportError:
                pass

        if vad is None:
            # Ingen VAD — spela in fast timeout och transkribera
            print(f"[STT] Spelar in i {timeout_s:.0f}s (ingen VAD)...")
            audio = sd.rec(
                int(timeout_s * record_rate),
                samplerate=record_rate,
                channels=1,
                dtype="float32",
                device=input_device,
            )
            sd.wait()
            audio_flat = audio.flatten()
        else:
            # VAD-driven inspelning — stoppar efter max_silence_frames tystnad
            print(f"[STT] Lyssnar (max {timeout_s:.0f}s, tystnadsgräns {self._config.whisper_vad_silence_s}s)...")
            max_frames = int(timeout_s * 1000 / frame_ms)
            with sd.InputStream(samplerate=record_rate, channels=1, dtype="int16", device=input_device) as stream:
                for _ in range(max_frames):
                    frame, _ = stream.read(frame_samples)
                    frame_bytes = frame.tobytes()
                    audio_chunks.append(frame.copy())
                    is_speech = vad.is_speech(frame_bytes, vad_rate)
                    if is_speech:
                        speech_started = True
                        silence_frames = 0
                    elif speech_started:
                        silence_frames += 1
                        if silence_frames >= max_silence_frames:
                            break
            if not audio_chunks:
                return None, None
            audio_flat = np.concatenate(audio_chunks).flatten().astype(np.float32) / 32768.0

        # Resampla till 16 kHz om mikrofonen körde med annan samplerate
        if record_rate != WHISPER_RATE:
            try:
                from scipy.signal import resample_poly
                from math import gcd
                g = gcd(WHISPER_RATE, record_rate)
                audio_flat = resample_poly(audio_flat, WHISPER_RATE // g, record_rate // g).astype(np.float32)
            except ImportError:
                # scipy saknas — använd numpy-baserad resamplig (lägre kvalitet)
                target_len = int(len(audio_flat) * WHISPER_RATE / record_rate)
                audio_flat = np.interp(
                    np.linspace(0, len(audio_flat), target_len),
                    np.arange(len(audio_flat)),
                    audio_flat,
                ).astype(np.float32)

        # Transkribera med faster-whisper
        segments, info = self._whisper_model.transcribe(
            audio_flat,
            language=self._config.whisper_language,  # None = auto-detektering
            beam_size=3,       # lägre än default(5) = snabbare
            vad_filter=True,   # faster-whispers inbyggda VAD filtrerar tystnad
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        detected_lang = info.language if info.language else None
        if text:
            print(f"[STT] Transkriberat ({detected_lang}): '{text}'")
        return (text if text else None), detected_lang
