"""
config.py - Konfiguration för Reachy-noden

Innehåller bara de fält som Reachy-logiken behöver.
NED2-specifik konfiguration finns kvar i simulationCandytron8000/shared/Config.py.
"""


class ReachyConfig:
    def __init__(self):
        # ── Hårdvara / läge ──────────────────────────────────────────────────
        # False = Pollen Robotics SDK (daemon), True = MuJoCo sim-aktuatorer
        self.sim_mode_reachy: bool = False
        # False = riktig mikrofon + Whisper, True = tangentbordsinput
        self.sim_mode_audio: bool = False
        # True = Enter aktiverar mikrofon OCH T-tangenten aktiverar textinmatning
        # Kräver sim_mode_audio = False (real-läge)
        self.hybrid_mode_audio: bool = True

        # ── Reachy Brain ─────────────────────────────────────────────────────
        # Hz för ReachyBrain.update()-loopen
        self.reachy_sm_rate: float = 5.0
        # Marginal (sekunder) att vänta efter sm_success_linger_s innan
        # WAITING_FOR_COMMAND tolkas som tyst misslyckande
        self.sm_success_linger_s: float = 2.0

        # ── STT / Audio ──────────────────────────────────────────────────────
        # Inspelningsenhet — None = systemets default, annars sounddevice-index.
        # Kör: python -c "import sounddevice as sd; print(sd.query_devices())"
        # för att lista enheter. Exempel: 10 = streamplify Mic. USB Audio
        self.audio_input_device: int | None = 10
        # Max inspelningstid efter PTT-aktivering (sekunder)
        self.speech_timeout_s: float = 5.0
        # Whisper-modellstorlek: "tiny" | "base" | "small" | "medium" | "large"
        # "tiny" räcker för kortkommandon och är 4x snabbare än "base"
        self.whisper_model: str = "tiny"
        # Whisper-språk - None = auto-detektering
        self.whisper_language = None
        # Ljudenhet för inspelning — None = systemets standard
        # Sätt till enhetsindex eller delsträng av enhetsnamn, t.ex. "sunshine" eller 2
        # Kör: python -c "import sounddevice as sd; print(sd.query_devices())" för att lista enheter
        self.whisper_input_device = None
        # VAD: max tystnad i sekunder innan inspelningen stoppas automatiskt
        # Sätts till None för att inaktivera VAD och alltid spela in speech_timeout_s
        self.whisper_vad_silence_s: float = 1.2

        # ── LLM ──────────────────────────────────────────────────────────────
        # Backend: "claude" | "groq" | "ollama"
        self.llm_backend: str = "groq"
        # Modellnamn - måste matcha valt backend:
        #   claude:  "claude-haiku-4-5-20251001"
        #   groq:    "llama-3.1-8b-instant"
        #   ollama:  "llama3.2:3b", "mistral:7b", m.fl.
        self.llm_model: str = "llama-3.1-8b-instant"
        self.llm_max_retries: int = 2
        # Ollama-specifikt: bas-URL till lokal instans
        self.ollama_base_url: str = "http://localhost:11434/v1"

        # ── TTS (Piper) ───────────────────────────────────────────────────────
        # Katalog med .onnx-filer (relativt projektroten eller absolut sökväg)
        self.piper_voices_dir: str = "voices"
        # Standardröst vid uppstart - filnamn utan .onnx-ändelse
        self.piper_voice: str = "sv_SE-alma-medium"
        # Mappning från ISO 639-1 språkkod → röstfil (utan .onnx)
        # Lägg till fler om du laddar ner fler röster till voices/
        self.language_voice_map: dict = {
            "sv":    "sv_SE-alma-medium",
            "en":    "en_GB-semaine-medium",
            "de":    "de_DE-karlsson-low",
            "fr":    "fr_FR-gilles-low",
            "fi":    "fi_FI-harri-medium",
            "it":    "it_IT-paola-medium",
            "da":    "da_DK-talesyntese-medium",
            "no":    "no_NO-talesyntese-medium",
            # "zh":    "zh_CN-chaowen-medium",  # kräver g2pw + HuggingFace-modell, ej installerat
            # "zh-cn": "zh_CN-chaowen-medium",  # kräver g2pw + HuggingFace-modell, ej installerat
            "es":    "es_ES-carlfm-x_low",
        }

        # ── Sim-aktuatornamn (används bara om sim_mode_reachy=True) ──────────
        self.reachy_actuator_yaw: str = "reachy_yaw_body"
        self.reachy_actuator_antenna_right: str = "reachy_right_antenna"
        self.reachy_actuator_antenna_left: str = "reachy_left_antenna"
