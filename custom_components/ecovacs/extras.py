"""Robot settings and station errors that deebot-client does not know.

The robot is asked once for every setting. Only what it answers gets an
entity, which is added when the answer arrives, so a robot that is offline
does not delay Home Assistant. Values are kept up to date with the messages
the robot sends on its own (``onWashInfo`` for ``getWashInfo``).

The messages also tell when a room cleaning is running (``onWorkState``).

The payloads were collected by ha-ecovacs-t90s (Apache License 2.0, see
NOTICE) from deebot-client issues #555, #2027 and #2028.
"""

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
import json
import logging
from typing import Any

from deebot_client.device import Device
from deebot_client.events import AvailabilityEvent, StateEvent, StationEvent
from deebot_client.events.station import State as StationState
from deebot_client.models import State

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .commands import RawCommand, async_execute

_LOGGER = logging.getLogger(__name__)

# Pauses before asking again for what the robot did not answer. A robot that
# comes back online is asked immediately.
_PROBE_DELAYS = (0, 60, 300, 1800, 3600, 3600, 3600)
_STATION_REFRESH_DELAY = 5
# How long an accepted room cleaning counts as running without an onWorkState
# that confirms it. Not for ever: a robot may never send one.
_ROOM_JOB_CONFIRM_TIMEOUT = 60

# In the rooms of a job. The status is 1 before, 2 during and 3 after the work
_JOB_ROOM = 1
_JOB_ROOM_DONE = 3

VACUUM = "vacuum"
MOP = "mop"
# The mode of a room in a job. Any other one does both at once
_JOB_WORK = {1: (VACUUM,), 2: (MOP,)}

# Type of the rooms among the parts of a map
_MAP_ROOMS = "ar"

# videoState types of go to point and patrol, in the robot state "video"
_VIDEO_JOBS = frozenset({"mappointing", "patrolling"})

# Station codes that are no error. 314 ("silver ion module not installed") is
# always listed by stations that do not have this optional module.
_IGNORED_STATION_CODES = frozenset({0, 100, 314})


@dataclass(frozen=True)
class Setting:
    """Something to read with a get command and, maybe, change with a set one."""

    get: str
    required: frozenset[str]
    set: str | None = None
    # Names getSwitchState is asked for
    funcs: tuple[str, ...] = ()

    @property
    def args(self) -> dict[str, Any] | None:
        """Return the arguments of the get command."""
        return {"funcs": list(self.funcs)} if self.funcs else None

    @property
    def label(self) -> str:
        """Return a name that tells the settings apart."""
        return ":".join((self.get, *self.funcs))

    @property
    def message(self) -> str:
        """Return the common part of the get command and of its message."""
        return self.get.removeprefix("get").lower()


WASH_INFO = Setting("getWashInfo", frozenset({"mode"}), "setWashInfo")
DRYING_DURATION = Setting(
    "getDryingDuration", frozenset({"duration"}), "setDryingDuration"
)
CLEANING_SPEED = Setting(
    "getCustomAreaMode", frozenset({"sweepMode"}), "setCustomAreaMode"
)
MOP_EXTENSION = Setting(
    "getMopExpandState", frozenset({"enable", "level"}), "setMopExpandState"
)
OBSTACLE_SENSITIVITY = Setting(
    "getTrueDetect", frozenset({"enable", "level"}), "setTrueDetect"
)
DO_NOT_DISTURB = Setting("getBlock", frozenset({"enable", "start", "end"}), "setBlock")
STATION_STATE = Setting("getStationState", frozenset({"content"}))
WORK_PROGRESS = Setting("getWorkProgressReport", frozenset({"clean", "wash"}))
STATION_INFO = Setting("getStationInfo", frozenset({"wkVer"}))
# Rooms of the running job, no content without one
JOB_ROOMS = Setting("getCleanDataUpdate_V3", frozenset({"content"}))
# "workMode" is inferred to be the night vision light, "videoMode" is the video light
FILL_LIGHT = Setting("getFillLight", frozenset({"workMode"}), "setFillLight")
# Only for "intensity", the dust collection power. The rest of
# auto empty is handled by deebot-client
AUTO_EMPTY = Setting("getAutoEmpty", frozenset({"enable", "intensity"}), "setAutoEmpty")
CHARGE_TIME = Setting(
    "getChargeTime", frozenset({"enable", "start", "end"}), "setChargeTime"
)
CLEANING_SOLUTION = Setting("getCfState", frozenset({"enable"}), "setCfState")
# Seen while the video of the app was open: maybe not answered without one
VIDEO_STATS = Setting("getVideoStats", frozenset({"definition"}), "setVideoStats")
VIDEO_REMIND = Setting("getVideoRemind", frozenset({"state"}), "setVideoRemind")
# One setting per name, as the robot may answer only some of them
SWITCH_STATES = {
    name: Setting("getSwitchState", frozenset({name}), "setSwitchState", (name,))
    for name in (
        "floorDirectionClean",
        "extremePassage",
        "carpetCleaningFirst",
        "carpetCleaningFine",
        "ultrasonicRecognizeLevel",
    )
}

