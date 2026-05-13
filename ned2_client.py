"""
ned2_client.py - HTTP-klient för NED2 REST API

Använder av reachy_node.py för att kommunicera med candytron8000-processen.

Endpoints:
  GET  /health      - kontrollera att NED2-servern svarar
  GET  /objects     - hämta tillgängliga/detekterade objekt
  GET  /status      - hämta NED2 state machine-status
  POST /pick        - be NED2 plocka ett objekt
  GET  /calibration - hämta positioner för reachy_base, reachy_camera, ned2_base
"""

from typing import Dict, List, Optional
import requests


class NED2Client:
    """
    Enkel synkron HTTP-klient mot NED2 API.

    Alla metoder returnerar None/False vid nätverksfel eller timeout
    så att Reachy-koden inte kraschar om NED2-noden är nere.

    Exempel:
        client = NED2Client()
        if client.health():
            objects = client.get_objects()
            print(objects["all"])
            client.pick("Dumle")
    """

    def __init__(self, base_url: str = "http://127.0.0.1:8765", timeout: float = 2.0):
        self._base = base_url.rstrip("/")
        self._timeout = timeout
        self._session = requests.Session()

    # ── Interna hjälpare ────────────────────────────────────────────────────

    def _get(self, path: str) -> Optional[Dict]:
        try:
            r = self._session.get(f"{self._base}{path}", timeout=self._timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            print(f"[NED2Client] GET {path} misslyckades: {e}")
            return None

    def _post(self, path: str, body: Dict) -> Optional[Dict]:
        try:
            r = self._session.post(f"{self._base}{path}", json=body, timeout=self._timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:
            print(f"[NED2Client] POST {path} misslyckades: {e}")
            return None

    # ── Publika metoder ─────────────────────────────────────────────────────

    def health(self) -> bool:
        """Returnerar True om NED2-servern svarar."""
        result = self._get("/health")
        return result is not None and result.get("status") == "ok"

    def get_objects(self) -> Dict[str, List[str]]:
        """
        Returnerar objekt-listor från NED2.

        Returnerat format:
            {
                "available":         ["Dumle"],   # stabila (3-frame filter)
                "recently_detected": ["Ball"],    # råa YOLO-detektioner
                "all":               ["Dumle", "Ball"],
                "calibrated":        True,
            }
        Returnerar tom dict vid fel.
        """
        result = self._get("/objects")
        if result is None:
            return {"available": [], "recently_detected": [], "all": [], "calibrated": False}
        return result

    def get_status(self) -> Optional[Dict]:
        """
        Returnerar NED2 state machine-status.

        Returnerat format:
            {
                "state":              "WAITING_FOR_COMMAND",
                "calibrated":         True,
                "discovery_complete": True,
            }
        """
        return self._get("/status")

    def pick(self, object_type: str) -> bool:
        """
        Ber NED2 plocka ett objekt.

        Returnerar True om kommandot accepterades (NED2 var i WAITING_FOR_COMMAND),
        False om NED2 var upptagen eller ett nätverksfel uppstod.
        """
        result = self._post("/pick", {"object_type": object_type})
        if result is None:
            return False
        return bool(result.get("success", False))

    def reset_scene(self) -> bool:
        """
        Ber NED2-servern återställa MuJoCo-scenen till startläget.

        Returnerar True om servern bekräftade återställningen,
        False vid fel eller om /reset-endpoint saknas.
        """
        result = self._post("/reset", {})
        if result is None:
            return False
        return bool(result.get("success", False))

    def get_calibration(self) -> Optional[Dict]:
        """
        Returnerar kalibreringsinformation.

        Returnerat format:
            {
                "calibrated":    True,
                "reachy_base":   [x, y, z],
                "reachy_camera": [x, y, z],
                "ned2_base":     [x, y, z],
            }
        """
        return self._get("/calibration")
