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
        self.sim_mode_audio: bool = True

        # ── Reachy Brain ─────────────────────────────────────────────────────
        # Hz för ReachyBrain.update()-loopen
        self.reachy_sm_rate: float = 5.0
        # Marginal (sekunder) att vänta efter sm_success_linger_s innan
        # WAITING_FOR_COMMAND tolkas som tyst misslyckande
        self.sm_success_linger_s: float = 2.0

        # ── STT / Audio ──────────────────────────────────────────────────────
        # Max inspelningstid efter PTT-aktivering (sekunder)
        self.speech_timeout_s: float = 5.0
        # Whisper-modellstorlek: "tiny" | "base" | "small" | "medium" | "large"
        self.whisper_model: str = "base"
        # Whisper-språk - None = auto-detektering (svenska + engelska)
        self.whisper_language = None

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
        # Aktiv röst - filnamn utan .onnx-ändelse
        # Tillgängliga röster i voices/: sv_SE-alma-medium, en_GB-semaine-medium,
        #   de_DE-karlsson-low, fr_FR-gilles-low, fi_FI-harri-medium, m.fl.
        self.piper_voice: str = "sv_SE-alma-medium"

        # ── Sim-aktuatornamn (används bara om sim_mode_reachy=True) ──────────
        self.reachy_actuator_yaw: str = "reachy_yaw_body"
        self.reachy_actuator_antenna_right: str = "reachy_right_antenna"
        self.reachy_actuator_antenna_left: str = "reachy_left_antenna"
