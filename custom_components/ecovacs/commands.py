"""Robot commands that deebot-client does not have or builds wrongly.

The idea of a command that remembers how the robot answered, and the known
payloads, come from ha-ecovacs-t90s (Apache License 2.0, see NOTICE).
"""

from collections.abc import Mapping, Sequence
from typing import Any, override

from deebot_client.authentication import Authenticator
from deebot_client.commands import StationAction
from deebot_client.commands.json.common import JsonCommand
from deebot_client.device import Device
from deebot_client.event_bus import EventBus
from deebot_client.message import HandlingResult, HandlingState
from deebot_client.models import ApiDeviceInfo

from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN

# Robots that answer "20011 unknown type" to the spotArea command and only
# clean rooms with freeClean: DEEBOT T50 PRO OMNI Gen3
FREE_CLEAN_ROOM_CLASSES = frozenset({"npwtuz"})

_FREE_CLEAN_ROOM = 1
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
    return RawCommand(
        "clean_V2",
        {
            "act": "start",
            "content": {
                "type": "freeClean",
                "value": ";".join(f"{_FREE_CLEAN_ROOM},{int(room)}" for room in rooms),
            },
        },
    )


def stop_station_action(action: StationAction) -> RawCommand:
    """Return the command that stops an action of the station."""
    return RawCommand("stationAction", {"act": _STATION_STOP, "type": action.value})
