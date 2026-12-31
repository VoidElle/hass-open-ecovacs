"""Tests of what this fork changes, with a simulated robot."""

import asyncio
import base64
from collections.abc import AsyncGenerator
from compression import zstd
from datetime import datetime, timedelta
import json
import logging
import lzma
from pathlib import Path
import ssl
from types import SimpleNamespace
from typing import Any
from unittest.mock import ANY, AsyncMock, MagicMock, patch

from deebot_client.command import Command
from deebot_client.device import Device
from deebot_client.events import (
    AvailabilityEvent,
    CleanJobStatus,
    CleanLogEntry,
    CleanLogEvent,
    MapInfoEvent,
    Position,
    PositionsEvent,
    RoomsEvent,
    StateEvent,
    StationEvent,
)
from deebot_client.events.station import State as StationState
from deebot_client.models import Room, State
from deebot_client.rs.map import PositionType
import httpx2
import pytest
import voluptuous as vol
from webrtc_models import RTCIceCandidateInit

from custom_components.ecovacs import drive, live_view, sensor
from custom_components.ecovacs.config_flow import EcovacsConfigFlow
from custom_components.ecovacs.diagnostics import async_get_config_entry_diagnostics
from custom_components.ecovacs.extras import WASH_INFO, DeviceExtras
from custom_components.ecovacs.live_view_webrtc import (
    _media_summary,
)
from homeassistant.components.camera import StreamType
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.requirements import RequirementsNotFound
from homeassistant.util import dt as dt_util

from .conftest import FakeRobot


def entity(hass: HomeAssistant, platform: str, key: str) -> str:
    """Return the entity ID of a key."""
    entity_id = er.async_get(hass).async_get_entity_id(
        platform, "ecovacs", f"robot-id_{key}"
    )
    assert entity_id, key
    return entity_id


def value(hass: HomeAssistant, platform: str, key: str) -> str:
    """Return the state of a key."""
    state = hass.states.get(entity(hass, platform, key))
    assert state, key
    return state.state


@pytest.mark.usefixtures("mqtt")
@pytest.mark.parametrize("rooms", [[5], [5, 6], "5,6"])
async def test_rooms(hass: HomeAssistant, robot: FakeRobot, rooms: list | str) -> None:
    """Rooms are cleaned with freeClean, not with spotArea."""
    await hass.services.async_call(
        "vacuum",
        "send_command",
        {
            "entity_id": entity(hass, "vacuum", "vacuum"),
            "command": "spot_area",
            "params": {"rooms": rooms},
        },
        blocking=True,
    )
    expected = "1,5" if rooms == [5] else "1,5;1,6"
    assert robot.sent[-1] == (
        "clean_V2",
        {"act": "start", "content": {"type": "freeClean", "value": expected}},
    )


