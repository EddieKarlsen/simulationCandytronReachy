"""
reachy_node.py - Reachy Mini-process

Kör hela Reachy-logiken (PTT → STT → LLM → NED2-kommando → bekräftelse)
via Pollen Robotics SDK och kommunicerar med NED2-processen via HTTP.

Startordning:
  1. cd ../simulationCandytron8000 && pixi run sim   (NED2 + API på port 8765)
  2. pixi run daemon-sim                             (Pollen MuJoCo-daemon)
  3. pixi run reachy                                 (denna fil)
"""

import sys
import time
import argparse

from config import ReachyConfig
from ned2_client import NED2Client
from ned2_adapter import NED2StateMachineAdapter, TFManagerAdapter
from reachy.PTTDetector import PTTDetector
from reachy.SpeechProcessor import SpeechProcessor
from reachy.A2A_Bridge import A2A_Bridge
from reachy.ReachyInterface import ReachyInterface
from reachy.ReachyBrain import ReachyBrain


# ── Vänta på NED2 API ───────────────────────────────────────────────────────

def wait_for_ned2(client: NED2Client, timeout: float = 60.0) -> bool:
    print("[Reachy] Väntar på NED2 API...", end="", flush=True)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if client.health():
            print(" OK")
            return True
        print(".", end="", flush=True)
        time.sleep(1.0)
    print(" TIMEOUT")
    return False


def wait_for_calibration(client: NED2Client, timeout: float = 120.0) -> bool:
    print("[Reachy] Väntar på NED2 kalibrering...", end="", flush=True)
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = client.get_status()
        if status and status.get("calibrated"):
            print(" KLAR")
            return True
        print(".", end="", flush=True)
        time.sleep(2.0)
    print(" TIMEOUT")
    return False


# ── Huvudloop ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Reachy-noden")
    parser.add_argument(
        "--sim-audio", action="store_true",
        help="Använd tangentbordsinput istället för mikrofon (bra fallback på svag hårdvara)",
    )
    parser.add_argument(
        "--hybrid-audio", action="store_true",
        help="Aktivera hybrid-läge: Enter=mikrofon, T=tangentbord",
    )
    args = parser.parse_args()

    config = ReachyConfig()
    if args.sim_audio:
        config.sim_mode_audio = True
        print("[Reachy] Kör i tangentbordsläge (--sim-audio)")
    if args.hybrid_audio:
        config.hybrid_mode_audio = True
        print("[Reachy] Hybrid-läge aktiverat (--hybrid-audio)")

    # 1. Anslut till NED2
    ned2_client = NED2Client()
    if not wait_for_ned2(ned2_client):
        print("[Reachy] NED2 svarar inte - avslutar.")
        sys.exit(1)
    if not wait_for_calibration(ned2_client):
        print("[Reachy] NED2 kalibrering ej klar - avslutar.")
        sys.exit(1)

    # 2. Bygg adaptrar (ger ReachyBrain rätt interface utan att känna till HTTP)
    ned2_sm  = NED2StateMachineAdapter(ned2_client)
    tf_mgr   = TFManagerAdapter(ned2_client)

    # 3. Bygg Reachy-pipeline
    ptt          = PTTDetector(config)
    stt          = SpeechProcessor(config)
    a2a          = A2A_Bridge(config)
    a2a.initialize()
    reachy_iface = ReachyInterface(config, robot_interface=None)
    brain        = ReachyBrain(
        config             = config,
        ptt_detector       = ptt,
        speech_processor   = stt,
        a2a_bridge         = a2a,
        ned2_state_machine = ned2_sm,
        tf_manager         = tf_mgr,
        reachy_interface   = reachy_iface,
    )

    brain.start()
    print("\n[Reachy] Pipeline igång - tryck Enter för att prata (Ctrl+C avslutar)\n")

    # 4. Update-loop för ReachyBrain FSM
    try:
        while True:
            brain.update()
            time.sleep(1.0 / (config.reachy_sm_rate * 4))  # Oversample lite för responsivitet
    except KeyboardInterrupt:
        print("\n[Reachy] Avslutar...")
        brain.stop()
        reachy_iface.shutdown()


if __name__ == "__main__":
    main()
