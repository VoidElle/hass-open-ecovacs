"""Tests of what this fork changes, with a simulated robot."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiortc import RTCPeerConnection, RTCSessionDescription
from av import VideoFrame
import pytest

from custom_components.ecovacs import live_view
from custom_components.ecovacs.camera import EcovacsLiveCamera
from custom_components.ecovacs.config_flow import EcovacsConfigFlow
from custom_components.ecovacs.diagnostics import async_get_config_entry_diagnostics
from custom_components.ecovacs.live_view import LiveViewManager
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.requirements import RequirementsNotFound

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
            "warm",
            "hot",
            ("setWashInfo", {"mode": 2, "interval": 15}),
        ),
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


async def test_messages_and_station_error(
    hass: HomeAssistant, mqtt: AsyncMock, robot: FakeRobot
) -> None:
    """Changes made in the app and station errors arrive on their own."""
    robot.push(mqtt, "onWashInfo", {"mode": 3})
    robot.push(mqtt, "onSomethingNew", {"x": 1})
    assert value(hass, "sensor", "station_error") == "0"
    robot.push(
        mqtt,
        "onStationState",
        {"content": {"error": [314, 318], "type": 0}, "state": 0},
    )
    await hass.async_block_till_done()
    assert value(hass, "select", "wash_temperature") == "max"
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


class FakeManager:
    """Stands in for the video session."""

    def __init__(self, manager: LiveViewManager) -> None:
        """Take the place of a manager."""
        self.running = False
        self.starts = 0
        self.gate = asyncio.Event()
        self.gate.set()
        self.ended = asyncio.Event()
        self.works = True
        self.notify = manager._notify
        manager.start = self.start
        manager.async_wait_ended = self.ended_wait
        manager.is_streaming = lambda _: self.running
        original = manager.stop

        async def stop(robot: dict, **kwargs: str) -> None:
            self.running = False
            await original(robot, **kwargs)

        manager.stop = stop

    async def start(self, _: dict) -> bool:
        """Start the video."""
        self.starts += 1
        await self.gate.wait()
        self.running = self.works
        self.notify()
        return self.works

    async def ended_wait(self, _: str) -> None:
        """Wait until the test ends the video."""
        await self.ended.wait()
        self.ended.clear()
        self.running = False


@pytest.mark.usefixtures("mqtt")
async def test_live_view(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Opening the video starts it, closing it stops it."""
    registry = er.async_get(hass)
    old_switch = registry.async_get_or_create(
        "switch", "ecovacs", "robot-id_live_view", config_entry=entry
    )
    with patch("custom_components.ecovacs.controller.async_process_requirements"):
        await _set_pin(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert not registry.async_get(old_switch.entity_id)
    assert value(hass, "camera", "live_view") == "idle"
    runtime = entry.runtime_data.live_view
    fake = FakeManager(runtime.manager)
    camera = hass.data["entity_components"]["camera"].get_entity(
        entity(hass, "camera", "live_view")
    )

    with (
        patch.object(runtime, "_async_complete_records"),
        patch("custom_components.ecovacs.camera._LAST_VIEWER_GRACE_SECONDS", 0.05),
        patch(
            "custom_components.ecovacs.live_view_runtime._RETRY_DELAYS", (0.01, 0.01)
        ),
    ):
        # Two viewers share one session, which ends after the last one
        camera._viewer_opened()
        camera._viewer_opened()
        await asyncio.sleep(0.05)
        assert fake.starts == 1
        assert value(hass, "camera", "live_view") == "streaming"
        camera._viewer_closed()
        await asyncio.sleep(0.1)
        assert fake.running
        # A page that reloads does not interrupt it
        camera._viewer_closed()
        camera._viewer_opened()
        await asyncio.sleep(0.1)
        assert fake.running
        assert fake.starts == 1
        camera._viewer_closed()
        await asyncio.sleep(0.1)
        assert not fake.running
        assert value(hass, "camera", "live_view") == "idle"

        # An interrupted video starts again while somebody watches
        fake.starts = 0
        camera._viewer_opened()
        await asyncio.sleep(0.05)
        fake.ended.set()
        await asyncio.sleep(0.05)
        assert fake.starts == 2
        assert fake.running
        camera._viewer_closed()
        await asyncio.sleep(0.1)
        assert fake.starts == 2
        assert not fake.running

        # One that never starts is given up until it is opened again
        fake.works = False
        fake.starts = 0
        camera._viewer_opened()
        await asyncio.sleep(0.1)
        assert fake.starts == 3
        assert not runtime.is_active("robot-id")
        fake.works = True
        camera._viewer_opened()
        await asyncio.sleep(0.05)
        assert fake.running
        camera._viewer_closed()
        camera._viewer_closed()
        await asyncio.sleep(0.1)
        assert not fake.running

        # Closed before the first picture
        fake.gate.clear()
        camera._viewer_opened()
        await asyncio.sleep(0.05)
        assert runtime.is_active("robot-id")
        camera._viewer_closed()
        await asyncio.sleep(0.1)
        assert not runtime.is_active("robot-id")
        assert not fake.running

    dump = json.dumps(
        await async_get_config_entry_diagnostics(hass, entry), default=str
    )
    assert "0000" not in dump
    assert "not-a-password" not in dump


@pytest.mark.usefixtures("mqtt")
async def test_live_view_libraries_missing(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """The robot works without the libraries of the live view."""
    with patch(
        "custom_components.ecovacs.controller.async_process_requirements",
        side_effect=RequirementsNotFound("ecovacs", ["aiortc"]),
    ):
        await _set_pin(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.live_view is None
    assert value(hass, "select", "cleaning_speed") == "standard"


async def test_keep_alive() -> None:
    """The robot is pinged while the video runs, also after a failed ping."""
    session = SimpleNamespace(stop_event=asyncio.Event())
    manager = LiveViewManager(
        None,
        aiohttp_session=None,
        rest_config=None,
        get_credentials=AsyncMock(),
        login_client_id="",
        country="IT",
        pin="0000",
    )
    with (
        patch.object(live_view, "KEEP_ALIVE_SECONDS", 0.01),
        patch.object(
            live_view, "async_send_app_ping", side_effect=[OSError] + [None] * 1000
        ) as ping,
    ):
        manager._keep_alive({"did": "robot-id"}, session)
        await asyncio.sleep(0.1)
        assert ping.call_count > 2
        session.stop_event.set()
        await asyncio.sleep(0.02)
        assert not manager._watch_tasks


async def test_stalled_video() -> None:
    """A video without new pictures counts as ended."""
    session = SimpleNamespace(stop_event=asyncio.Event(), latest_jpeg_sequence=0)
    manager = SimpleNamespace(sessions={"robot-id": session})
    with patch.object(live_view, "STALL_SECONDS", 0.03):
        wait = asyncio.create_task(
            LiveViewManager.async_wait_ended(manager, "robot-id")
        )
        for _ in range(10):
            await asyncio.sleep(0.01)
            session.latest_jpeg_sequence += 1
        assert not wait.done()
        await asyncio.sleep(0.1)
        assert wait.done()


async def test_sleeping_viewer() -> None:
    """A viewer that stops reading is dropped."""

    async def never(_: bytes) -> None:
        await asyncio.Event().wait()

    response = AsyncMock()
    response.write.side_effect = never
    with (
        patch("custom_components.ecovacs.camera._WRITE_TIMEOUT_SECONDS", 0.01),
        pytest.raises(TimeoutError),
    ):
        await EcovacsLiveCamera._write_mjpeg_frame(response, b"jpeg")


async def test_video_offer() -> None:
    """The libraries accept the rewritten offer and turn frames into pictures."""
    connection = RTCPeerConnection()
    audio = connection.addTransceiver(live_view.SilentAudioTrack(), "sendrecv")
    live_view._prefer_h264(connection.addTransceiver("video", "recvonly"))
    offer = await connection.createOffer()
    await connection.setLocalDescription(
        RTCSessionDescription(live_view._rewrite_offer(offer.sdp), offer.type)
    )
    sdp, _ = live_view._trickle_offer(
        connection.localDescription.sdp, int(audio.sender._ssrc), "cname"
    )
    await connection.close()
    assert "H264/90000" in sdp
    assert "a=ssrc:" in sdp
    assert live_view._frame_to_jpeg(VideoFrame(64, 48)).startswith(b"\xff\xd8")


def test_translations() -> None:
    """Italian has no texts English lacks and all texts of the new entities."""
    base = Path(__file__).parents[1] / "custom_components/ecovacs/translations"
    english, italian = (
        json.loads((base / f"{language}.json").read_text()) for language in ("en", "it")
    )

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
    ):
        assert key in english["entity"][platform]
        assert key in italian["entity"][platform]
    assert EcovacsConfigFlow.async_get_options_flow
