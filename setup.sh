#!/usr/bin/env bash
# Setup script for simulationCandytronReachy
# Run this instead of 'pixi install' to handle native library dependencies.
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PIXI_ENV="$SCRIPT_DIR/.pixi/envs/default"

# Step 0: Check system dependencies and .env
echo "==> Checking system dependencies..."

if ! command -v wget &>/dev/null; then
    echo "ERROR: wget is required. Install it with: sudo apt install wget"
    exit 1
fi

if ! command -v paplay &>/dev/null; then
    echo "WARNING: paplay not found — Piper TTS audio output will not work."
    echo "         Install it with: sudo apt install pulseaudio-utils"
fi

ENV_FILE="$SCRIPT_DIR/.env"
if [ ! -f "$ENV_FILE" ]; then
    echo ""
    echo "  No .env file found. Candytron needs an LLM API key to make decisions."
    echo "  Default backend: Groq (fast, free tier available at https://console.groq.com)"
    echo ""
    read -rp "  Enter your GROQ_API_KEY (or press Enter to skip and add it manually later): " groq_key
    if [ -n "$groq_key" ]; then
        echo "GROQ_API_KEY=$groq_key" > "$ENV_FILE"
        echo "  .env created."
    else
        echo "  Skipped. Remember to create .env with GROQ_API_KEY=your_key before running."
    fi
else
    echo "  .env already exists, skipping."
fi

# Step 1: Install conda packages first so their pkgconfig files are available
echo "==> Installing conda packages..."
pixi install --no-lockfile-update 2>/dev/null || pixi install

# Step 2: Build PyGObject with access to conda's cairo + system expat
echo "==> Building PyGObject with native libraries..."
export PKG_CONFIG_PATH="$PIXI_ENV/lib/pkgconfig:/usr/lib/x86_64-linux-gnu/pkgconfig:/usr/share/pkgconfig"
pixi install

# Step 3: Verify gi is importable (can go missing if conda pygobject overrides PyPI)
if ! pixi run python -c "import gi" 2>/dev/null; then
    echo "==> Fixing PyGObject installation..."
    pixi run pip install --force-reinstall --no-deps "PyGObject>=3.42.2,<=3.46.0"
fi

# Step 4: Download Piper TTS voice models from HuggingFace
echo "==> Downloading Piper TTS voices from HuggingFace..."
VOICES_DIR="$SCRIPT_DIR/voices"
mkdir -p "$VOICES_DIR"

PIPER_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0"

download_voice() {
    local name="$1"       # e.g. sv_SE-alma-medium
    local lang="$2"       # e.g. sv
    local locale="$3"     # e.g. sv_SE
    local speaker="$4"    # e.g. alma
    local quality="$5"    # e.g. medium

    local url="$PIPER_BASE/$lang/$locale/$speaker/$quality/$name"

    if [ ! -f "$VOICES_DIR/$name.onnx" ]; then
        echo "  Downloading $name..."
        wget -q --show-progress -O "$VOICES_DIR/$name.onnx"      "$url.onnx"
        wget -q --show-progress -O "$VOICES_DIR/$name.onnx.json" "$url.onnx.json"
    else
        echo "  $name already present, skipping."
    fi
}

download_voice "sv_SE-alma-medium"        sv sv_SE alma     medium
download_voice "en_GB-semaine-medium"     en en_GB semaine  medium
download_voice "de_DE-karlsson-low"       de de_DE karlsson low
download_voice "fr_FR-gilles-low"         fr fr_FR gilles   low
download_voice "fi_FI-harri-medium"       fi fi_FI harri    medium
download_voice "it_IT-paola-medium"       it it_IT paola    medium
download_voice "da_DK-talesyntese-medium" da da_DK talesyntese medium
download_voice "no_NO-talesyntese-medium" no no_NO talesyntese medium
download_voice "es_ES-carlfm-x_low"       es es_ES carlfm   x_low

# Step 5: Pre-download the faster-whisper STT model (avoids a 30-60s delay on first use)
WHISPER_MODEL="${WHISPER_MODEL:-tiny}"
echo "==> Pre-downloading faster-whisper '$WHISPER_MODEL' model..."
pixi run python -c "
from faster_whisper import WhisperModel
import sys
model = '$WHISPER_MODEL'
try:
    WhisperModel(model, device='cpu', compute_type='int8', local_files_only=True)
    print(f'  Model already cached.')
except Exception:
    print(f'  Downloading faster-whisper-{model} from HuggingFace...')
    WhisperModel(model, device='cpu', compute_type='int8')
    print(f'  Done.')
"

# Step 6: Download emotions library from HuggingFace (~50MB, pollen-robotics/reachy-mini-emotions-library)
echo "==> Downloading Reachy Mini emotions library from HuggingFace (~50MB)..."
pixi run download-emotions

echo ""
echo "==> Setup complete!"
echo ""
echo "    Start order:"
echo "      1. cd ../simulationCandytron8000 && pixi run sim"
echo "      2. pixi run daemon-sim"
echo "      3. pixi run reachy"
