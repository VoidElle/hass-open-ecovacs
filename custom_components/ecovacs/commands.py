"""Robot commands that deebot-client does not have or builds wrongly.

The idea of a command that remembers how the robot answered, and the known
payloads, come from ha-ecovacs-t90s (Apache License 2.0, see NOTICE).
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
import random
import time
from typing import Any, override

from deebot_client.authentication import Authenticator
from deebot_client.capabilities import CapabilityEvent
from deebot_client.commands import StationAction
from deebot_client.commands.json.charge_state import GetChargeState
from deebot_client.commands.json.common import JsonCommand
from deebot_client.device import Device
from deebot_client.event_bus import EventBus
from deebot_client.events import CustomCommandEvent, StateEvent
from deebot_client.message import HandlingResult, HandlingState
from deebot_client.models import ApiDeviceInfo, DeviceInfo, State

from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN

# Robots that answer "20011 unknown type" to the spotArea command and only
# clean rooms with freeClean: DEEBOT T50 PRO OMNI Gen3
FREE_CLEAN_ROOM_CLASSES = frozenset({"npwtuz"})

# Robots that answer "idle" to getCleanInfo_V2 in the middle of a freeClean job
# and tell their real state with getWorkState: DEEBOT T50 PRO OMNI Gen3
WORK_STATE_CLASSES = frozenset({"npwtuz"})

# Robots that go to a point and patrol: DEEBOT T50 PRO OMNI Gen3
VIDEO_JOB_CLASSES = frozenset({"npwtuz"})

# Robots the app was seen saving a room sequence on: DEEBOT T50 PRO OMNI Gen3
ROOM_SEQUENCE_CLASSES = frozenset({"npwtuz"})

_FREE_CLEAN_ROOM = 1
_FREE_CLEAN_RECTANGLE = 3
_STATION_STOP = 4


class RawCommand(JsonCommand):
    """Command with any name and arguments that keeps the answer.

    deebot-client only logs a rejected command. This one tells a robot that
    refused (``answered`` and not ``ok``) from one that did not answer.
    """

    NAME = "raw"

    def __init__(self, name: str, args: dict[str, Any] | None = None) -> None:
        """Initialize the command."""
        self.NAME = name
        super().__init__(args)
        self.answered = False
        self.ok = False
        self.code: Any = None
        self.message: str | None = None
        self.data: Any = None

    @override
    def _handle_response(
        self, event_bus: EventBus, response: dict[str, Any]
    ) -> HandlingResult:
        """Remember the answer."""
        if response.get("ret") != "ok":
            self.code = response.get("errno")
            self.message = response.get("error")
            return HandlingResult(HandlingState.FAILED)

        self.answered = True
        resp = response.get("resp")
        body = resp.get("body") if isinstance(resp, Mapping) else None
        if not isinstance(body, Mapping):
            body = {}
        self.code = body.get("code", 0)
        self.message = body.get("msg")
        self.data = body.get("data")
        self.ok = self.code in (0, "0")
        if self.ok:
            return HandlingResult.success()
        return HandlingResult(HandlingState.FAILED)

    @override
    async def _execute(
        self,
        authenticator: Authenticator,
        device_info: ApiDeviceInfo,
        event_bus: EventBus,
    ) -> tuple[HandlingResult, dict[str, Any]]:
        """Execute the command, forgetting the previous answer."""
        self.answered = self.ok = False
        self.code = self.message = self.data = None
        return await super()._execute(authenticator, device_info, event_bus)


class GetWorkState(RawCommand):
    """Ask for the state and treat the answer like a pushed onWorkState."""

    def __init__(self) -> None:
        """Initialize the command."""
        super().__init__("getWorkState")

    @override
    def _handle_response(
        self, event_bus: EventBus, response: dict[str, Any]
    ) -> HandlingResult:
        """Pass the answer on to the message handler of the device."""
        result = super()._handle_response(event_bus, response)
        if not self.ok or not isinstance(self.data, Mapping):
            return result

        event_bus.notify(CustomCommandEvent("onWorkState", response["resp"]))
        # deebot-client reports no state for a robot that does nothing. The
        # event bus keeps "docked" if the robot is in its station
        if not self.data.get("paused") and all(
            isinstance(part := self.data.get(key), Mapping)
            and part.get("state") == "idle"
            for key in ("robotState", "stationState")
        ):
            event_bus.notify(StateEvent(State.IDLE))
        return result


def with_work_state(info: DeviceInfo) -> DeviceInfo:
    """Return the device info with a state command that works on the robot."""
    if info.api["class"] not in WORK_STATE_CLASSES:
        return info
    capabilities = replace(
        info.static.capabilities,
        state=CapabilityEvent(StateEvent, [GetChargeState(), GetWorkState()]),
    )
    return replace(info, static=replace(info.static, capabilities=capabilities))


async def async_execute(device: Device, command: RawCommand) -> RawCommand:
    """Execute a command and raise if the robot did not accept it."""
    await device.execute_command(command)
    if command.ok:
        return command
    if command.answered:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_rejected",
            translation_placeholders={
                "command": command.NAME,
                "code": str(command.code),
                "message": str(command.message),
            },
        )
    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="command_no_answer",
        translation_placeholders={"command": command.NAME},
    )


def needs_free_clean(device: Device) -> bool:
    """Return if the robot cleans rooms with the freeClean command."""
    return device.device_info["class"] in FREE_CLEAN_ROOM_CLASSES


def free_clean_rooms(rooms: Sequence[float | str]) -> RawCommand:
    """Return the command that cleans rooms, in this order.

    The value is a list of ``<type>,<id>``, type 1 being a room. It has no
    number of passes: the robot uses its own "clean count" setting.
    """
    return _free_clean(f"{_FREE_CLEAN_ROOM},{int(room)}" for room in rooms)


def free_clean_zones(zones: Sequence[Sequence[int]]) -> RawCommand:
    """Return the command that cleans rectangles of x1, y1, x2, y2 on the map.

    ``3,null,x1,y1,x2,y2``, as ha-ecovacs-t90s sends it (app capture in
    deebot-client issue #2027, another model).
    """
    return _free_clean(
        f"{_FREE_CLEAN_RECTANGLE},null,{x1},{y1},{x2},{y2}" for x1, y1, x2, y2 in zones
    )


def _free_clean(elements: Iterable[str]) -> RawCommand:
    return RawCommand(
        "clean_V2",
        {
            "act": "start",
            "content": {"type": "freeClean", "value": ";".join(elements)},
        },
    )


def go_to_point(x: int, y: int) -> RawCommand:
    """Return the command that sends the robot to a point of the map."""
    return RawCommand(
        "clean_V2",
        {
            "act": "start",
            "content": {"type": "mapPoint", "value": f"{x},{y}"},
            "router": "plan",
        },
    )


def patrol() -> RawCommand:
    """Return the command that starts a patrol."""
    return _video_job("start", "patrol")


def video_job_command(act: str) -> RawCommand:
    """Return the command that pauses or stops go to point and patrol."""
    return _video_job(act, "")


def _video_job(act: str, kind: str) -> RawCommand:
    """Return a clean_V2 command with all the fields the app sends."""
    content = dict.fromkeys(("value", "count", "donotClean", "total"), "")
    return RawCommand(
        "clean_V2",
        {
            "act": act,
            "content": {"type": kind, **content},
            "router": "plan",
            "mode": "",
            # Milliseconds and three characters
            "bdTaskID": f"{time.time_ns() // 1_000_000}{random.randrange(1000):03}",
        },
    )


def get_map_rooms(map_id: str) -> RawCommand:
    """Return the command that asks for the rooms of a map with their order."""
    return RawCommand("getMapSet_V2", {"mid": map_id, "type": "ar"})


def set_room_sequence(
    map_id: str, rooms: Iterable[int], sequence: Sequence[int]
) -> RawCommand:
    """Return the command that saves the order of rooms, as the app sends it.

    Every room of the map is listed. The index is its position in the sequence,
    0 if it is not part of it.
    """
    positions = {room: index for index, room in enumerate(sequence, 1)}
    return RawCommand(
        "setMapSet_V2",
        {
            "mid": map_id,
            "subsets": [
                {
                    "index": positions.get(room, 0),
                    "type": "ar",
                    "act": "mod",
                    "mssid": str(room),
                }
                for room in rooms
            ],
        },
    )


def stop_station_action(action: StationAction) -> RawCommand:
    """Return the command that stops an action of the station."""
    return RawCommand("stationAction", {"act": _STATION_STOP, "type": action.value})
