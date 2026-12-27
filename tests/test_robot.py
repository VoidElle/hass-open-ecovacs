"""Tests of what this fork changes, with a simulated robot."""

import asyncio
import base64
from collections.abc import AsyncGenerator
import json
import logging
import lzma
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

from aiortc import RTCPeerConnection, RTCSessionDescription
from av import VideoFrame
from deebot_client.command import Command
from deebot_client.device import Device
from deebot_client.events import (
    AvailabilityEvent,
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
import pytest
from webrtc_models import RTCIceCandidateInit

from custom_components.ecovacs import drive, live_view
from custom_components.ecovacs.camera import EcovacsLiveCamera
from custom_components.ecovacs.config_flow import EcovacsConfigFlow
from custom_components.ecovacs.diagnostics import async_get_config_entry_diagnostics
from custom_components.ecovacs.live_view import LiveViewManager
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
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
    """Enable the camera with audio and replace everything on the network."""
    er.async_get(hass).async_get_or_create(
        "camera",
        "ecovacs",
        "robot-id_live_view_audio",
        config_entry=entry,
        disabled_by=None,
    )
    with patch("custom_components.ecovacs.controller.async_process_requirements"):
        await _set_pin(hass, entry)
    runtime = entry.runtime_data.live_view
    cameras = hass.data["entity_components"]["camera"]
    fake = SimpleNamespace(
        runtime=runtime,
        manager=FakeManager(runtime.manager),
        camera=cameras.get_entity(entity(hass, "camera", "live_view_audio")),
        video=cameras.get_entity(entity(hass, "camera", "live_view")),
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
        patch.object(live_view, "async_start_watch") as start_watch,
        patch.object(live_view, "async_send_app_ping") as ping,
        patch.object(live_view, "_describe_channel", return_value="arn"),
        patch.object(live_view, "_endpoints", return_value=("wss://x", "https://x")),
        patch.object(live_view, "_signed_wss", return_value="wss://signed"),
        patch(f"{base}_webrtc.websockets.connect", side_effect=connect),
    ):
        fake.start_watch, fake.ping = start_watch, ping
        yield fake


async def offer(audio: SimpleNamespace, session_id: str = "one") -> None:
    """Open the video in a browser."""
    await audio.camera.async_handle_async_webrtc_offer(
        OFFER, session_id, audio.messages.append
    )
    await asyncio.sleep(0.02)


def alone() -> bool:
    """Return if no task of the sessions or their pings is left."""
    names = ("LiveViewWebRTCSession.", "LiveViewManager._keep_alive")
    return not any(
        task.get_coro().__qualname__.startswith(names) for task in asyncio.all_tasks()
    )


async def test_webrtc(
    hass: HomeAssistant, audio: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    """The browser and the robot get each other's messages."""
    caplog.set_level(logging.DEBUG)
    gate = asyncio.Event()

    async def start_watch(*_: object, **__: object) -> None:
        await gate.wait()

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
    assert socket.sent == [
        ("SDP_OFFER", {"type": "offer", "sdp": OFFER}),
        (
            "ICE_CANDIDATE",
            {"candidate": CANDIDATE, "sdpMid": "0", "sdpMLineIndex": 0},
        ),
    ]
    assert value(hass, "camera", "live_view_audio") == "idle"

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
    assert value(hass, "camera", "live_view_audio") == "streaming"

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
    assert value(hass, "camera", "live_view_audio") == "idle"
    for private in ("0000", "browser-offer", "robot-answer", CANDIDATE, "wss://"):
        assert private not in caplog.text


@pytest.mark.parametrize("end", ["timeout", "GO_AWAY", "", "error"])
async def test_webrtc_failure(
    audio: SimpleNamespace, end: str, caplog: pytest.LogCaptureFixture
) -> None:
    """A session that gets no answer says so and leaves nothing."""
    audio.video._viewer_opened()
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
    # The video without audio comes back
    assert audio.manager.running
    await audio.runtime.async_stop("robot-id")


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


async def test_one_video_per_robot(audio: SimpleNamespace) -> None:
    """Both kinds do not run together, and a new browser replaces the old one."""
    audio.video._viewer_opened()
    await asyncio.sleep(0.02)
    assert audio.manager.running
    await offer(audio)
    assert not audio.manager.running
    assert not audio.runtime.is_active("robot-id")
    # Another viewer of the video waits too
    audio.video._viewer_opened()
    assert not audio.runtime.is_active("robot-id")

    await offer(audio, "two")
    first, second = audio.sockets
    assert first.closed
    assert not second.closed
    # The unsubscribe of the replaced browser
    audio.camera.close_webrtc_session("one")
    assert audio.runtime.diagnostics()[0]["webrtc_open"]
    assert not audio.manager.running

    audio.camera.close_webrtc_session("two")
    await asyncio.sleep(0.02)
    assert audio.manager.running
    assert alone()

    # A viewer that left meanwhile does not get the camera turned on again
    await offer(audio, "three")
    await audio.runtime.async_stop("robot-id")
    audio.camera.close_webrtc_session("three")
    await asyncio.sleep(0.02)
    assert not audio.manager.running


@pytest.mark.parametrize("how", ["shutdown", "removal"])
async def test_webrtc_shutdown(
    hass: HomeAssistant, audio: SimpleNamespace, how: str
) -> None:
    """Unloading or removing the entity closes the session."""
    audio.video._viewer_opened()
    await offer(audio)
    if how == "shutdown":
        await audio.runtime.async_shutdown()
        assert not audio.manager.running
    else:
        await audio.camera.async_remove()
    assert audio.sockets[0].closed
    assert alone()
    await audio.runtime.async_stop("robot-id")


@pytest.mark.usefixtures("mqtt")
async def test_webrtc_camera_disabled(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The camera with audio has to be enabled, the other one stays MJPEG."""
    with patch("custom_components.ecovacs.controller.async_process_requirements"):
        await _set_pin(hass, entry)
    registry = er.async_get(hass)
    assert registry.async_get(entity(hass, "camera", "live_view_audio")).disabled_by
    video = hass.data["entity_components"]["camera"].get_entity(
        entity(hass, "camera", "live_view")
    )
    assert not video.camera_capabilities.frontend_stream_types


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
        ("camera", "live_view_audio"),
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
    """Enable the drive buttons and return the paused robot."""
    registry = er.async_get(hass)
    for key in MOVES:
        registry.async_update_entity(entity(hass, "button", key), disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    for _ in range(20):
        await hass.async_block_till_done()
    device = entry.runtime_data.devices[0]
    device.events.notify(StateEvent(State.PAUSED))
    robot.sent.clear()
    with (
        patch.object(drive, "_MOVE_SECONDS", 0.05),
        patch.object(drive, "_STOP_RETRY_DELAYS", (0, 0, 0)),
    ):
        yield device


@pytest.mark.usefixtures("mqtt")
async def test_drive_buttons_disabled(hass: HomeAssistant) -> None:
    """The drive buttons have to be enabled by the user."""
    for key in MOVES:
        entity_id = entity(hass, "button", key)
        assert er.async_get(hass).async_get(entity_id).disabled
        assert hass.states.get(entity_id) is None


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
