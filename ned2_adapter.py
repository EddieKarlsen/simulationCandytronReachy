"""
ned2_adapter.py - Adaptrar som ger NED2Client samma interface
som StateMachine och TransformManager i candytron8000.

ReachyBrain anropar:
  ned2_sm.send_command(command, object_type, target) -> bool
  ned2_sm.get_current_state()                        -> NED2State

  tf_mgr.get_available_objects()                     -> list[str]
  tf_mgr.get_recently_detected_objects()             -> list[str]

Dessa adaptrar implementerar exakt det kontraktet via HTTP.
"""

from enum import Enum, auto
from ned2_client import NED2Client


class NED2State(Enum):
    """
    Delmängd av NED2 State enum - bara de states ReachyBrain bryr sig om.
    Mappas från strängar i /status-svaret.
    """
    WAITING_FOR_COMMAND = auto()
    SUCCESS             = auto()
    ERROR               = auto()
    UNKNOWN             = auto()   # Nätverksfel eller okänd state


_STATE_MAP = {
    "WAITING_FOR_COMMAND": NED2State.WAITING_FOR_COMMAND,
    "SUCCESS":             NED2State.SUCCESS,
    "ERROR":               NED2State.ERROR,
}


class NED2StateMachineAdapter:
    """
    Wrapping av NED2Client med StateMachine-interface.

    ReachyBrain kan använda denna instans exakt som det använder
    StateMachine i candytron8000 - utan att veta om det sker via HTTP.
    """

    def __init__(self, client: NED2Client):
        self._client = client

    def send_command(self, command: str, object_type: str, target: str) -> bool:
        """Skickar pick-kommando till NED2 via POST /pick."""
        return self._client.pick(object_type)

    def get_current_state(self) -> NED2State:
        """Hämtar NED2:s nuvarande state via GET /status."""
        status = self._client.get_status()
        if status is None:
            return NED2State.UNKNOWN
        return _STATE_MAP.get(status.get("state", ""), NED2State.UNKNOWN)

    def reset_scene(self) -> bool:
        """Ber NED2-servern återställa MuJoCo-scenen till startläget."""
        return self._client.reset_scene()


class TFManagerAdapter:
    """
    Wrapping av NED2Client med TransformManager-interface.

    Exponerar get_available_objects() och get_recently_detected_objects()
    precis som TransformManager i candytron8000 gör - data kommer via
    GET /objects.
    """

    def __init__(self, client: NED2Client):
        self._client = client

    def get_available_objects(self) -> list:
        """Stabila objekt (3-frame filter passerat)."""
        return self._client.get_objects().get("available", [])

    def get_recently_detected_objects(self) -> list:
        """Råa YOLO-detektioner utan stabilitetsfilter."""
        return self._client.get_objects().get("recently_detected", [])
