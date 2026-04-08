#!/usr/bin/env bash
# Setup script for simulationCandytronReachy
# Run this instead of 'pixi install' to handle native library dependencies.
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PIXI_ENV="$SCRIPT_DIR/.pixi/envs/default"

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

# Step 4: Pre-ladda emotions-biblioteket från HuggingFace (~50MB, pollen-robotics/reachy-mini-emotions-library)
echo "==> Laddar ner emotions-bibliotek från HuggingFace (~50MB)..."
pixi run download-emotions

echo "==> Setup complete. Run 'pixi run daemon-sim' to start the simulation."