@pytest.mark.usefixtures("mqtt")
async def test_rejected_and_offline(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A refused command is an error in Home Assistant."""
    call = (
        "vacuum",
        "send_command",
        {
            "entity_id": entity(hass, "vacuum", "vacuum"),
            "command": "spot_area",
            "params": {"rooms": [5]},
        },
    )
    robot.rejected["clean_V2"] = (20011, "unknown type")
    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(*call, blocking=True)
    assert error.value.translation_key == "command_rejected"
    robot.online = False
    with pytest.raises(HomeAssistantError) as error:
        await hass.services.async_call(*call, blocking=True)
    assert error.value.translation_key == "command_no_answer"


@pytest.mark.usefixtures("mqtt")
@pytest.mark.parametrize(
    ("key", "current", "option", "sent"),
    [
        ("cleaning_speed", "standard", "deep", ("setCustomAreaMode", {"sweepMode": 1})),
        (
            "wash_temperature",
            "standard",
            "deep",
            ("setWashInfo", {"mode": 2, "interval": 15}),
        ),
        (
            "mop_wash_frequency",
            "min_15",
            "per_room",
            ("setWashInfo", {"wiseMode": 1, "interval": 15}),
        ),
        (
            "mop_wash_frequency",
            "min_15",
            "min_25",
            ("setWashInfo", {"wiseMode": 0, "interval": 25}),
        ),
        (
            "dust_collection_power",
            "standard",
            "silent",
            ("setAutoEmpty", {"enable": 1, "frequency": "auto", "intensity": 0}),
        ),
        ("video_quality", "hd", "sd", ("setVideoStats", {"definition": 1})),
        (
            "video_light",
            "auto",
            "off",
            ("setFillLight", {"level": 1, "workMode": 0, "videoMode": 0}),
        ),
        (
            "video_light",
            "auto",
            "on",
            ("setFillLight", {"level": 1, "workMode": 0, "videoMode": 1}),
        ),
        ("video_reminder", "both", "voice", ("setVideoRemind", {"state": 1})),
        (
            "drying_duration",
            "hours_3",
            "hours_4",
            ("setDryingDuration", {"duration": 240}),
        ),
        (
            "mop_extension",
            "standard",
            "off",
            ("setMopExpandState", {"enable": 0, "level": 1}),
        ),
        (
            "mop_extension",
            "standard",
            "extreme",
            ("setMopExpandState", {"enable": 1, "level": 0}),
        ),
        (
            "obstacle_sensitivity",
            "standard",
            "high",
            ("setTrueDetect", {"enable": 1, "level": 0}),
        ),
    ],
)
async def test_selects(
    hass: HomeAssistant,
    robot: FakeRobot,
    key: str,
    current: str,
    option: str,
    sent: tuple,
) -> None:
    """The settings are read and changed."""
    assert value(hass, "select", key) == current
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": entity(hass, "select", key), "option": option},
        blocking=True,
    )
    assert sent in robot.sent
    assert value(hass, "select", key) == option


@pytest.mark.usefixtures("mqtt")
async def test_select_keeps_fresh_values(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A value changed without a message is not restored."""
    robot.settings["TrueDetect"]["enable"] = 0
    await hass.services.async_call(
        "select",
        "select_option",
        {
            "entity_id": entity(hass, "select", "obstacle_sensitivity"),
            "option": "high",
        },
        blocking=True,
    )
    assert ("setTrueDetect", {"enable": 0, "level": 0}) in robot.sent


@pytest.mark.usefixtures("mqtt")
async def test_rejected_setting(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A refused setting keeps its value."""
    robot.rejected["setCustomAreaMode"] = (20012, "no")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": entity(hass, "select", "cleaning_speed"), "option": "deep"},
            blocking=True,
        )
    assert value(hass, "select", "cleaning_speed") == "standard"


@pytest.mark.usefixtures("mqtt")
async def test_do_not_disturb(hass: HomeAssistant, robot: FakeRobot) -> None:
    """The period has a switch and two times."""
    assert value(hass, "switch", "do_not_disturb") == "off"
    assert value(hass, "time", "do_not_disturb_start") == "22:00:00"
    await hass.services.async_call(
        "time",
        "set_value",
        {"entity_id": entity(hass, "time", "do_not_disturb_end"), "time": "07:30:00"},
        blocking=True,
    )
    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": entity(hass, "switch", "do_not_disturb")},
        blocking=True,
    )
    assert robot.settings["Block"] == {"enable": 1, "start": "22:0", "end": "7:30"}
    assert value(hass, "switch", "do_not_disturb") == "on"
    assert value(hass, "time", "do_not_disturb_end") == "07:30:00"


async def switch(hass: HomeAssistant, key: str, service: str = "turn_on") -> None:
    """Switch something."""
    await hass.services.async_call(
        "switch", service, {"entity_id": entity(hass, "switch", key)}, blocking=True
    )


@pytest.mark.parametrize(
    ("key", "name"),
    [
        ("clean_along_floor", "floorDirectionClean"),
        ("extreme_passage", "extremePassage"),
        ("carpet_cleaning_first", "carpetCleaningFirst"),
        ("carpet_cleaning_fine", "carpetCleaningFine"),
    ],
)
async def test_switch_state(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, key: str, name: str
) -> None:
    """Every name has a switch that reads, sets and follows the robot."""
    before = robot.settings["SwitchState"][name]
    assert value(hass, "switch", key) == ("on" if before else "off")
    await switch(hass, key, "turn_off" if before else "turn_on")
    assert ("setSwitchState", {name: 1 - before}) in robot.sent
    assert value(hass, "switch", key) == ("off" if before else "on")
    robot.push(mqtt, "onSwitchState", {name: before})
    await hass.async_block_till_done()
    assert value(hass, "switch", key) == ("on" if before else "off")


@pytest.mark.usefixtures("mqtt")
async def test_switch_the_robot_lacks(hass: HomeAssistant) -> None:
    """A name the robot does not answer gets no entity."""
    assert not er.async_get(hass).async_get_entity_id(
        "switch", "ecovacs", "robot-id_carpet_recognition_sensitivity"
    )


async def test_partial_push_before_the_answer(hass: HomeAssistant) -> None:
    """A push without the field neither ends the probing nor drops the entity."""
    extras = DeviceExtras(hass, MagicMock())
    add = MagicMock()
    extras.async_when_supported(WASH_INFO, add, "dryMop")
    extras._handle_message("onWashInfo", {"body": {"data": {"mode": 2}}})
    add.assert_not_called()
    assert "getWashInfo" in extras.diagnostics()["no_answer"]
    for _ in range(2):
        extras._handle_message("onWashInfo", {"body": {"data": {"dryMop": 0}}})
    add.assert_called_once()


@pytest.mark.usefixtures("mqtt")
@pytest.mark.parametrize(
    ("key", "setting", "changed", "sent"),
    [
        (
            "night_vision_light",
            "FillLight",
            {"level": 2, "videoMode": 0},
            ("setFillLight", {"level": 2, "videoMode": 0, "workMode": 1}),
        ),
        (
            "run_without_water",
            "WashInfo",
            {"interval": 25},
            ("setWashInfo", {"interval": 25, "dryMop": 1}),
        ),
        (
            "energy_saving_charging",
            "ChargeTime",
            {"end": "7:0"},
            ("setChargeTime", {"enable": 1, "start": "22:0", "end": "7:0"}),
        ),
    ],
)
async def test_switch_keeps_fresh_values(
    hass: HomeAssistant,
    robot: FakeRobot,
    key: str,
    setting: str,
    changed: dict,
    sent: tuple,
) -> None:
    """The other values are read again before they are sent back."""
    assert value(hass, "switch", key) == "off"
    robot.settings[setting] |= changed
    await switch(hass, key)
    assert sent in robot.sent
    assert value(hass, "switch", key) == "on"


async def test_cleaning_solution_switch(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """The dosing of the cleaning solution is set and follows the robot."""
    await switch(hass, "cleaning_solution_dosing")
    assert ("setCfState", {"enable": 1}) in robot.sent
    assert value(hass, "switch", "cleaning_solution_dosing") == "on"
    robot.push(mqtt, "onCfState", {"enable": 0})
    await hass.async_block_till_done()
    assert value(hass, "switch", "cleaning_solution_dosing") == "off"


@pytest.mark.usefixtures("mqtt")
async def test_refused_switch(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A refusal reaches the user and the switch stays."""
    robot.rejected["setSwitchState"] = (20012, "no")
    with pytest.raises(HomeAssistantError):
        await switch(hass, "carpet_cleaning_first")
    assert value(hass, "switch", "carpet_cleaning_first") == "off"


@pytest.mark.usefixtures("mqtt")
async def test_energy_saving_times(hass: HomeAssistant, robot: FakeRobot) -> None:
    """The charging period has two times, written like do not disturb."""
    assert value(hass, "time", "energy_saving_charging_start") == "22:00:00"
    await hass.services.async_call(
        "time",
        "set_value",
        {
            "entity_id": entity(hass, "time", "energy_saving_charging_end"),
            "time": "07:00:00",
        },
        blocking=True,
    )
    assert robot.settings["ChargeTime"] == {"enable": 0, "start": "22:0", "end": "7:0"}


async def test_auto_empty_stays_official(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """The entities of deebot-client read auto empty with its new field."""
    assert value(hass, "select", "auto_empty") == "auto"
    assert value(hass, "switch", "auto_empty") == "on"
    data = {"enable": 0, "frequency": "smart", "intensity": 0}
    robot.push(mqtt, "onAutoEmpty", data)
    await hass.async_block_till_done()
    assert value(hass, "select", "auto_empty") == "smart"
    assert value(hass, "switch", "auto_empty") == "off"
    assert value(hass, "select", "dust_collection_power") == "silent"


@pytest.mark.usefixtures("mqtt")
@pytest.mark.parametrize(("key", "kind"), [("wash_mop", 4), ("dry_mop", 2)])
async def test_stop_station(
    hass: HomeAssistant, robot: FakeRobot, key: str, kind: int
) -> None:
    """Washing and drying can be stopped."""
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": entity(hass, "button", f"station_stop_{key}")},
        blocking=True,
    )
    assert robot.sent[-1] == ("stationAction", {"act": 4, "type": kind})


async def test_job_sensors(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """The progress and the rooms of a job follow the robot."""
    assert value(hass, "sensor", "clean_progress") == "21"
    assert value(hass, "sensor", "rooms_left") == "0"
    assert value(hass, "sensor", "station_firmware") == "0.6.0"

    robot.push(mqtt, "onWorkProgressReport", {"clean": 40, "dry": 0, "wash": 7})
    rooms = [(5, 3), (5, 2), (6, 1), (6, 1), (7, 3)]
    robot.push(
        mqtt,
        "onCleanDataUpdate_V3",
        {
            "content": [
                *({"id": room, "status": status, "type": 1} for room, status in rooms),
                {"id": 9, "status": 1, "type": 3},
                "junk",
            ]
        },
    )
    await hass.async_block_till_done()
    assert value(hass, "sensor", "clean_progress") == "40"
    assert value(hass, "sensor", "wash_progress") == "7"
    assert value(hass, "sensor", "rooms_left") == "2"


def job(cid: int, *rooms: tuple[int, int, int]) -> dict:
    """Return the data of a job from rooms, modes and statuses."""
    return {
        "cid": cid,
        "content": [
            {"id": room, "status": status, "type": 1, "cleanSet": {"mode": mode}}
            for room, mode, status in rooms
        ],
    }


async def test_rooms_unfinished(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, entry: ConfigEntry
) -> None:
    """Rooms a job did not finish are kept until a later job does them."""

    def unfinished() -> tuple[str, list[int], list[int]]:
        state = hass.states.get(entity(hass, "sensor", "rooms_unfinished"))
        return state.state, state.attributes["vacuum"], state.attributes["mop"]

    async def report(data: dict) -> None:
        await push(hass, mqtt, robot, "onCleanDataUpdate_V3", data)

    assert unfinished() == ("0", [], [])
    await report(job(1, (5, 1, 3), (6, 1, 3), (5, 2, 3), (6, 2, 2)))
    # Only once the job ended
    assert unfinished() == ("0", [], [])
    await report(job(1))
    assert unfinished() == ("1", [], [6])

    # A job that replaces another one ends it, mode 0 vacuums and mops
    await report(job(2, (7, 0, 1), (5, 1, 2)))
    await report(job(3, (6, 2, 3), (7, 1, 3)))
    assert unfinished() == ("3", [5, 7], [6, 7])
    await report(job(3))
    assert unfinished() == ("2", [5], [7])

    await hass.config_entries.async_reload(entry.entry_id)
    for _ in range(5):
        await hass.async_block_till_done()
    assert unfinished() == ("2", [5], [7])


async def test_rooms_unfinished_today(
    hass: HomeAssistant,
    mqtt: AsyncMock,
    robot: FakeRobot,
    entry: ConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only the jobs of today count, and each one cut short is told apart."""

    def unfinished() -> tuple[str, list[int], str | None]:
        state = hass.states.get(entity(hass, "sensor", "rooms_unfinished"))
        return (
            state.state,
            state.attributes["mop"],
            state.attributes["last_interrupted"],
        )

    async def report(data: dict) -> None:
        await push(hass, mqtt, robot, "onCleanDataUpdate_V3", data)

    async def cut_short(cid: int, room: int) -> str:
        await report(job(cid, (room, 2, 2)))
        await report(job(cid))
        return dt_util.now().isoformat()

    async def reload() -> None:
        await hass.config_entries.async_reload(entry.entry_id)
        for _ in range(5):
            await hass.async_block_till_done()

    def move_to(time: datetime) -> None:
        monkeypatch.setattr(dt_util, "now", lambda time_zone=None: time)

    new_day = MagicMock()
    monkeypatch.setattr(sensor, "async_track_time_change", new_day)
    day = dt_util.start_of_local_day() + timedelta(days=1)
    move_to(day + timedelta(hours=9))
    first = await cut_short(1, 5)
    assert unfinished() == ("1", [5], first)

    # The same room again changes only the time
    move_to(day + timedelta(hours=15))
    second = await cut_short(2, 5)
    assert second != first
    assert unfinished() == ("1", [5], second)
    await reload()
    assert unfinished() == ("1", [5], second)

    # A new day forgets it, but not a job that runs over midnight
    await report(job(3, (6, 2, 2)))
    midnight = day + timedelta(days=1)
    move_to(midnight)
    assert new_day.call_args.kwargs == {"hour": 0, "minute": 0, "second": 0}
    new_day.call_args.args[1](midnight)
    assert unfinished() == ("0", [], None)
    await report(job(3))
    assert unfinished()[:2] == ("1", [6])

    # Nor is it restored on a later day
    move_to(midnight + timedelta(days=1, hours=9))
    await reload()
    assert unfinished() == ("0", [], None)

    # Doing the room leaves nothing
    await cut_short(4, 7)
    await report(job(5, (7, 2, 3)))
    await report(job(5))
    assert unfinished() == ("0", [], None)


async def test_messages_and_station_error(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """Changes made in the app and station errors arrive on their own."""
    robot.push(mqtt, "onWashInfo", {"mode": 2})
    robot.push(mqtt, "onSomethingNew", {"x": 1})
    assert value(hass, "sensor", "station_error") == "0"
    robot.push(
        mqtt,
        "onStationState",
        {"content": {"error": [314, 318], "type": 0}, "state": 0},
    )
    await hass.async_block_till_done()
    assert value(hass, "select", "wash_temperature") == "deep"
    state = hass.states.get(entity(hass, "sensor", "station_error"))
    assert state.state == "318"
    assert state.attributes["description"] == "Serbatoio acqua sporca pieno"


@pytest.fixture
def no_block(robot: FakeRobot) -> None:
    """Return a robot without do not disturb."""
    del robot.settings["Block"]


@pytest.mark.usefixtures("no_block", "mqtt")
async def test_unsupported_setting(hass: HomeAssistant) -> None:
    """What the robot does not know gets no entity."""
    assert value(hass, "select", "cleaning_speed") == "standard"
    assert not er.async_get(hass).async_get_entity_id(
        "switch", "ecovacs", "robot-id_do_not_disturb"
    )


@pytest.mark.usefixtures("mqtt")
async def test_no_live_view_without_pin(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """Without a PIN there is nothing of the live view."""
    assert entry.runtime_data.live_view is None
    assert not hass.states.async_all("camera")


async def _set_pin(hass: HomeAssistant, entry: ConfigEntry) -> None:
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["step_id"] == "init"
    await hass.config_entries.options.async_configure(
        flow["flow_id"], {"live_view_pin": "0000"}
    )
    await hass.async_block_till_done()


@pytest.mark.usefixtures("mqtt")
async def test_live_view_libraries_missing(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """The robot works without the libraries of the live view."""
    with patch(
        "custom_components.ecovacs.controller.async_process_requirements",
        side_effect=RequirementsNotFound("ecovacs", ["websockets"]),
    ):
        await _set_pin(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.live_view is None
    assert value(hass, "select", "cleaning_speed") == "standard"


def test_media_summary() -> None:
    """Only kind, direction and a port of 0 leave the SDP."""
    sdp = "\r\n".join(
        [
            "v=0",
            "o=private 1 1 IN IP4 192.0.2.1",
            "a=recvonly",
            "m=audio 9 UDP/TLS/RTP/SAVPF 111",
            "a=ice-pwd:private",
            "a=sendrecv",
            "m=video 0 UDP/TLS/RTP/SAVPF 96",
            "m=private 9/2 x",
            "a=inactive",
        ]
    )
    assert _media_summary(sdp) == (
        "audio sendrecv, video recvonly port 0, other inactive"
    )
    assert _media_summary("junk\nm=") == "other sendrecv"


OFFER = "v=0\r\no=browser-offer\r\n"
CANDIDATE = "candidate:1 1 udp 1 192.0.2.1 5000 typ host"


class FakeSignalling:
    """Stands in for the websocket of Kinesis."""

    def __init__(self) -> None:
        """Open it."""
        self.sent: list[tuple[str, dict]] = []
        self.incoming: asyncio.Queue = asyncio.Queue()
        self.closed = False

    async def send(self, raw: str) -> None:
        """Remember what was sent."""
        message = json.loads(raw)
        payload = json.loads(base64.b64decode(message["messagePayload"]))
        self.sent.append((message["action"], payload))

    def receive(self, kind: str, payload: object = None) -> None:
        """Let the robot say something. Without a kind it hangs up."""
        message = {"messageType": kind}
        if payload is not None:
            encoded = base64.b64encode(json.dumps(payload).encode()).decode()
            message["messagePayload"] = encoded
        self.incoming.put_nowait(json.dumps(message) if kind else None)

    def __aiter__(self) -> FakeSignalling:
        """Iterate the messages."""
        return self

    async def __anext__(self) -> str:
        """Return the next message."""
        if (raw := await self.incoming.get()) is None:
            raise StopAsyncIteration
        return raw

    async def close(self) -> None:
        """Close it."""
        self.closed = True


@pytest.fixture
async def audio(
    hass: HomeAssistant, entry: ConfigEntry, mqtt: AsyncMock
) -> AsyncGenerator[SimpleNamespace]:
    """Set up the camera and replace everything on the network."""
    with patch("custom_components.ecovacs.controller.async_process_requirements"):
        await _set_pin(hass, entry)
    runtime = entry.runtime_data.live_view
    cameras = hass.data["entity_components"]["camera"]
    fake = SimpleNamespace(
        runtime=runtime,
        camera=cameras.get_entity(entity(hass, "camera", "live_view")),
        sockets=[],
        messages=[],
    )

    async def connect(*_: object, **__: object) -> FakeSignalling:
        fake.sockets.append(FakeSignalling())
        return fake.sockets[-1]

    base = "custom_components.ecovacs.live_view"
    with (
        patch.object(runtime, "_async_complete_records"),
        patch.object(live_view, "KEEP_ALIVE_SECONDS", 0.01),
        patch.object(
            live_view,
            "async_start_watch",
            return_value=SimpleNamespace(client_id="viewer"),
        ) as start_watch,
        patch(f"{base}_webrtc._CALL_DELAYS", (0.01, 0.01)),
        patch.object(live_view, "async_send_app_ping") as ping,
        patch.object(live_view, "_describe_channel", return_value="arn"),
        patch.object(live_view, "_endpoints", return_value=("wss://x", "https://x")),
        patch.object(live_view, "_signed_wss", return_value="wss://signed"),
        patch(f"{base}_webrtc.websockets.connect", side_effect=connect) as connected,
    ):
        fake.start_watch, fake.ping, fake.connect = start_watch, ping, connected
        yield fake


@pytest.mark.parametrize(
    ("direction", "refused", "tries"),
    [("sendrecv", False, 1), ("sendrecv", True, 2), ("recvonly", False, 0)],
)
async def test_voice_call(
    audio: SimpleNamespace, robot: FakeRobot, direction: str, refused: bool, tries: int
) -> None:
    """The microphone starts the voice call of the app, it ends with the video."""
    if refused:
        robot.rejected["setAudioCallState"] = (1, "busy")
    await audio.camera.async_handle_async_webrtc_offer(
        f"m=audio 9 X 111\r\na={direction}\r\nm=video 9 X 96\r\na=recvonly\r\n",
        "one",
        audio.messages.append,
    )
    await asyncio.sleep(0.05)
    audio.sockets[0].receive("SDP_ANSWER", {"sdp": "robot-answer"})
    await asyncio.sleep(0.1)
    start = ("setAudioCallState", {"state": 1, "clientId": "viewer"})
    assert [command for command in robot.sent if command[0] == start[0]] == [
        start
    ] * tries

    robot.sent.clear()
    audio.camera.close_webrtc_session("one")
    await asyncio.sleep(0.05)
    ended = ("setAudioCallState", {"state": 0}) in robot.sent
    assert ended is (tries == 1)
    assert alone()


async def offer(audio: SimpleNamespace, session_id: str = "one") -> None:
    """Open the video in a browser."""
    await audio.camera.async_handle_async_webrtc_offer(
        OFFER, session_id, audio.messages.append
    )
    await asyncio.sleep(0.02)


def alone() -> bool:
    """Return if no task of the sessions or their pings is left."""
    return not any(
        task.get_coro().__qualname__.startswith("LiveViewWebRTCSession.")
        for task in asyncio.all_tasks()
    )


async def test_webrtc(
    hass: HomeAssistant, audio: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    """The browser and the robot get each other's messages."""
    caplog.set_level(logging.DEBUG)
    gate = asyncio.Event()

    async def start_watch(*_: object, **__: object) -> SimpleNamespace:
        await gate.wait()
        return SimpleNamespace(client_id="viewer")

    audio.start_watch.side_effect = start_watch
    await offer(audio)
    await audio.camera.async_on_webrtc_candidate(
        "one", RTCIceCandidateInit(CANDIDATE, sdp_mid="0")
    )
    await audio.camera.async_on_webrtc_candidate("one", RTCIceCandidateInit(""))
    await audio.camera.async_on_webrtc_candidate("old", RTCIceCandidateInit(CANDIDATE))
    gate.set()
    await asyncio.sleep(0.02)
    socket = audio.sockets[0]
    assert audio.connect.call_args.kwargs["ssl"].verify_mode is ssl.CERT_REQUIRED
    assert socket.sent == [
        ("SDP_OFFER", {"type": "offer", "sdp": OFFER}),
        (
            "ICE_CANDIDATE",
            {"candidate": CANDIDATE, "sdpMid": "0", "sdpMLineIndex": 0},
        ),
    ]
    assert value(hass, "camera", "live_view") == "idle"

    for junk in ("", "no json", "[]", '{"messageType":"SDP_ANSWER"}'):
        socket.incoming.put_nowait(junk)
    socket.receive("SDP_ANSWER", {"type": "answer"})
    socket.receive("ICE_CANDIDATE", {"sdpMid": "0"})
    # Held back: a browser refuses it before the answer
    socket.receive("ICE_CANDIDATE", {"candidate": CANDIDATE, "sdpMid": "0"})
    socket.receive("SDP_ANSWER", {"type": "answer", "sdp": "robot-answer"})
    socket.receive("SDP_ANSWER", {"type": "answer", "sdp": "again"})
    socket.receive("ICE_CANDIDATE", {"candidate": CANDIDATE, "sdpMid": "1"})
    await asyncio.sleep(0.02)
    assert [message.as_dict() for message in audio.messages] == [
        {"type": "answer", "answer": "robot-answer"},
        {"type": "candidate", "candidate": {"candidate": CANDIDATE, "sdpMid": "0"}},
        {"type": "candidate", "candidate": {"candidate": CANDIDATE, "sdpMid": "1"}},
    ]
    assert value(hass, "camera", "live_view") == "streaming"

    # The media goes on without the signalling
    socket.receive("")
    await asyncio.sleep(0.05)
    assert socket.closed is False
    assert audio.runtime.diagnostics()[0]["webrtc_open"]
    assert len(audio.messages) == 3

    audio.camera.close_webrtc_session("one")
    audio.camera.close_webrtc_session("one")
    await asyncio.sleep(0.02)
    assert socket.closed
    pings = audio.ping.call_count
    assert pings > 2
    await asyncio.sleep(0.05)
    assert audio.ping.call_count == pings
    assert alone()
    assert value(hass, "camera", "live_view") == "idle"
    for private in ("0000", "browser-offer", "robot-answer", CANDIDATE, "wss://"):
        assert private not in caplog.text


@pytest.mark.parametrize("end", ["timeout", "GO_AWAY", "", "error"])
async def test_webrtc_failure(
    audio: SimpleNamespace, end: str, caplog: pytest.LogCaptureFixture
) -> None:
    """A session that gets no answer says so and leaves nothing."""
    if end == "error":
        audio.start_watch.side_effect = RuntimeError("secret")
    timeout = 0.05 if end == "timeout" else 5
    with patch("custom_components.ecovacs.live_view_webrtc.ANSWER_TIMEOUT", timeout):
        await offer(audio)
        if end in ("GO_AWAY", ""):
            audio.sockets[0].receive(end)
        await asyncio.sleep(0.1)
    assert [message.code for message in audio.messages] == ["webrtc_offer_failed"]
    assert all(socket.closed for socket in audio.sockets)
    assert alone()
    assert not audio.runtime.diagnostics()[0]["webrtc_open"]
    assert "secret" not in caplog.text
    assert audio.runtime.diagnostics()[0]["last_error"]


async def test_webrtc_closed_while_starting(audio: SimpleNamespace) -> None:
    """Closing before the robot answered leaves nothing running."""

    async def never(*_: object, **__: object) -> None:
        await asyncio.Event().wait()

    audio.start_watch.side_effect = never
    await offer(audio)
    audio.camera.close_webrtc_session("one")
    await asyncio.sleep(0.02)
    assert alone()
    assert not audio.sockets
    assert not audio.messages
    audio.ping.assert_not_called()


async def test_second_browser(audio: SimpleNamespace) -> None:
    """A new browser replaces the one before."""
    await offer(audio)
    await offer(audio, "two")
    first, second = audio.sockets
    assert first.closed
    assert not second.closed
    # The unsubscribe of the replaced browser
    audio.camera.close_webrtc_session("one")
    assert audio.runtime.diagnostics()[0]["webrtc_open"]
    audio.camera.close_webrtc_session("two")
    await asyncio.sleep(0.02)
    assert second.closed
    assert alone()


async def test_app_microphone(audio: SimpleNamespace) -> None:
    """The second session of the apps without HTTPS does not end the video."""
    await offer(audio)
    await audio.camera.async_handle_async_webrtc_offer(
        "m=audio 9 X 111\r\na=sendonly\r\n", "mic", audio.messages.append
    )
    await asyncio.sleep(0.02)
    assert [message.code for message in audio.messages] == ["webrtc_offer_failed"]
    assert len(audio.sockets) == 1
    assert not audio.sockets[0].closed
    # The app stops what it could not start
    audio.camera.close_webrtc_session("mic")
    assert audio.runtime.diagnostics()[0]["webrtc_open"]


@pytest.mark.parametrize("how", ["shutdown", "removal"])
async def test_webrtc_shutdown(
    hass: HomeAssistant, audio: SimpleNamespace, how: str
) -> None:
    """Unloading or removing the entity closes the session."""
    await offer(audio)
    if how == "shutdown":
        await audio.runtime.async_shutdown()
    else:
        await audio.camera.async_remove()
    assert audio.sockets[0].closed
    assert alone()


@pytest.mark.usefixtures("mqtt")
async def test_live_view_camera(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The camera keeps the entity of the old one, what is gone is removed."""
    registry = er.async_get(hass)
    old = {
        (platform, unique_id): registry.async_get_or_create(
            platform,
            "ecovacs",
            unique_id,
            config_entry=entry,
            suggested_object_id=f"my_{unique_id}",
        ).entity_id
        for platform, unique_id in (
            ("camera", "robot-id_live_view"),
            ("camera", "robot-id_live_view_audio"),
            ("switch", "robot-id_live_view"),
        )
    }
    with patch("custom_components.ecovacs.controller.async_process_requirements"):
        await _set_pin(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    camera_id = old["camera", "robot-id_live_view"]
    assert entity(hass, "camera", "live_view") == camera_id
    assert not registry.async_get(camera_id).disabled_by
    assert value(hass, "camera", "live_view") == "idle"
    assert not registry.async_get(old["camera", "robot-id_live_view_audio"])
    assert not registry.async_get(old["switch", "robot-id_live_view"])

    camera = hass.data["entity_components"]["camera"].get_entity(camera_id)
    assert camera.camera_capabilities.frontend_stream_types == {StreamType.WEB_RTC}
    runtime = entry.runtime_data.live_view
    with patch.object(runtime, "async_open_webrtc") as opened:
        assert (await camera.async_camera_image()).startswith(b"\xff\xd8")
    opened.assert_not_called()

    dump = json.dumps(
        await async_get_config_entry_diagnostics(hass, entry), default=str
    )
    assert "0000" not in dump
    assert "not-a-password" not in dump
    assert "station-serial" not in dump


AUTO = ("clean_V2", {"act": "start", "content": {"type": "auto"}})
RESUME = ("clean_V2", {"act": "resume", "content": {}})


def work_state(
    state: str = "cleaning",
    kind: str | None = "freeClean",
    paused: int = 0,
    station: str = "idle",
) -> dict:
    """Return the data of an onWorkState message."""
    robot_state = {"state": state, "trigger": "app"}
    if kind:
        robot_state["cleanState"] = {"cid": "122", "type": kind}
    return {
        "paused": paused,
        "robotState": robot_state,
        "stationState": {"state": station, "trigger": "app"},
    }


async def vacuum(hass: HomeAssistant, service: str, **data: object) -> None:
    """Call a service of the vacuum."""
    await hass.services.async_call(
        "vacuum",
        service,
        {"entity_id": entity(hass, "vacuum", "vacuum"), **data},
        blocking=True,
    )


async def push(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, name: str, data: object
) -> None:
    """Send a message of the robot and wait for it."""
    robot.push(mqtt, name, data)
    for _ in range(5):
        await hass.async_block_till_done()


async def clean_room(hass: HomeAssistant) -> None:
    """Clean a room."""
    await vacuum(hass, "send_command", command="spot_area", params={"rooms": [5]})


async def assert_start_refused(hass: HomeAssistant, robot: FakeRobot) -> None:
    """Start sends nothing and says why."""
    sent = len(robot.sent)
    with pytest.raises(ServiceValidationError) as error:
        await vacuum(hass, "start")
    assert error.value.translation_key == "room_cleaning_running"
    assert len(robot.sent) == sent


@pytest.mark.parametrize("station", [None, "washing", "idle"])
async def test_start_during_rooms(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, station: str | None
) -> None:
    """Start does not replace a room cleaning with one of the whole home."""
    await clean_room(hass)
    if station:
        data = work_state(station=station)
        await push(hass, mqtt, robot, "onWorkState", data)
    await assert_start_refused(hass, robot)


@pytest.mark.parametrize(
    ("paused", "state"),
    [(0, "returning"), (1, "paused")],
)
async def test_return_to_wash_the_mop(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, paused: int, state: str
) -> None:
    """The robot returns while it goes to its station to wash the mop."""
    for data, expected in (
        (work_state(kind="auto"), "cleaning"),
        (work_state(kind="auto", paused=paused, station="goWashing"), state),
        (work_state(kind="auto", station="washing"), "docked"),
        (work_state(kind="auto"), "cleaning"),
    ):
        await push(hass, mqtt, robot, "onWorkState", data)
        assert value(hass, "vacuum", "vacuum") == expected


@pytest.fixture
def running(robot: FakeRobot, request: pytest.FixtureRequest) -> None:
    """Let a job run before Home Assistant starts."""
    charging, robot.settings["WorkState"] = request.param
    robot.settings["ChargeState"] = {"isCharging": charging}


@pytest.mark.parametrize(
    ("running", "state"),
    [
        ((0, work_state()), "cleaning"),
        ((1, work_state(station="washing")), "docked"),
    ],
    indirect=["running"],
)
@pytest.mark.usefixtures("running", "mqtt")
async def test_restart_during_rooms(
    hass: HomeAssistant, robot: FakeRobot, state: str
) -> None:
    """The room cleaning is also known after a restart of Home Assistant."""
    assert value(hass, "vacuum", "vacuum") == state
    await assert_start_refused(hass, robot)


@pytest.mark.parametrize(
    ("running", "state", "command"),
    [
        ((0, work_state(paused=1)), "paused", RESUME),
        ((0, work_state("idle", None)), "idle", AUTO),
        ((1, work_state("idle", None)), "docked", AUTO),
        ((1, work_state("idle", None, station="drying")), "docked", AUTO),
    ],
    indirect=["running"],
)
@pytest.mark.usefixtures("running", "mqtt")
async def test_start_after_restart(
    hass: HomeAssistant, robot: FakeRobot, state: str, command: tuple
) -> None:
    """Start resumes a paused room cleaning and else cleans the whole home."""
    assert value(hass, "vacuum", "vacuum") == state
    await vacuum(hass, "start")
    assert robot.sent[-1] == command


async def test_start_during_rooms_from_the_app(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """Malformed messages change nothing."""
    await push(hass, mqtt, robot, "onWorkState", work_state())
    for data in (None, [], {}, {"robotState": "cleaning"}):
        await push(hass, mqtt, robot, "onWorkState", data)
    await assert_start_refused(hass, robot)


@pytest.mark.parametrize("docked", [False, True])
async def test_resume_rooms(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, docked: bool
) -> None:
    """A paused room cleaning is resumed, also after another state."""
    await clean_room(hass)
    await push(hass, mqtt, robot, "onWorkState", work_state(paused=1))
    if docked:
        await push(hass, mqtt, robot, "onChargeState", {"isCharging": 1})
        assert value(hass, "vacuum", "vacuum") == "docked"
    await vacuum(hass, "start")
    assert robot.sent[-1] == RESUME


@pytest.mark.parametrize(
    "end",
    [
        work_state("idle", None),
        work_state(kind="auto"),
        "stop",
        "return_to_base",
        "offline",
    ],
)
async def test_start_after_rooms(
    hass: HomeAssistant,
    entry: ConfigEntry,
    mqtt: AsyncMock,
    robot: FakeRobot,
    end: dict | str,
) -> None:
    """Start cleans the whole home once the room cleaning is over."""
    await clean_room(hass)
    await push(hass, mqtt, robot, "onWorkState", work_state())
    if end == "offline":
        events = entry.runtime_data.devices[0].events
        for available in (False, True):
            events.notify(AvailabilityEvent(available=available))
            await hass.async_block_till_done()
    elif isinstance(end, str):
        await vacuum(hass, end)
    else:
        await push(hass, mqtt, robot, "onWorkState", end)
    await vacuum(hass, "start")
    assert robot.sent[-1] == AUTO


async def test_refused_stop_keeps_rooms(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """A stop the robot refuses ends nothing."""
    await clean_room(hass)
    robot.rejected["clean_V2"] = (20011, "unknown type")
    await vacuum(hass, "stop")
    await assert_start_refused(hass, robot)


async def test_idle_right_after_the_command(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """A late idle message does not allow to replace the new room cleaning."""
    await clean_room(hass)
    await push(hass, mqtt, robot, "onWorkState", work_state("idle", None))
    await assert_start_refused(hass, robot)


async def test_unconfirmed_rooms_expire(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """A robot without onWorkState can be started again."""
    with patch("custom_components.ecovacs.extras._ROOM_JOB_CONFIRM_TIMEOUT", 0):
        await clean_room(hass)
    await vacuum(hass, "start")
    assert robot.sent[-1] == AUTO


@pytest.mark.usefixtures("mqtt")
async def test_clean_area(hass: HomeAssistant, robot: FakeRobot) -> None:
    """Areas of Home Assistant are cleaned as rooms."""
    entity_id = entity(hass, "vacuum", "vacuum")
    component = hass.data["entity_components"]["vacuum"]
    component.get_entity(entity_id)._maps = {
        "100": SimpleNamespace(id="100", using=True, name="map")
    }
    er.async_get(hass).async_update_entity_options(
        entity_id,
        "vacuum",
        {
            "area_mapping": {"kitchen": ["100_5", "100_6"]},
            "last_seen_segments": [],
        },
    )
    await vacuum(hass, "clean_area", cleaning_area_id=["kitchen"])
    assert robot.sent[-1] == (
        "clean_V2",
        {"act": "start", "content": {"type": "freeClean", "value": "1,5;1,6"}},
    )
    await assert_start_refused(hass, robot)


def map_info(*layers: list[str]) -> str:
    """Return map layers compressed the way the robot does it."""
    raw = json.dumps(layers).encode()
    data = lzma.compress(raw, format=lzma.FORMAT_ALONE)
    # The robot leaves out the upper half of the 8 bytes of the size
    size = len(raw).to_bytes(4, "little")
    return base64.b64encode(data[:5] + size + data[13:]).decode()


@pytest.mark.usefixtures("mqtt")
async def test_current_room(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The sensor names the room around the robot."""
    events = entry.runtime_data.devices[0].events

    async def room(event: object) -> str:
        events.notify(event)
        await hass.async_block_till_done()
        return value(hass, "sensor", "current_room")

    def at(x: int, y: int) -> PositionsEvent:
        return PositionsEvent(
            [
                Position(PositionType.DEEBOT, x, y, 0),
                Position(PositionType.CHARGER, 50, 50, 0),
            ]
        )

    # The kitchen is L-shaped around the bathroom
    kitchen = "5;-100,0;200,0;200,100;100,100;100,200;-100,200"
    bathroom = "6;100,100;200,100;200,200;100,200"
    layers = (["1", "0;0,0;9,9,3-1-0"], ["2", kitchen, bathroom, ""])
    names = [Room("Kitchen", 5, ""), Room("Bathroom", 6, "")]

    assert await room(at(50, 50)) == "unknown"
    assert await room(RoomsEvent("100", names)) == "unknown"
    assert await room(MapInfoEvent("100", map_info(*layers))) == "Kitchen"
    assert await room(at(150, 150)) == "Bathroom"
    assert await room(at(-50, 150)) == "Kitchen"
    assert await room(at(500, 500)) == "unknown"
    assert await room(at(150, 150)) == "Bathroom"
    # Neither a message without rooms nor a broken one loses the outlines
    assert await room(MapInfoEvent("100", map_info(layers[0]))) == "Bathroom"
    assert await room(MapInfoEvent("100", "broken")) == "Bathroom"
    # Outlines of another map say nothing about these rooms
    assert await room(MapInfoEvent("200", map_info(*layers))) == "unknown"
    # Older robots send the outline with the room
    old = Room("Office", 1, "100,100;200,100;200,200;100,200")
    assert await room(RoomsEvent("300", [old])) == "Office"


def test_translations() -> None:
    """Italian has no texts English lacks and all texts of the new entities."""
    base = Path(__file__).parents[1] / "custom_components/ecovacs/translations"
    english, italian = (
        json.loads((base / f"{language}.json").read_text()) for language in ("en", "it")
    )
    # A plain string would not be shown as the text of an error
    for texts in (english, italian):
        assert all("message" in text for text in texts["exceptions"].values())

    def keys(value: dict, path: str = "") -> set[str]:
        return {
            key
            for name, item in value.items()
            for key in (
                keys(item, f"{path}.{name}")
                if isinstance(item, dict)
                else {f"{path}.{name}"}
            )
        }

    assert not {k for k in keys(italian) - keys(english) if k.startswith(".options")}
    for platform, key in (
        ("select", "cleaning_speed"),
        ("camera", "live_view"),
        ("time", "do_not_disturb_start"),
        ("sensor", "station_error"),
        ("sensor", "current_room"),
        ("sensor", "station_distance"),
    ):
        assert key in english["entity"][platform]
        assert key in italian["entity"][platform]
    assert EcovacsConfigFlow.async_get_options_flow


MOVES = ("move_forward", "move_backward", "turn_left", "turn_right", "move_stop")


def moves(robot: FakeRobot) -> list[str]:
    """Return the moves the robot received."""
    return [args["act"] for name, args in robot.sent if name == "move"]


async def press(hass: HomeAssistant, key: str) -> None:
    """Press a button."""
    await hass.services.async_call(
        "button", "press", {"entity_id": entity(hass, "button", key)}, blocking=True
    )


@pytest.fixture
async def driving(
    hass: HomeAssistant, mqtt: AsyncMock, entry: ConfigEntry, robot: FakeRobot
) -> AsyncGenerator[Device]:
    """Return the paused robot."""
    device = entry.runtime_data.devices[0]
    device.events.notify(StateEvent(State.PAUSED))
    robot.sent.clear()
    with (
        patch.object(drive, "_MOVE_SECONDS", 0.05),
        patch.object(drive, "_STOP_RETRY_DELAYS", (0, 0, 0)),
        patch.object(drive, "_LEAVE_STOP_SECONDS", 0.05),
    ):
        yield device


@pytest.mark.usefixtures("driving")
@pytest.mark.parametrize(
    ("keys", "sent"),
    [
        (["move_forward"], ["forward", "stop"]),
        (["turn_left", "turn_right"], ["SpinLeft", "SpinRight", "stop"]),
        (["move_backward", "move_stop"], ["backward", "stop"]),
    ],
)
async def test_move(
    hass: HomeAssistant, robot: FakeRobot, keys: list[str], sent: list[str]
) -> None:
    """Every move is followed by one stop."""
    for key in keys:
        await press(hass, key)
    assert moves(robot) == sent[: len(keys)]
    await hass.async_block_till_done()
    assert moves(robot) == sent


@pytest.mark.usefixtures("driving")
async def test_move_without_answer(hass: HomeAssistant, robot: FakeRobot) -> None:
    """The robot may have got a move it did not answer."""
    robot.online = False
    with pytest.raises(HomeAssistantError):
        await press(hass, "move_forward")
    await hass.async_block_till_done()
    assert moves(robot) == ["forward"] + ["stop"] * 4


@pytest.mark.usefixtures("driving")
async def test_refused_move(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A refused move needs no stop."""
    robot.rejected["move"] = (20011, "unknown type")
    with pytest.raises(HomeAssistantError):
        await press(hass, "move_forward")
    await hass.async_block_till_done()
    assert moves(robot) == ["forward"]


@pytest.mark.usefixtures("driving")
async def test_failed_stop_is_retried(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A stop that fails is sent again."""
    answer = robot.answer
    failures = 2

    async def flaky(command: Command, *args: Any) -> dict[str, Any]:
        nonlocal failures
        response = await answer(command, *args)
        if command._args == {"act": "stop"} and failures:
            failures -= 1
            return {"ret": "fail"}
        return response

    robot.answer = flaky
    await press(hass, "move_forward")
    await hass.async_block_till_done()
    assert moves(robot) == ["forward", "stop", "stop", "stop"]


async def test_docked(hass: HomeAssistant, robot: FakeRobot, driving: Device) -> None:
    """In its station the robot can only move forward, if the station is idle."""
    driving.events.notify(StateEvent(State.DOCKED))
    for key in ("move_backward", "turn_left", "turn_right", "move_stop"):
        with pytest.raises(ServiceValidationError) as error:
            await press(hass, key)
        assert error.value.translation_key == "drive_robot_docked"
    driving.events.notify(StationEvent(StationState.WASHING_MOP))
    with pytest.raises(ServiceValidationError) as error:
        await press(hass, "move_forward")
    assert error.value.translation_key == "drive_station_busy"
    assert not moves(robot)

    driving.events.notify(StationEvent(StationState.IDLE))
    await press(hass, "move_forward")
    # Allowed while our move is pending
    await press(hass, "move_stop")
    assert moves(robot) == ["forward", "stop"]


@pytest.mark.parametrize("stop_by_hand", [False, True])
async def test_leave_station(
    hass: HomeAssistant,
    mqtt: AsyncMock,
    robot: FakeRobot,
    driving: Device,
    stop_by_hand: bool,
) -> None:
    """The stop is repeated: one is lost while the robot leaves its station."""
    driving.events.notify(StateEvent(State.DOCKED))
    await hass.async_block_till_done()
    await press(hass, "move_forward")
    robot.push(mqtt, "onWorkState", work_state("moving", None))
    robot.push(mqtt, "onChargeState", {"isCharging": 0, "mode": "slot"})
    if stop_by_hand:
        await press(hass, "move_stop")
    await asyncio.sleep(0.23)
    assert value(hass, "vacuum", "vacuum") == "idle"
    count = moves(robot).count("stop")
    assert count >= 3
    robot.push(mqtt, "onWorkState", work_state("idle", None))
    await asyncio.sleep(0.15)
    assert moves(robot).count("stop") <= count + 1
    assert value(hass, "vacuum", "vacuum") == "idle"

    # Outside of the station it turns, with one stop
    robot.sent.clear()
    await press(hass, "turn_left")
    robot.push(mqtt, "onWorkState", work_state("moving", None))
    await asyncio.sleep(0.2)
    assert moves(robot) == ["SpinLeft", "stop"]


@pytest.mark.parametrize(
    ("before", "station", "charging", "after"),
    [
        (State.DOCKED, StationState.WASHING_MOP, 0, "docked"),
        (State.DOCKED, StationState.IDLE, 2, "docked"),
        (State.CLEANING, StationState.IDLE, 0, "cleaning"),
        (State.DOCKED, StationState.IDLE, 0, "idle"),
    ],
)
async def test_off_the_charger(
    hass: HomeAssistant,
    entry: ConfigEntry,
    mqtt: AsyncMock,
    robot: FakeRobot,
    before: State,
    station: StationState,
    charging: int,
    after: str,
) -> None:
    """A robot that left its station without a job is not docked."""
    events = entry.runtime_data.devices[0].events
    events.notify(StationEvent(station))
    events.notify(StateEvent(before))
    await push(hass, mqtt, robot, "onChargeState", {"isCharging": charging})
    assert value(hass, "vacuum", "vacuum") == after


@pytest.mark.parametrize("state", [State.CLEANING, State.RETURNING, None])
async def test_no_driving_while_busy(
    hass: HomeAssistant,
    mqtt: AsyncMock,
    robot: FakeRobot,
    driving: Device,
    state: State | None,
) -> None:
    """A working robot is not driven, also while docked for a room cleaning."""
    if state:
        driving.events.notify(StateEvent(state))
    else:
        driving.events.notify(StateEvent(State.DOCKED))
        await push(hass, mqtt, robot, "onWorkState", work_state())
    for key in ("move_forward", "move_stop"):
        with pytest.raises(ServiceValidationError) as error:
            await press(hass, key)
        assert error.value.translation_key == "drive_robot_busy"
    assert not moves(robot)


@pytest.mark.usefixtures("driving")
async def test_unload_while_moving(
    hass: HomeAssistant, robot: FakeRobot, entry: ConfigEntry
) -> None:
    """A pending stop is sent when the integration is unloaded."""
    with patch.object(drive, "_MOVE_SECONDS", 60):
        await press(hass, "move_forward")
        await hass.config_entries.async_unload(entry.entry_id)
    assert moves(robot) == ["forward", "stop"]


async def test_station_distance(
    hass: HomeAssistant, mqtt: AsyncMock, entry: ConfigEntry
) -> None:
    """The distance is the one to the nearest station, and disabled by default."""
    registry = er.async_get(hass)
    entity_id = entity(hass, "sensor", "station_distance")
    assert registry.async_get(entity_id).disabled
    registry.async_update_entity(entity_id, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    for _ in range(20):
        await hass.async_block_till_done()
    events = entry.runtime_data.devices[0].events

    async def distance(*positions: tuple[PositionType, int, int]) -> str:
        events.notify(PositionsEvent([Position(*p, 0) for p in positions]))
        await hass.async_block_till_done()
        return value(hass, "sensor", "station_distance")

    robot_at = PositionType.DEEBOT
    charger = PositionType.CHARGER
    assert await distance((robot_at, 0, 0)) == "unknown"
    far, near = (charger, 3000, 4000), (charger, 300, 400)
    assert float(await distance((robot_at, 0, 0), far, near)) == 50
    # A message with only the robot
    assert float(await distance((robot_at, 300, 1400))) == 100
    assert float(await distance((robot_at, 300, 400), near)) == 0
    state = hass.states.get(entity_id)
    assert state.attributes["unit_of_measurement"] == "cm"


async def clean_zone(hass: HomeAssistant, zones: list) -> None:
    """Call the zone action."""
    await hass.services.async_call(
        "ecovacs",
        "clean_zone",
        {"entity_id": entity(hass, "vacuum", "vacuum"), "zones": zones},
        blocking=True,
    )


@pytest.mark.usefixtures("mqtt")
async def test_clean_zone(hass: HomeAssistant, robot: FakeRobot) -> None:
    """Rectangles are cleaned with freeClean, and count as a running job."""
    await clean_zone(hass, [[-1500, 200, 500.7, "1800"], [0, 0, 10, 10]])
    assert robot.sent[-1] == (
        "clean_V2",
        {
            "act": "start",
            "content": {
                "type": "freeClean",
                "value": "3,null,-1500,200,500,1800;3,null,0,0,10,10",
            },
        },
    )
    await assert_start_refused(hass, robot)


@pytest.mark.usefixtures("mqtt")
@pytest.mark.parametrize(
    "zones",
    [[], [1, 2, 3, 4], [[1, 2, 3]], [[1, 2, 3, "a"]], [[1, 2, 3, float("nan")]]],
)
async def test_wrong_zones(hass: HomeAssistant, robot: FakeRobot, zones: list) -> None:
    """Nothing is sent for what is no rectangle."""
    sent = len(robot.sent)
    with pytest.raises(vol.Invalid):
        await clean_zone(hass, zones)
    assert len(robot.sent) == sent


@pytest.mark.usefixtures("mqtt")
async def test_refused_zone(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A refusal reaches the user."""
    robot.rejected["clean_V2"] = (20011, "unknown type")
    with pytest.raises(HomeAssistantError):
        await clean_zone(hass, [[0, 0, 10, 10]])


def clean_log(timestamp: int, url: str) -> CleanLogEntry:
    """Return a cleaning of the log."""
    return CleanLogEntry(timestamp, url, "auto", 10, CleanJobStatus.FINISHED, 60)


async def test_last_cleaning_map(
    hass: HomeAssistant, mqtt: AsyncMock, entry: ConfigEntry
) -> None:
    """Only pictures of Ecovacs servers are loaded."""
    events = entry.runtime_data.devices[0].events
    registry = er.async_get(hass)

    def entity_id() -> str | None:
        return registry.async_get_entity_id(
            "image", "ecovacs", "robot-id_last_cleaning_map"
        )

    async def log(*logs: CleanLogEntry) -> None:
        events.notify(CleanLogEvent(list(logs)))
        for _ in range(5):
            await hass.async_block_till_done()

    await log(
        clean_log(1, ""),
        clean_log(2, "http://portal-eu.ecouser.net/a"),
        clean_log(3, "https://ecouser.net.example.com/a"),
        clean_log(4, "https://example.com\\@portal-eu.ecouser.net.example.com/a"),
    )
    assert entity_id() is None

    url = "https://portal-eu.ecouser.net/api/lg/image/1"
    await log(clean_log(20, url), clean_log(10, url + "0"))
    image = hass.data["entity_components"]["image"].get_entity(entity_id())
    assert image.image_url == url
    assert image.image_last_updated.timestamp() == 20

    def answer(content_type: str) -> AsyncMock:
        return AsyncMock(
            return_value=httpx2.Response(
                200,
                headers={"content-type": content_type},
                content=b"picture",
                request=httpx2.Request("GET", url),
            )
        )

    with patch.object(image._client, "get", answer("image/svg+xml")):
        assert await image.async_image() is None
    with patch.object(image._client, "get", answer("image/png")) as get:
        assert await image.async_image() == b"picture"
    assert "headers" not in get.call_args.kwargs

    await log(clean_log(30, url + "2"))
    assert image.image_url == url + "2"
    with patch.object(image._client, "get", answer("text/html")):
        assert await image.async_image() is None


async def test_position(
    hass: HomeAssistant, mqtt: AsyncMock, entry: ConfigEntry
) -> None:
    """The sensors appear with the first position of the robot."""
    registry = er.async_get(hass)

    def entity_id(axis: str) -> str | None:
        return registry.async_get_entity_id(
            "sensor", "ecovacs", f"robot-id_position_{axis}"
        )

    async def at(kind: PositionType, x: int, y: int) -> None:
        events = entry.runtime_data.devices[0].events
        events.notify(PositionsEvent([Position(kind, x, y, 0)]))
        for _ in range(5):
            await hass.async_block_till_done()

    await at(PositionType.CHARGER, 1, 2)
    assert entity_id("x") is None
    await at(PositionType.DEEBOT, 100, -200)
    for axis in ("x", "y"):
        assert registry.async_get(entity_id(axis)).disabled
        registry.async_update_entity(entity_id(axis), disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    for _ in range(20):
        await hass.async_block_till_done()
    await at(PositionType.DEEBOT, 300, -400)
    assert value(hass, "sensor", "position_x") == "300"
    assert value(hass, "sensor", "position_y") == "-400"


async def go_to_point(hass: HomeAssistant, **data: object) -> None:
    """Call the point action."""
    await hass.services.async_call(
        "ecovacs",
        "go_to_point",
        {"entity_id": entity(hass, "vacuum", "vacuum"), **data},
        blocking=True,
    )


@pytest.mark.usefixtures("mqtt")
async def test_go_to_point(hass: HomeAssistant, robot: FakeRobot) -> None:
    """The robot gets the point as the app sends it."""
    await go_to_point(hass, x=-1500, y="200.7")
    assert robot.sent[-1] == (
        "clean_V2",
        {
            "act": "start",
            "content": {"type": "mapPoint", "value": "-1500,200"},
            "router": "plan",
        },
    )


@pytest.mark.usefixtures("mqtt")
@pytest.mark.parametrize(
    "data", [{"x": 1}, {"x": "a", "y": 1}, {"x": 1, "y": float("nan")}]
)
async def test_wrong_point(hass: HomeAssistant, robot: FakeRobot, data: dict) -> None:
    """Nothing is sent for what is no point."""
    sent = len(robot.sent)
    with pytest.raises(vol.Invalid):
        await go_to_point(hass, **data)
    assert len(robot.sent) == sent


@pytest.mark.usefixtures("mqtt")
async def test_patrol(hass: HomeAssistant, robot: FakeRobot) -> None:
    """The button sends the patrol of the app."""
    await press(hass, "patrol")
    assert robot.sent[-1] == video_job("start", "patrol")
    task = robot.sent[-1][1]["bdTaskID"]
    assert task.isdigit()
    assert len(task) == 16


@pytest.mark.usefixtures("mqtt")
async def test_refused_point_and_patrol(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A refusal reaches the user."""
    robot.rejected["clean_V2"] = (20011, "unknown type")
    for call in (go_to_point(hass, x=1, y=2), press(hass, "patrol")):
        with pytest.raises(HomeAssistantError) as error:
            await call
        assert error.value.translation_key == "command_rejected"


def video_state(kind: str = "patrolling", paused: int = 0) -> dict:
    """Return the onWorkState of go to point and patrol."""
    data = work_state("video", None, paused)
    data["robotState"]["videoState"] = {"type": kind}
    return data


def video_job(act: str, kind: str = "") -> tuple:
    """Return the command of the app, with any task ID."""
    return (
        "clean_V2",
        {
            "act": act,
            "content": {
                "type": kind,
                "value": "",
                "count": "",
                "donotClean": "",
                "total": "",
            },
            "router": "plan",
            "mode": "",
            "bdTaskID": ANY,
        },
    )


@pytest.mark.parametrize("kind", ["mappointing", "patrolling"])
async def test_video_states(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, kind: str
) -> None:
    """A robot going to a point or patrolling is not docked."""
    assert value(hass, "vacuum", "vacuum") == "docked"
    for data, state in (
        (video_state(kind), "idle"),
        (video_state(kind, paused=1), "paused"),
        (work_state("idle", None), "idle"),
    ):
        await push(hass, mqtt, robot, "onWorkState", data)
        assert value(hass, "vacuum", "vacuum") == state
    await push(hass, mqtt, robot, "onChargeState", {"isCharging": 1})
    await push(hass, mqtt, robot, "onWorkState", work_state("idle", None))
    assert value(hass, "vacuum", "vacuum") == "docked"


async def test_video_controls(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """Pause, stop and return work, a paused job is not resumed."""
    await push(hass, mqtt, robot, "onWorkState", video_state())
    await vacuum(hass, "pause")
    assert robot.sent[-1] == video_job("pause")
    await push(hass, mqtt, robot, "onWorkState", video_state(paused=1))
    sent = len(robot.sent)
    with pytest.raises(ServiceValidationError) as error:
        await vacuum(hass, "start")
    assert error.value.translation_key == "video_job_paused"
    assert len(robot.sent) == sent
    await vacuum(hass, "stop")
    assert robot.sent[-1] == video_job("stop")
    await vacuum(hass, "return_to_base")
    assert robot.sent[-2:] == [video_job("stop"), ("charge", {"act": "go"})]


async def test_video_job_replaces_rooms(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """Start cleans the whole home during a patrol after a room cleaning."""
    await clean_room(hass)
    await push(hass, mqtt, robot, "onWorkState", video_state())
    await vacuum(hass, "start")
    assert robot.sent[-1] == AUTO


async def test_no_driving_during_patrol(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, driving: Device
) -> None:
    """A patrolling robot is not driven, a paused one is."""
    await push(hass, mqtt, robot, "onWorkState", video_state())
    with pytest.raises(ServiceValidationError) as error:
        await press(hass, "move_forward")
    assert error.value.translation_key == "drive_robot_busy"
    await push(hass, mqtt, robot, "onWorkState", video_state(paused=1))
    await press(hass, "move_forward")
    assert moves(robot) == ["forward"]
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("state", "station", "key"),
    [
        (State.CLEANING, StationState.IDLE, "video_job_robot_busy"),
        (State.RETURNING, StationState.IDLE, "video_job_robot_busy"),
        (State.PAUSED, StationState.IDLE, "video_job_robot_busy"),
        (State.ERROR, StationState.IDLE, "video_job_robot_busy"),
        (State.DOCKED, StationState.WASHING_MOP, "video_job_station_busy"),
        (State.DOCKED, StationState.EMPTYING_DUSTBIN, "video_job_station_busy"),
        (State.IDLE, StationState.DRYING_MOP, "video_job_station_busy"),
    ],
)
async def test_no_video_job_while_busy(
    hass: HomeAssistant,
    robot: FakeRobot,
    entry: ConfigEntry,
    mqtt: AsyncMock,
    state: State,
    station: StationState,
    key: str,
) -> None:
    """A working robot or station is not sent to a point or on patrol."""
    events = entry.runtime_data.devices[0].events
    events.notify(StationEvent(station))
    events.notify(StateEvent(state))
    await hass.async_block_till_done()
    await assert_video_job_refused(hass, robot, key)


@pytest.mark.parametrize("paused", [0, 1])
async def test_no_video_job_during_rooms(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, paused: int
) -> None:
    """A running or paused room cleaning is not replaced, also while docked."""
    await push(hass, mqtt, robot, "onWorkState", work_state(paused=paused))
    await assert_video_job_refused(hass, robot, "video_job_robot_busy")


async def test_no_video_job_with_unknown_state(
    hass: HomeAssistant, robot: FakeRobot, entry: ConfigEntry, mqtt: AsyncMock
) -> None:
    """Nothing moves a robot whose state is not known."""
    events = entry.runtime_data.devices[0].events
    events._event_processing_dict[StateEvent].last_event = None
    await assert_video_job_refused(hass, robot, "drive_state_unknown")


async def assert_video_job_refused(
    hass: HomeAssistant, robot: FakeRobot, key: str
) -> None:
    """Point and patrol send nothing and say why."""
    sent = len(robot.sent)
    for call in (go_to_point(hass, x=1, y=2), press(hass, "patrol")):
        with pytest.raises(ServiceValidationError) as error:
            await call
        assert error.value.translation_key == key
    assert len(robot.sent) == sent


@pytest.mark.parametrize("paused", [0, 1])
async def test_video_job_replaced(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, paused: int
) -> None:
    """A running or paused point or patrol is stopped before the next one."""
    await push(hass, mqtt, robot, "onWorkState", video_state(paused=paused))
    await press(hass, "patrol")
    assert robot.sent[-2:] == [video_job("stop"), video_job("start", "patrol")]
    await go_to_point(hass, x=1, y=2)
    assert robot.sent[-2] == video_job("stop")
    assert robot.sent[-1][1]["content"] == {"type": "mapPoint", "value": "1,2"}


async def set_sequence(hass: HomeAssistant, rooms: object) -> None:
    """Call the sequence action."""
    await hass.services.async_call(
        "ecovacs",
        "set_room_sequence",
        {"entity_id": entity(hass, "vacuum", "vacuum"), "rooms": rooms},
        blocking=True,
    )


@pytest.fixture
async def mapped(
    hass: HomeAssistant, robot: FakeRobot, entry: ConfigEntry, mqtt: AsyncMock
) -> None:
    """Give the robot a map with three rooms."""
    rooms = [Room("Kitchen", 5, ""), Room("Bathroom", 6, ""), Room("Office", 7, "")]
    entry.runtime_data.devices[0].events.notify(RoomsEvent("100", rooms))
    await hass.async_block_till_done()


@pytest.mark.usefixtures("mapped")
@pytest.mark.parametrize(
    ("rooms", "indexes"),
    [([7, 5, "6"], (2, 3, 1)), ([6], (0, 1, 0)), ([], (0, 0, 0))],
)
async def test_room_sequence(
    hass: HomeAssistant, robot: FakeRobot, rooms: list, indexes: tuple
) -> None:
    """Every room of the map is sent with its position, as the app does."""
    await set_sequence(hass, rooms)
    assert robot.sent[-1] == (
        "setMapSet_V2",
        {
            "mid": "100",
            "subsets": [
                {"index": index, "type": "ar", "act": "mod", "mssid": room}
                for room, index in zip(("5", "6", "7"), indexes, strict=True)
            ],
        },
    )


def map_rooms(*positions: int, map_id: str = "100") -> dict:
    """Return the rooms 5, 6 and 7 of a map with their positions."""
    rooms = [
        [str(room), "Name", "0", "", str(position), "0", "0", "1-0-2", " ", "1"]
        for room, position in enumerate(positions, 5)
    ]
    packed = base64.b64encode(zstd.compress(json.dumps(rooms).encode())).decode()
    return {"mid": map_id, "type": "ar", "subsets": packed}


async def test_saved_room_sequence(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot, entry: ConfigEntry
) -> None:
    """The saved order is read once and follows the robot."""

    def sequence() -> list[int] | None:
        state = hass.states.get(entity(hass, "vacuum", "vacuum"))
        return state.attributes.get("room_sequence")

    async def names(*rooms: Room) -> None:
        entry.runtime_data.devices[0].events.notify(RoomsEvent("100", list(rooms)))
        await hass.async_block_till_done()

    assert sequence() is None
    robot.settings["MapSet_V2"] = map_rooms(2, 0, 1)
    await names(Room("Kitchen", 5, ""), Room("Bathroom", 6, ""))
    assert sequence() == [7, 5]
    await names(Room("Kitchen", 5, ""), Room("Bath", 6, ""))
    assert [name for name, _ in robot.sent].count("getMapSet_V2") == 1

    await push(hass, mqtt, robot, "onMapSet_V2", map_rooms(0, 0, 0))
    assert sequence() == []
    await push(hass, mqtt, robot, "onMapSet_V2", map_rooms(3, 2, 1))
    assert sequence() == [7, 6, 5]
    for other in (
        map_rooms(1, 2, 3, map_id="200"),
        map_rooms(1, 2, 3) | {"type": "vw"},
        map_rooms(1, 2, 3) | {"subsets": "junk"},
    ):
        await push(hass, mqtt, robot, "onMapSet_V2", other)
        assert sequence() == [7, 6, 5]


@pytest.mark.usefixtures("mapped")
@pytest.mark.parametrize(
    ("rooms", "error", "key"),
    [
        ([5, 8], ServiceValidationError, "room_unknown"),
        ([5, 5], ServiceValidationError, "room_sequence_duplicate"),
        (None, vol.Invalid, None),
        (["Kitchen"], vol.Invalid, None),
    ],
)
async def test_wrong_room_sequence(
    hass: HomeAssistant,
    robot: FakeRobot,
    rooms: list | None,
    error: type[Exception],
    key: str | None,
) -> None:
    """Nothing is sent for what is no sequence of this map."""
    sent = len(robot.sent)
    with pytest.raises(error) as raised:
        await set_sequence(hass, rooms)
    if key:
        assert raised.value.translation_key == key
    assert len(robot.sent) == sent


@pytest.mark.usefixtures("mqtt")
async def test_room_sequence_without_map(hass: HomeAssistant, robot: FakeRobot) -> None:
    """Without the rooms of the map nothing is sent."""
    sent = len(robot.sent)
    with pytest.raises(ServiceValidationError) as error:
        await set_sequence(hass, [])
    assert error.value.translation_key == "room_map_unknown"
    assert len(robot.sent) == sent


@pytest.mark.usefixtures("mapped")
async def test_refused_room_sequence(hass: HomeAssistant, robot: FakeRobot) -> None:
    """A refusal reaches the user."""
    robot.rejected["setMapSet_V2"] = (20012, "out of range")
    with pytest.raises(HomeAssistantError) as error:
        await set_sequence(hass, [5])
    assert error.value.translation_key == "command_rejected"


async def test_photo_card_is_served(
    hass: HomeAssistant, entry: ConfigEntry, mqtt: AsyncMock
) -> None:
    """The card is added once, also after a reload of the entry."""
    hass.config.components.add("frontend")
    hass.http.async_register_static_paths = AsyncMock()
    with (
        patch("custom_components.ecovacs.controller.async_process_requirements"),
        patch("custom_components.ecovacs.camera.add_extra_js_url") as add_url,
    ):
        await _set_pin(hass, entry)
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    add_url.assert_called_once_with(hass, "/ecovacs_files/photo-card.js")
    hass.http.async_register_static_paths.assert_awaited_once()
    config = hass.http.async_register_static_paths.call_args.args[0][0]
    assert config.path.endswith("photo_card.js")