SETTINGS = (
    WASH_INFO,
    DRYING_DURATION,
    CLEANING_SPEED,
    MOP_EXTENSION,
    OBSTACLE_SENSITIVITY,
    DO_NOT_DISTURB,
    STATION_STATE,
    WORK_PROGRESS,
    STATION_INFO,
    JOB_ROOMS,
    FILL_LIGHT,
    AUTO_EMPTY,
    CHARGE_TIME,
    CLEANING_SOLUTION,
    VIDEO_STATS,
    VIDEO_REMIND,
    *SWITCH_STATES.values(),
)
_BY_MESSAGE: dict[str, list[Setting]] = {}
for _setting in SETTINGS:
    _BY_MESSAGE.setdefault(_setting.message, []).append(_setting)


def station_errors(data: Mapping[str, Any]) -> list[int]:
    """Return the error codes the station reports."""
    content = data.get("content")
    errors = content.get("error") if isinstance(content, Mapping) else None
    if not isinstance(errors, list):
        errors = [errors]
    codes: list[int] = []
    for error in errors:
        try:
            code = int(error)
        except TypeError, ValueError:
            continue
        if code not in _IGNORED_STATION_CODES and code not in codes:
            codes.append(code)
    return codes


def rooms_left(data: Mapping[str, Any]) -> int:
    """Return how many rooms of the running job are not done.

    A room is listed once per pass, such as vacuuming and then mopping.
    """
    content = data.get("content")
    if not isinstance(content, list):
        return 0
    return len(
        {
            item.get("id")
            for item in content
            if isinstance(item, Mapping)
            and item.get("type") == _JOB_ROOM
            and item.get("status") != _JOB_ROOM_DONE
        }
    )


type RoomWork = tuple[int, str]


def job_rooms(data: Mapping[str, Any]) -> dict[RoomWork, bool]:
    """Return for each room and kind of work of the job if it is done."""
    content = data.get("content")
    if not isinstance(content, list):
        return {}
    work: dict[RoomWork, bool] = {}
    for item in content:
        if (
            not isinstance(item, Mapping)
            or item.get("type") != _JOB_ROOM
            or not isinstance(room := item.get("id"), int)
        ):
            continue
        settings = item.get("cleanSet")
        mode = settings.get("mode") if isinstance(settings, Mapping) else None
        done = item.get("status") == _JOB_ROOM_DONE
        for kind in _JOB_WORK.get(mode, (VACUUM, MOP)):
            work[room, kind] = work.get((room, kind), True) and done
    return work


