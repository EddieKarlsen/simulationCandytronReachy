# simulationCandytronReachy — Reachy Node

The Reachy Mini process in the Candytron 8000 system. Handles voice interaction, decision-making, and coordination with the NED2 robot arm.

## System Overview

```
┌─────────────────────────────────────┐     HTTP :8765     ┌──────────────────────────────┐
│   simulationCandytronReachy         │ ◄────────────────► │  simulationCandytron8000     │
│                                     │                    │                              │
│  PTT → STT → LLM → Confirmation     │                    │  NED2 arm + MuJoCo + YOLO    │
│  Piper TTS  |  Reachy Mini SDK      │                    │  REST API (/pick /status …)  │
└─────────────────────────────────────┘                    └──────────────────────────────┘
```

## Startup Order

```bash
# 1. Start the NED2 process (in simulationCandytron8000)
cd ../simulationCandytron8000
pixi run sim

# 2. Start the Reachy daemon (MuJoCo bridge)
pixi run daemon-sim

# 3. Start the Reachy node (this repo)
pixi run reachy
```

### Flags

| Flag | Effect |
|---|---|
| *(none)* | Microphone input, Enter key activates PTT |
| `--sim-audio` | Keyboard text input instead of microphone |
| `--hybrid-audio` | Enter = microphone, T = keyboard text input |

## Interaction Flow

```
User presses Enter / T
  └─► PTTDetector activates
        └─► SpeechProcessor transcribes (faster-whisper, VAD)
              └─► ReachyBrain classifies intent locally:
                    ├── Reset command    → reset MuJoCo scene directly
                    ├── Inventory query  → list objects directly, no LLM
                    ├── Surprise request → random selection
                    ├── Direct name match→ pick without LLM call
                    └── Everything else  → A2A_Bridge (LLM decision)
                          └─► NED2Client POST /pick
                                └─► Waits for SUCCESS/ERROR
                                      └─► Piper TTS confirms
```

## Components

| File | Responsibility |
|---|---|
| `reachy_node.py` | Entry point — builds pipeline, runs FSM loop |
| `config.py` | All configuration (STT, LLM, TTS, modes) |
| `reachy/ReachyBrain.py` | FSM with 8 states, queue handling, candy statistics |
| `reachy/A2A_Bridge.py` | LLM bridge — Agent Card, API calls, response validation |
| `reachy/SpeechProcessor.py` | faster-whisper STT, VAD, resampling, sim/real modes |
| `reachy/PTTDetector.py` | Push-to-Talk background thread (Enter / T / BLE button) |
| `reachy/ReachyInterface.py` | Hardware abstraction — Piper TTS, antennas, camera |
| `ned2_client.py` | HTTP client for the NED2 REST API |
| `ned2_adapter.py` | Adapter pattern — hides HTTP behind StateMachine/TFManager interface |

## Configuration (`config.py`)

### LLM Backend

Set with `llm_backend`:

| Backend | Model (default) | Requires |
|---|---|---|
| `"groq"` | `llama-3.1-8b-instant` | `GROQ_API_KEY` in `.env` |
| `"claude"` | `claude-haiku-4-5-20251001` | `ANTHROPIC_API_KEY` in environment |
| `"ollama"` | `llama3.2:3b` | Local Ollama instance |

### STT (Whisper)

```python
config.whisper_model = "tiny"      # tiny / base / small / medium / large
config.whisper_language = None     # None = automatic language detection
config.whisper_vad_silence_s = 1.2 # seconds of silence before recording stops
```

### TTS (Piper)

Voice models are stored in `voices/` as `.onnx` files. Change the default voice:

```python
config.piper_voice = "sv_SE-alma-medium"
```

The voice switches automatically when Whisper detects a different language.

## Language Support

| Language | Voice |
|---|---|
| Swedish | `sv_SE-alma-medium` |
| English | `en_GB-semaine-medium` |
| German | `de_DE-karlsson-low` |
| French | `fr_FR-gilles-low` |
| Finnish | `fi_FI-harri-medium` |
| Italian | `it_IT-paola-medium` |
| Danish | `da_DK-talesyntese-medium` |
| Norwegian | `no_NO-talesyntese-medium` |
| Spanish | `es_ES-carlfm-x_low` |

## Candy Memory

Every successful pick is saved to `candy_memory.json`. The statistics are passed to the LLM as context so that popular choices are prioritised.

```json
{
  "Dumle": 36,
  "NutcremePear": 9
}
```

## Installation

```bash
# Requires pixi (https://pixi.sh) and wget
bash setup.sh
```

The setup script handles everything in order:
1. Installs all conda and PyPI dependencies via pixi
2. Prompts for your `GROQ_API_KEY` and creates `.env`
3. Downloads all Piper TTS voice models into `voices/`
4. Pre-downloads the faster-whisper STT model (avoids a delay on first use)
5. Downloads the Reachy Mini emotions library from HuggingFace

**System requirement:** `paplay` is needed for TTS audio output.
```bash
sudo apt install pulseaudio-utils
```

## Acknowledgements

This project builds on the work of several excellent open-source projects and companies:

- **[Pollen Robotics](https://www.pollen-robotics.com/)** — creators of the Reachy Mini robot and the `reachy-mini` Python SDK that makes controlling the hardware straightforward.
- **[OpenAI Whisper](https://github.com/openai/whisper)** / **[faster-whisper](https://github.com/SYSTRAN/faster-whisper)** by SYSTRAN — the speech recognition engine powering the voice input. faster-whisper provides a 4–5× speedup over the original via CTranslate2 and int8 quantisation.
- **[Piper TTS](https://github.com/rhasspy/piper)** by Rhasspy — the local neural text-to-speech engine used for all voice output. Runs fully offline with high-quality ONNX voice models.
- **[MuJoCo](https://mujoco.org/)** by Google DeepMind — the physics simulator used for development and testing without physical hardware.
- **[webrtcvad](https://github.com/wiseman/py-webrtcvad)** — Google's WebRTC Voice Activity Detection, used to stop recordings automatically when the user stops speaking.
- **[Groq](https://groq.com/)** — ultra-fast LLM inference API used as the default backend for candy-picking decisions.
- **[pixi](https://pixi.sh/)** by prefix.dev — the conda/PyPI environment manager that keeps all dependencies reproducible across machines.