class DeviceExtras:
    """Values of the extra settings of one robot."""

    def __init__(self, hass: HomeAssistant, device: Device) -> None:
        """Initialize. To be created before ``device.initialize``."""
        self._hass = hass
        self._device = device
        self.data: dict[Setting, dict[str, Any]] = {}
        self._unknown = set(SETTINGS)
        self._listeners: dict[Setting, list[CALLBACK_TYPE]] = {}
        self._on_supported: dict[Setting, list[tuple[CALLBACK_TYPE, str | None]]] = {}
        self._back_online = asyncio.Event()
        self._refresh_station = asyncio.Event()
        # Driven with the move command
        self.moving = False
        # Going to a point or patrolling
        self.video_job = False
        # Called with the rooms of a map when they change
        self.on_map_rooms: Callable[[Mapping[str, Any]], None] | None = None
        self.room_job_paused = False
        self._room_job_reported = False
        self._room_job_expected_until = 0.0
        self._follow_messages()

    def _follow_messages(self) -> None:
        """Also receive the messages of the robot.

        deebot-client drops the ones it does not know and has no hook for
        them, so its message handler is wrapped before it subscribes it.
        """
        original = getattr(self._device, "_handle_message", None)
        if original is None:
            _LOGGER.warning(
                "deebot-client changed: extra settings changed in the app are"
                " only noticed after a restart"
            )
            return

        def handle(name: str, payload: Any) -> None:
            original(name, payload)
            try:
                self._handle_message(name, payload)
            except Exception:
                _LOGGER.exception("Could not handle message %s", name)

        self._device._handle_message = handle  # type: ignore[method-assign]  # noqa: SLF001

    @property
    def room_job(self) -> bool:
        """Return if a room or zone cleaning is running or paused."""
        return (
            self._room_job_reported
            or self._hass.loop.time() < self._room_job_expected_until
        )

    @callback
    def async_room_job_sent(self) -> None:
        """Note that the robot accepted a room cleaning."""
        self.room_job_paused = False
        self._room_job_expected_until = self._hass.loop.time() + (
            _ROOM_JOB_CONFIRM_TIMEOUT
        )

    @callback
    def async_forget_room_job(self) -> None:
        """Forget the room cleaning."""
        self.room_job_paused = self._room_job_reported = False
        self._room_job_expected_until = 0.0

    @callback
    def _follow_room_job(self, data: Any) -> None:
        """Take the job of an onWorkState message."""
        if not isinstance(data, Mapping):
            return
        if not isinstance(robot := data.get("robotState"), Mapping):
            return
        self.moving = robot.get("state") == "moving"
        video = robot.get("videoState")
        if (
            robot.get("state") == "video"
            and isinstance(video, Mapping)
            and video.get("type") in _VIDEO_JOBS
        ):
            # deebot-client ignores this state. The robot does not clean
            self.video_job = True
            self.async_forget_room_job()
            self._notify_off_dock(
                State.PAUSED if data.get("paused") == 1 else State.IDLE
            )
            return
        station = data.get("stationState")
        if (
            self.video_job
            and robot.get("state") == "idle"
            and data.get("paused") != 1
            and isinstance(station, Mapping)
            and station.get("state") == "idle"
        ):
            # deebot-client reports no state for this, a paused job would stay.
            # A docked robot stays docked
            self._device.events.notify(StateEvent(State.IDLE))
        self.video_job = False
        if isinstance(station, Mapping) and station.get("state") == "goWashing":
            # deebot-client ignores this station state, the robot would keep
            # cleaning until it is in its station
            self._device.events.notify(
                StateEvent(State.PAUSED if data.get("paused") == 1 else State.RETURNING)
            )
        clean = robot.get("cleanState")
        kind = clean.get("type") if isinstance(clean, Mapping) else None
        if kind == "freeClean" and robot.get("state") == "cleaning":
            self._room_job_reported = True
            self.room_job_paused = data.get("paused") == 1
            self._room_job_expected_until = 0.0
        elif kind not in (None, "freeClean"):
            self.async_forget_room_job()
        else:
            # Keeps the expected job: right after the command the robot may
            # still report that it is idle
            self._room_job_reported = self.room_job_paused = False

    @callback
    def _follow_charger(self, data: Any) -> None:
        """Notice that the robot left its station without a job.

        deebot-client ignores it.
        """
        if not isinstance(data, Mapping) or data.get("isCharging") != 0:
            return
        events = self._device.events
        state = events.get_last_event(StateEvent)
        station = events.get_last_event(StationEvent)
        if (
            state is None
            or state.state != State.DOCKED
            or (station and station.state != StationState.IDLE)
        ):
            return
        self._notify_off_dock(State.IDLE)

    @callback
    def _follow_map_rooms(self, data: Any) -> None:
        """Pass on the rooms of a map, also changed when their order is."""
        if (
            self.on_map_rooms
            and isinstance(data, Mapping)
            and data.get("type") == _MAP_ROOMS
        ):
            self.on_map_rooms(data)

    @callback
    def _notify_off_dock(self, state: State) -> None:
        """Report the state of a robot that is not in its station.

        The event bus of deebot-client turns idle into docked as long as the
        last state is docked.
        """
        events = self._device.events
        last = events.get_last_event(StateEvent)
        if state == State.IDLE and last and last.state == State.DOCKED:
            events._event_processing_dict[StateEvent].last_event = None  # noqa: SLF001
        events.notify(StateEvent(state))

    @callback
    def _handle_message(self, name: str, payload: Any) -> None:
        """Take the values of a message of the robot."""
        key = name.removeprefix("on").removesuffix("_V2").lower()
        settings = _BY_MESSAGE.get(key, []) if name.startswith("on") else []
        follow = {
            "onWorkState": self._follow_room_job,
            "onChargeState": self._follow_charger,
            "onMapSet_V2": self._follow_map_rooms,
        }.get(name)
        if not settings and follow is None:
            return
        if isinstance(payload, (bytes, bytearray, str)):
            payload = json.loads(payload)
        if isinstance(payload, Mapping) and isinstance(
            body := payload.get("body"), Mapping
        ):
            if follow is not None:
                follow(body.get("data"))
            else:
                for setting in settings:
                    self._update(setting, body.get("data"))

    @callback
    def _update(self, setting: Setting, data: Any) -> None:
        """Store new values. A message may hold only the changed ones."""
        if not isinstance(data, Mapping):
            return
        new = {**self.data.get(setting, {}), **data}
        if not setting.required <= new.keys():
            return
        self.data[setting] = new
        for action, field in self._on_supported.pop(setting, []):
            self.async_when_supported(setting, action, field)
        for listener in list(self._listeners.get(setting, [])):
            listener()

    @callback
    def async_when_supported(
        self, setting: Setting, action: CALLBACK_TYPE, field: str | None = None
    ) -> None:
        """Call action once the robot is known to have the setting, and its field."""
        if setting in self.data and (field is None or field in self.data[setting]):
            action()
        else:
            self._on_supported.setdefault(setting, []).append((action, field))

    @callback
    def async_listen(self, setting: Setting, action: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call action when a value of the setting changes."""
        listeners = self._listeners.setdefault(setting, [])
        listeners.append(action)
        return lambda: listeners.remove(action)

    async def async_refresh(self, setting: Setting) -> None:
        """Ask the robot for the values of a setting."""
        command = RawCommand(setting.get, setting.args)
        await self._device.execute_command(command)
        if command.ok:
            self._update(setting, command.data)
        if command.answered:
            # Also when it is not supported: do not ask again
            self._unknown.discard(setting)

    async def async_set(self, setting: Setting, args: dict[str, Any]) -> None:
        """Change a setting and read back what the robot made of it."""
        if setting.set is None:
            raise NotImplementedError(setting.get)
        await async_execute(self._device, RawCommand(setting.set, args))
        self._update(setting, args)
        await self.async_refresh(setting)

    @callback
    def async_start(self, entry: ConfigEntry) -> None:
        """Start asking the robot what it supports."""

        async def on_available(event: AvailabilityEvent) -> None:
            if event.available:
                if self._unknown and not self._was_available:
                    self._back_online.set()
            else:
                self.async_forget_room_job()
                self.video_job = False
            self._was_available = event.available

        async def on_state(_: StateEvent | StationEvent) -> None:
            # The station does not always tell that an error is solved
            if station_errors(self.data.get(STATION_STATE, {})):
                self._refresh_station.set()

        self._was_available = True
        events = self._device.events
        entry.async_on_unload(events.subscribe(AvailabilityEvent, on_available))
        entry.async_on_unload(events.subscribe(StateEvent, on_state))
        if self._device.capabilities.station:
            entry.async_on_unload(events.subscribe(StationEvent, on_state))
        for job in (self._probe, self._keep_station_errors_fresh):
            entry.async_create_background_task(
                self._hass, job(), f"ecovacs {job.__name__}"
            )

    async def _probe(self) -> None:
        """Ask for all settings until the robot answered every one."""
        for delay in _PROBE_DELAYS:
            if delay:
                self._back_online.clear()
                try:
                    async with asyncio.timeout(delay):
                        await self._back_online.wait()
                except TimeoutError:
                    pass
            for setting in SETTINGS:
                if setting in self._unknown:
                    await self._refresh_logged(setting)
            if not self._unknown:
                break
        _LOGGER.debug(
            "Extra settings: supported %s, no answer for %s",
            [setting.label for setting in self.data],
            [setting.label for setting in self._unknown],
        )

    async def _keep_station_errors_fresh(self) -> None:
        """Read the station errors again after the robot or station moved on."""
        while True:
            await self._refresh_station.wait()
            await asyncio.sleep(_STATION_REFRESH_DELAY)
            self._refresh_station.clear()
            await self._refresh_logged(STATION_STATE)

    async def _refresh_logged(self, setting: Setting) -> None:
        """Refresh from a background task, which must not die."""
        try:
            await self.async_refresh(setting)
        except HomeAssistantError, OSError:
            _LOGGER.debug("Could not read %s", setting.get, exc_info=True)
        except Exception:
            _LOGGER.exception("Could not read %s", setting.get)

    def diagnostics(self) -> dict[str, Any]:
        """Return the values as the robot sent them."""
        return {
            "values": {setting.label: data for setting, data in self.data.items()},
            "no_answer": sorted(setting.label for setting in self._unknown),
        }
